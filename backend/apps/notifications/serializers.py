from rest_framework import serializers

from apps.accounts.models import Membership
from apps.accounts.serializers import UserSummarySerializer
from apps.cohorts.models import Session
from apps.cohorts.serializers import TenantSerializerMixin, _require_same_org
from apps.notifications.models import Announcement, Notification


class AnnouncementSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    author_detail = UserSummarySerializer(source="author", read_only=True, default=None)
    cohort_name = serializers.CharField(source="cohort.name", read_only=True, default=None)
    group_name = serializers.CharField(source="group.name", read_only=True, default=None)

    class Meta:
        model = Announcement
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "group",
            "group_name",
            "author",
            "author_detail",
            "title",
            "body",
            "category",
            "is_pinned",
            "published_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "cohort_name",
            "group_name",
            "author",
            "author_detail",
            "published_at",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        cohort = attrs.get("cohort", getattr(self.instance, "cohort", None))
        group = attrs.get("group", getattr(self.instance, "group", None))

        _require_same_org(cohort, org, "cohort")
        _require_same_org(group, org, "group")

        request = self.context.get("request")
        if request and request.user.is_authenticated:
            membership = request.membership if hasattr(request, "membership") else None
            if membership and membership.role == Membership.Role.TRAINER and cohort is None:
                raise serializers.ValidationError({"cohort": "Trainers may only announce to assigned cohorts or groups."})
        if request and request.user.is_authenticated and cohort is not None:
            from django.db.models import Q
            if not cohort.__class__.objects.filter(pk=cohort.pk).filter(
                Q(trainers=request.user)
                | Q(program__trainers=request.user)
                | Q(groups__trainers=request.user)
            ).exists():
                raise serializers.ValidationError({"cohort": "You are not assigned to this cohort."})

        if group is not None and cohort is None:
            raise serializers.ValidationError(
                {"group": "A cohort must be selected when targeting a specific group."}
            )
        if group is not None and cohort is not None and group.cohort_id != cohort.id:
            raise serializers.ValidationError(
                {"group": "Selected group does not belong to the selected cohort."}
            )
        return attrs


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = (
            "id",
            "notification_type",
            "announcement",
            "session",
            "risk_snapshot",
            "title",
            "message",
            "is_read",
            "read_at",
            "metadata",
            "created_at",
        )
        read_only_fields = fields


class SessionReminderSerializer(TenantSerializerMixin, serializers.Serializer):
    session = serializers.PrimaryKeyRelatedField(queryset=Session.objects.all())
    message = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_session(self, value: Session) -> Session:
        _require_same_org(value, self.active_organization, "session")
        if value.status == Session.Status.CANCELLED:
            raise serializers.ValidationError("Cannot send reminders for a cancelled session.")
        return value


class SessionReminderResponseSerializer(serializers.Serializer):
    session_id = serializers.IntegerField()
    notifications_sent = serializers.IntegerField()


class UnreadCountSerializer(serializers.Serializer):
    unread_count = serializers.IntegerField()


class MarkAllReadResponseSerializer(serializers.Serializer):
    marked_read = serializers.IntegerField()
