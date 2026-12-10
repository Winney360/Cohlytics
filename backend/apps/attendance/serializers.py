from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import UserSummarySerializer
from apps.attendance.models import Attendance, Milestone, MilestoneProgress
from apps.cohorts.models import Cohort, Enrollment, Session
from apps.cohorts.serializers import TenantSerializerMixin, _require_same_org


def _require_enrolled_in_session(learner: User, session: Session, field_name: str = "learner") -> None:
    qs = Enrollment.objects.filter(
        organization=session.organization,
        cohort=session.cohort,
        learner=learner,
    ).exclude(status=Enrollment.Status.DROPPED)
    enrollment = qs.first()
    if enrollment is None:
        raise serializers.ValidationError(
            {field_name: "Learner is not actively enrolled in this session's cohort."}
        )
    if session.group_id is not None and enrollment.group_id != session.group_id:
        raise serializers.ValidationError(
            {field_name: "Learner does not belong to the group assigned to this session."}
        )


def _validate_score_0_100(value: int | None) -> int | None:
    if value is not None and not (0 <= value <= 100):
        raise serializers.ValidationError("Score must be between 0 and 100.")
    return value


class AttendanceSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    session_title = serializers.CharField(source="session.title", read_only=True)
    learner_detail = UserSummarySerializer(source="learner", read_only=True)
    verified_by_email = serializers.EmailField(
        source="verified_by.email", read_only=True, default=None
    )

    class Meta:
        model = Attendance
        fields = (
            "id",
            "session",
            "session_title",
            "learner",
            "learner_detail",
            "status",
            "participation_score",
            "is_verified",
            "verified_by",
            "verified_by_email",
            "verified_at",
            "checked_in_at",
            "verification_details",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "session_title",
            "learner_detail",
            "verified_by",
            "verified_by_email",
            "verified_at",
            "checked_in_at",
            "created_at",
            "updated_at",
        )

    def validate_participation_score(self, value: int | None) -> int | None:
        return _validate_score_0_100(value)

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        session = attrs.get("session", getattr(self.instance, "session", None))
        learner = attrs.get("learner", getattr(self.instance, "learner", None))

        _require_same_org(session, org, "session")

        if session is not None and learner is not None:
            _require_enrolled_in_session(learner, session, field_name="learner")
            dup_qs = Attendance.objects.filter(session=session, learner=learner)
            if self.instance is not None:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    {"learner": "Attendance for this learner and session already exists."}
                )

        return attrs


class BulkAttendanceRecordItemSerializer(serializers.Serializer):
    learner = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    status = serializers.ChoiceField(choices=Attendance.Status.choices)
    participation_score = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=100
    )
    is_verified = serializers.BooleanField(required=False, default=True)
    verification_details = serializers.JSONField(required=False, default=dict)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class BulkAttendanceSerializer(TenantSerializerMixin, serializers.Serializer):
    session = serializers.PrimaryKeyRelatedField(queryset=Session.objects.all())
    records = BulkAttendanceRecordItemSerializer(many=True, min_length=1)

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        session = attrs["session"]
        _require_same_org(session, org, "session")

        seen_learners: set[int] = set()
        for item in attrs["records"]:
            learner = item["learner"]
            if learner.id in seen_learners:
                raise serializers.ValidationError(
                    {"records": f"Duplicate learner ID {learner.id} in bulk payload."}
                )
            seen_learners.add(learner.id)
            _require_enrolled_in_session(learner, session, field_name="records")

        return attrs

    @transaction.atomic
    def save(self, *, verified_by: User) -> list[Attendance]:
        session: Session = self.validated_data["session"]
        now = timezone.now()
        saved: list[Attendance] = []

        for item in self.validated_data["records"]:
            is_verified = item.get("is_verified", True)
            defaults = {
                "organization": session.organization,
                "status": item["status"],
                "participation_score": item.get("participation_score"),
                "is_verified": is_verified,
                "verified_by": verified_by if is_verified else None,
                "verified_at": now if is_verified else None,
                "verification_details": item.get("verification_details")
                or {"method": "trainer_bulk"},
                "notes": item.get("notes", ""),
            }
            obj, _ = Attendance.objects.update_or_create(
                session=session,
                learner=item["learner"],
                defaults=defaults,
            )
            saved.append(obj)
        return saved


