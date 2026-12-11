from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Membership
from apps.cohorts.models import Enrollment
from apps.common.mixins import TenantModelViewSet, TenantScopedMixin
from apps.common.permissions import HasOrganizationMembership, IsOrgTrainer, IsOrgTrainerOrAdmin
from apps.common.tenancy import resolve_tenant_membership
from apps.notifications.models import Announcement, Notification
from apps.notifications.serializers import (
    AnnouncementSerializer,
    MarkAllReadResponseSerializer,
    NotificationSerializer,
    SessionReminderResponseSerializer,
    SessionReminderSerializer,
    UnreadCountSerializer,
)
from apps.notifications.services import (
    dispatch_announcement_notifications,
    send_session_reminders,
)


@extend_schema(tags=["Communications"])
class AnnouncementViewSet(TenantModelViewSet):
    queryset = Announcement.objects.select_related("cohort", "group", "author")
    serializer_class = AnnouncementSerializer
    write_permission_class = IsOrgTrainerOrAdmin
    filterset_fields = ("cohort", "group", "category", "is_pinned")
    search_fields = ("title", "body")
    ordering_fields = ("is_pinned", "published_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            enrollments = list(
                Enrollment.objects.filter(
                    organization=membership.organization,
                    learner=self.request.user,
                )
                .exclude(status=Enrollment.Status.DROPPED)
                .values_list("cohort_id", "group_id")
            )
            cohort_ids = {c_id for c_id, _ in enrollments}
            group_ids = {g_id for _, g_id in enrollments if g_id is not None}
            return qs.filter(
                Q(cohort__isnull=True)
                | (
                    Q(cohort_id__in=cohort_ids)
                    & (Q(group__isnull=True) | Q(group_id__in=group_ids))
                )
            )
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(
                Q(cohort__trainers=self.request.user)
                | Q(cohort__program__trainers=self.request.user)
                | Q(cohort__groups__trainers=self.request.user)
            ).distinct()
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        announcement = serializer.save(
            organization=self.get_organization(),
            author=self.request.user,
        )
        dispatch_announcement_notifications(announcement)


@extend_schema(tags=["Notifications"])
class NotificationViewSet(
    TenantScopedMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Per-user inbox notifications strictly scoped to active organization and recipient."""

    queryset = Notification.objects.all()
    serializer_class = NotificationSerializer
    permission_classes = (HasOrganizationMembership,)
    filterset_fields = ("is_read", "notification_type")
    search_fields = ("title", "message")
    ordering_fields = ("created_at", "is_read")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        return qs.filter(recipient=self.request.user)

    @extend_schema(responses={200: UnreadCountSerializer})
    @action(detail=False, methods=("get",), url_path="unread-count")
    def unread_count(self, request):
        count = self.get_queryset().filter(is_read=False).count()
        return Response({"unread_count": count}, status=status.HTTP_200_OK)

    @extend_schema(request=None, responses={200: NotificationSerializer})
    @action(detail=True, methods=("post",), url_path="mark-read")
    def mark_read(self, request, pk=None):
        notification = self.get_object()
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = timezone.now()
            notification.save(update_fields=["is_read", "read_at", "updated_at"])
        return Response(NotificationSerializer(notification).data, status=status.HTTP_200_OK)

    @extend_schema(request=None, responses={200: MarkAllReadResponseSerializer})
    @action(detail=False, methods=("post",), url_path="mark-all-read")
    def mark_all_read(self, request):
        updated = self.get_queryset().filter(is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        return Response({"marked_read": updated}, status=status.HTTP_200_OK)


@extend_schema(
    tags=["Notifications"],
    request=SessionReminderSerializer,
    responses={200: SessionReminderResponseSerializer},
)
class SessionReminderView(APIView):
    """Send session reminder notifications to all learners targeted by a session."""

    permission_classes = (IsOrgTrainer,)
    serializer_class = SessionReminderSerializer

    def post(self, request):
        org = resolve_tenant_membership(request).organization
        serializer = SessionReminderSerializer(
            data=request.data, context={"request": request, "organization": org}
        )
        serializer.is_valid(raise_exception=True)
        session = serializer.validated_data["session"]
        if not session.is_published:
            return Response({"detail": "Only published sessions can send reminders."}, status=status.HTTP_400_BAD_REQUEST)
        if session.trainer_id != request.user.id:
            return Response({"detail": "You are not assigned to this session."}, status=status.HTTP_403_FORBIDDEN)
        sent = send_session_reminders(
            session, custom_message=serializer.validated_data.get("message", "")
        )
        return Response(
            {"session_id": session.id, "notifications_sent": len(sent)},
            status=status.HTTP_200_OK,
        )
