from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.models import Membership
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session
from apps.cohorts.serializers import (
    CohortSerializer,
    EnrollmentSerializer,
    GroupSerializer,
    ProgramSerializer,
    SessionSerializer,
)
from apps.common.mixins import TenantModelViewSet
from apps.common.permissions import IsOrgTrainer
from apps.common.assignments import learner_session_filter, trainer_session_filter
from apps.notifications.services import dispatch_session_published
from apps.attendance.models import LearnerProgress
from apps.attendance.services import refresh_cohort_progress


@extend_schema(tags=["Programs"])
class ProgramViewSet(TenantModelViewSet):
    queryset = Program.objects.all()
    serializer_class = ProgramSerializer
    filterset_fields = ("is_active",)
    search_fields = ("name", "code", "description")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(
                Q(trainers=self.request.user)
                | Q(cohorts__trainers=self.request.user)
                | Q(cohorts__groups__trainers=self.request.user)
            ).distinct()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(cohorts__enrollments__learner=self.request.user).distinct()
        return qs


@extend_schema(tags=["Cohorts"])
class CohortViewSet(TenantModelViewSet):
    queryset = Cohort.objects.select_related("program").prefetch_related("trainers")
    serializer_class = CohortSerializer
    filterset_fields = ("program", "status")
    search_fields = ("name", "program__name")
    ordering_fields = ("start_date", "end_date", "name", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(
                Q(trainers=self.request.user)
                | Q(program__trainers=self.request.user)
                | Q(groups__trainers=self.request.user)
            ).distinct()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(enrollments__learner=self.request.user).exclude(enrollments__status=Enrollment.Status.DROPPED).distinct()
        return qs


@extend_schema(tags=["Groups"])
class GroupViewSet(TenantModelViewSet):
    queryset = Group.objects.select_related("cohort", "cohort__program")
    serializer_class = GroupSerializer
    write_permission_class = IsOrgTrainer
    filterset_fields = ("cohort",)
    search_fields = ("name", "cohort__name")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(
                Q(trainers=self.request.user)
                | Q(cohort__trainers=self.request.user)
                | Q(cohort__program__trainers=self.request.user)
            ).distinct()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(
                enrollments__learner=self.request.user,
                enrollments__status=Enrollment.Status.ACTIVE,
            ).distinct()
        return qs

    def perform_create(self, serializer):
        group = serializer.save(organization=self.get_organization())
        group.trainers.add(self.request.user)


@extend_schema(tags=["Enrollments"])
class EnrollmentViewSet(TenantModelViewSet):
    queryset = Enrollment.objects.select_related("cohort", "group", "learner")
    serializer_class = EnrollmentSerializer
    write_permission_class = IsOrgTrainer
    filterset_fields = ("cohort", "group", "status", "learner")
    search_fields = ("learner__email", "learner__username", "cohort__name")
    ordering_fields = ("enrolled_at", "status")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(
                Q(cohort__trainers=self.request.user)
                | Q(cohort__program__trainers=self.request.user)
                | Q(group__trainers=self.request.user)
            ).distinct()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user)
        return qs

    def perform_create(self, serializer):
        enrollment = serializer.save(organization=self.get_organization())
        refresh_cohort_progress(organization=enrollment.organization, cohort_id=enrollment.cohort_id)

    def perform_update(self, serializer):
        old_cohort_id = serializer.instance.cohort_id
        old_organization = serializer.instance.organization
        old_learner_id = serializer.instance.learner_id
        enrollment = serializer.save()
        if old_cohort_id != enrollment.cohort_id or old_learner_id != enrollment.learner_id:
            LearnerProgress.objects.filter(organization=old_organization, cohort_id=old_cohort_id, learner_id=old_learner_id).delete()
            refresh_cohort_progress(organization=old_organization, cohort_id=old_cohort_id)
        refresh_cohort_progress(organization=enrollment.organization, cohort_id=enrollment.cohort_id)

    def perform_destroy(self, instance):
        organization, cohort_id, learner_id = instance.organization, instance.cohort_id, instance.learner_id
        instance.delete()
        LearnerProgress.objects.filter(organization=organization, cohort_id=cohort_id, learner_id=learner_id).delete()
        refresh_cohort_progress(organization=organization, cohort_id=cohort_id)