class SelfCheckInSerializer(TenantSerializerMixin, serializers.Serializer):
    session = serializers.PrimaryKeyRelatedField(queryset=Session.objects.all())
    verification_details = serializers.JSONField(required=False, default=dict)

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        user = self.context["request"].user
        session: Session = attrs["session"]

        _require_same_org(session, org, "session")

        if session.status not in (Session.Status.SCHEDULED, Session.Status.IN_PROGRESS):
            raise serializers.ValidationError(
                {"session": "Self check-in is only allowed for scheduled or in-progress sessions."}
            )

        _require_enrolled_in_session(user, session, field_name="session")

        existing = Attendance.objects.filter(session=session, learner=user).first()
        if existing is not None and existing.is_verified:
            raise serializers.ValidationError(
                {"session": "Your attendance for this session has already been verified."}
            )

        return attrs

    def save(self) -> Attendance:
        user = self.context["request"].user
        session: Session = self.validated_data["session"]
        details = {"method": "self_checkin", **self.validated_data.get("verification_details", {})}
        obj, _ = Attendance.objects.update_or_create(
            session=session,
            learner=user,
            defaults={
                "organization": session.organization,
                "status": Attendance.Status.PRESENT,
                "is_verified": False,
                "checked_in_at": timezone.now(),
                "verification_details": details,
            },
        )
        return obj


class VerifyAttendanceSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Attendance.Status.choices, required=False)
    participation_score = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=100
    )
    notes = serializers.CharField(required=False, allow_blank=True)
    verification_details = serializers.JSONField(required=False)


class MilestoneSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)

    class Meta:
        model = Milestone
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "title",
            "description",
            "due_date",
            "weight",
            "order",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "cohort_name", "created_at", "updated_at")

    def validate_weight(self, value: int) -> int:
        if value <= 0:
            raise serializers.ValidationError("Weight must be greater than 0.")
        return value

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        cohort: Cohort | None = attrs.get("cohort", getattr(self.instance, "cohort", None))
        title = attrs.get("title", getattr(self.instance, "title", None))

        _require_same_org(cohort, org, "cohort")

        if cohort is not None and title is not None:
            dup_qs = Milestone.objects.filter(cohort=cohort, title=title)
            if self.instance is not None:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    {"title": "A milestone with this title already exists in this cohort."}
                )
        return attrs


class MilestoneProgressSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    milestone_title = serializers.CharField(source="milestone.title", read_only=True)
    learner_detail = UserSummarySerializer(source="learner", read_only=True)

    class Meta:
        model = MilestoneProgress
        fields = (
            "id",
            "milestone",
            "milestone_title",
            "learner",
            "learner_detail",
            "status",
            "score",
            "completed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "milestone_title",
            "learner_detail",
            "completed_at",
            "created_at",
            "updated_at",
        )

    def validate_score(self, value: int | None) -> int | None:
        return _validate_score_0_100(value)

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        milestone: Milestone | None = attrs.get(
            "milestone", getattr(self.instance, "milestone", None)
        )
        learner: User | None = attrs.get("learner", getattr(self.instance, "learner", None))

        _require_same_org(milestone, org, "milestone")

        if milestone is not None and learner is not None:
            enrolled = (
                Enrollment.objects.filter(
                    organization=org,
                    cohort=milestone.cohort,
                    learner=learner,
                )
                .exclude(status=Enrollment.Status.DROPPED)
                .exists()
            )
            if not enrolled:
                raise serializers.ValidationError(
                    {"learner": "Learner is not enrolled in this milestone's cohort."}
                )

            dup_qs = MilestoneProgress.objects.filter(milestone=milestone, learner=learner)
            if self.instance is not None:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    {"learner": "Progress for this learner and milestone already exists."}
                )

        return attrs


class LearnerProgressSummarySerializer(serializers.Serializer):
    cohort_id = serializers.IntegerField()
    cohort_name = serializers.CharField()
    program_name = serializers.CharField()
    learner_id = serializers.IntegerField()
    learner_email = serializers.EmailField()
    learner_name = serializers.CharField()
    enrollment_status = serializers.CharField()
    sessions_total = serializers.IntegerField()
    sessions_attended = serializers.IntegerField()
    sessions_late = serializers.IntegerField()
    sessions_absent = serializers.IntegerField()
    sessions_excused = serializers.IntegerField()
    attendance_rate = serializers.FloatField()
    avg_participation = serializers.FloatField(allow_null=True)
    participation_level = serializers.CharField()
    milestones_total = serializers.IntegerField()
    milestones_completed = serializers.IntegerField()
    milestone_completion_rate = serializers.FloatField()
    overall_progress = serializers.FloatField()