@extend_schema(tags=["Sessions"])
class SessionViewSet(TenantModelViewSet):
    queryset = Session.objects.select_related("cohort", "group", "trainer")
    serializer_class = SessionSerializer
    write_permission_class = IsOrgTrainer
    filterset_fields = ("cohort", "group", "trainer", "status", "session_date")
    search_fields = ("title", "description", "cohort__name")
    ordering_fields = ("session_date", "start_time", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(trainer_session_filter(user=self.request.user, organization=membership.organization, session_path="")).distinct()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner_session_filter(user=self.request.user), is_published=True).distinct()
        return qs

    def perform_create(self, serializer):
        serializer.save(organization=self.get_organization(), trainer=self.request.user, status=Session.Status.DRAFT)

    def perform_update(self, serializer):
        session = serializer.save()
        refresh_cohort_progress(organization=session.organization, cohort_id=session.cohort_id)

    def perform_destroy(self, instance):
        organization, cohort_id = instance.organization, instance.cohort_id
        instance.delete()
        refresh_cohort_progress(organization=organization, cohort_id=cohort_id)

    @action(detail=True, methods=("post",), permission_classes=(IsOrgTrainer,))
    def publish(self, request, pk=None):
        session = self.get_object()
        if session.is_published:
            return Response({"detail": "Session is already published."}, status=status.HTTP_200_OK)
        missing = [name for name, value in (
            ("start_time", session.start_time),
            ("end_time", session.end_time),
            ("attendance_opens_at", session.attendance_opens_at),
            ("attendance_closes_at", session.attendance_closes_at),
        ) if not value]
        if missing:
            raise ValidationError({"session": f"Complete these fields before publishing: {', '.join(missing)}."})
        if session.meeting_platform and session.meeting_platform.lower() not in {"in_person", "in-person", "onsite"} and not session.meeting_link:
            raise ValidationError({"meeting_link": "Add a meeting link for online sessions."})
        session.is_published = True
        session.status = Session.Status.SCHEDULED
        session.save(update_fields=("is_published", "status", "updated_at"))
        dispatch_session_published(session)
        refresh_cohort_progress(organization=session.organization, cohort_id=session.cohort_id)
        return Response(self.get_serializer(session).data)

    @action(detail=True, methods=("post",), permission_classes=(IsOrgTrainer,))
    def open_attendance(self, request, pk=None):
        session = self.get_object()
        now = timezone.now()
        if not session.is_published:
            raise ValidationError({"session": "Publish the session before opening attendance."})
        if session.attendance_opened_at and not session.attendance_closed_at:
            raise ValidationError({"attendance": "Attendance is already open."})
        if not session.attendance_opens_at or not session.attendance_closes_at:
            raise ValidationError({"attendance": "Configure an attendance opening and closing time first."})
        if not (session.attendance_opens_at <= now < session.attendance_closes_at):
            raise ValidationError({"attendance": "The configured attendance window is not open now."})
        session.attendance_opened_at = now
        session.attendance_closed_at = None
        session.status = Session.Status.IN_PROGRESS
        session.save(update_fields=("attendance_opened_at", "attendance_closed_at", "status", "updated_at"))
        return Response(self.get_serializer(session).data)

    @action(detail=True, methods=("post",), permission_classes=(IsOrgTrainer,))
    def close_attendance(self, request, pk=None):
        session = self.get_object()
        if not session.attendance_opened_at or session.attendance_closed_at:
            raise ValidationError({"attendance": "Attendance is not currently open."})
        session.attendance_closed_at = timezone.now()
        session.save(update_fields=("attendance_closed_at", "updated_at"))
        return Response(self.get_serializer(session).data)

    @action(detail=True, methods=("post",), permission_classes=(IsOrgTrainer,))
    def cancel(self, request, pk=None):
        session = self.get_object()
        session.status = Session.Status.CANCELLED
        session.attendance_closed_at = session.attendance_closed_at or timezone.now()
        session.save(update_fields=("status", "attendance_closed_at", "updated_at"))
        refresh_cohort_progress(organization=session.organization, cohort_id=session.cohort_id)
        return Response(self.get_serializer(session).data)
