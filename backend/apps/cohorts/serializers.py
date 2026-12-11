from rest_framework import serializers

from apps.accounts.models import Membership, User
from apps.accounts.serializers import UserSummarySerializer
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session


def _require_same_org(obj, organization, field_name: str) -> None:
    if obj is not None and obj.organization_id != organization.id:
        raise serializers.ValidationError(
            {field_name: f"Selected {field_name} does not belong to the active organization."}
        )


def _require_org_role(
    user: User,
    organization,
    *,
    field_name: str,
    allowed_roles: tuple[str, ...],
) -> None:
    has_role = Membership.objects.filter(
        user=user,
        organization=organization,
        is_active=True,
        role__in=allowed_roles,
    ).exists()
    if not has_role:
        raise serializers.ValidationError(
            {
                field_name: (
                    f"User must hold an active {', '.join(allowed_roles)} membership "
                    "in the active organization."
                )
            }
        )


class TenantSerializerMixin:
    """Provides active-organization lookup from serializer context."""

    @property
    def active_organization(self):
        return self.context["organization"]


class ProgramSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    trainers = serializers.PrimaryKeyRelatedField(many=True, queryset=User.objects.all(), required=False)
    trainer_details = UserSummarySerializer(source="trainers", many=True, read_only=True)

    class Meta:
        model = Program
        fields = (
            "id",
            "name",
            "code",
            "description",
            "is_active",
            "trainers",
            "trainer_details",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def validate_name(self, value: str) -> str:
        qs = Program.objects.filter(organization=self.active_organization, name=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                "A program with this name already exists in this organization."
            )
        return value

    def validate_trainers(self, trainers):
        for trainer in trainers:
            _require_org_role(trainer, self.active_organization, field_name="trainers", allowed_roles=(Membership.Role.TRAINER,))
        return trainers


class CohortSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    program_name = serializers.CharField(source="program.name", read_only=True)
    trainers = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=User.objects.all(),
        required=False,
    )
    trainer_details = UserSummarySerializer(source="trainers", many=True, read_only=True)

    class Meta:
        model = Cohort
        fields = (
            "id",
            "program",
            "program_name",
            "name",
            "status",
            "start_date",
            "end_date",
            "trainers",
            "trainer_details",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "program_name", "trainer_details", "created_at", "updated_at")

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        program = attrs.get("program", getattr(self.instance, "program", None))
        name = attrs.get("name", getattr(self.instance, "name", None))
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end_date = attrs.get("end_date", getattr(self.instance, "end_date", None))

        _require_same_org(program, org, "program")

        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError(
                {"end_date": "End date cannot be earlier than start date."}
            )

        if program is not None and name is not None:
            dup_qs = Cohort.objects.filter(program=program, name=name)
            if self.instance is not None:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    {"name": "A cohort with this name already exists in this program."}
                )

        for trainer in attrs.get("trainers", []):
            _require_org_role(
                trainer,
                org,
                field_name="trainers",
                allowed_roles=(Membership.Role.TRAINER,),
            )

        return attrs


class GroupSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)
    trainers = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    trainer_details = UserSummarySerializer(source="trainers", many=True, read_only=True)

    class Meta:
        model = Group
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "name",
            "code",
            "description",
            "trainers",
            "trainer_details",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "cohort_name", "code", "created_at", "updated_at")

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        cohort = attrs.get("cohort", getattr(self.instance, "cohort", None))
        name = attrs.get("name", getattr(self.instance, "name", None))

        _require_same_org(cohort, org, "cohort")

        request = self.context.get("request")
        if request and request.user.is_authenticated and cohort is not None:
            membership = Membership.objects.filter(user=request.user, organization=org, is_active=True).first()
            assigned_parent = cohort.trainers.filter(pk=request.user.pk).exists() or cohort.program.trainers.filter(pk=request.user.pk).exists()
            assigned_group = self.instance is not None and self.instance.trainers.filter(pk=request.user.pk).exists()
            if assigned_group and not assigned_parent and cohort.pk != self.instance.cohort_id:
                raise serializers.ValidationError({"cohort": "A group can only be moved by a trainer assigned to both cohorts."})
            if membership and membership.role == Membership.Role.TRAINER and not (assigned_parent or assigned_group):
                raise serializers.ValidationError({"cohort": "You may create groups only inside a cohort assigned to you."})

        for trainer in attrs.get("trainers", []):
            _require_org_role(trainer, org, field_name="trainers", allowed_roles=(Membership.Role.TRAINER,))

        if cohort is not None and name is not None:
            dup_qs = Group.objects.filter(cohort=cohort, name=name)
            if self.instance is not None:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    {"name": "A group with this name already exists in this cohort."}
                )

        return attrs


class EnrollmentSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)
    group_name = serializers.CharField(source="group.name", read_only=True, default=None)
    learner_detail = UserSummarySerializer(source="learner", read_only=True)

    class Meta:
        model = Enrollment
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "group",
            "group_name",
            "learner",
            "learner_detail",
            "status",
            "enrolled_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "cohort_name",
            "group_name",
            "learner_detail",
            "enrolled_at",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        cohort = attrs.get("cohort", getattr(self.instance, "cohort", None))
        group = attrs.get("group", getattr(self.instance, "group", None))
        learner = attrs.get("learner", getattr(self.instance, "learner", None))

        _require_same_org(cohort, org, "cohort")
        _require_same_org(group, org, "group")

        if group is not None and cohort is not None and group.cohort_id != cohort.id:
            raise serializers.ValidationError(
                {"group": "Selected group does not belong to the selected cohort."}
            )

        if learner is not None:
            _require_org_role(
                learner,
                org,
                field_name="learner",
                allowed_roles=(Membership.Role.LEARNER,),
            )

        request = self.context.get("request")
        if request and request.user.is_authenticated:
            membership = Membership.objects.filter(user=request.user, organization=org, is_active=True).first()
            if membership and membership.role == Membership.Role.TRAINER:
                if group is None:
                    raise serializers.ValidationError({"group": "Select the learner's group."})
                assigned = (
                    cohort.trainers.filter(pk=request.user.pk).exists()
                    or cohort.program.trainers.filter(pk=request.user.pk).exists()
                    or (group is not None and group.trainers.filter(pk=request.user.pk).exists())
                )
                if not assigned:
                    raise serializers.ValidationError({"cohort": "You may only enroll learners in an assigned cohort or group."})

        if cohort is not None and learner is not None:
            dup_qs = Enrollment.objects.filter(cohort=cohort, learner=learner)
            if self.instance is not None:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    {"learner": "This learner is already enrolled in the selected cohort."}
                )

        return attrs


class SessionSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    program_id = serializers.IntegerField(source="cohort.program_id", read_only=True)
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)
    group_name = serializers.CharField(source="group.name", read_only=True, default=None)
    trainer_detail = UserSummarySerializer(source="trainer", read_only=True, default=None)
    target_groups = serializers.PrimaryKeyRelatedField(many=True, queryset=Group.objects.all(), required=False)

    class Meta:
        model = Session
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "program_id",
            "group",
            "group_name",
            "target_groups",
            "trainer",
            "trainer_detail",
            "title",
            "description",
            "session_date",
            "start_time",
            "end_time",
            "duration_minutes",
            "meeting_platform",
            "meeting_link",
            "attendance_opens_at",
            "attendance_closes_at",
            "is_published",
            "attendance_opened_at",
            "attendance_closed_at",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "cohort_name",
            "group_name",
            "trainer_detail",
            "trainer",
            "is_published",
            "attendance_opened_at",
            "attendance_closed_at",
            "created_at",
            "updated_at",
        )

    def validate_duration_minutes(self, value: int) -> int:
        if value <= 0:
            raise serializers.ValidationError("Duration must be greater than 0 minutes.")
        return value

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        cohort = attrs.get("cohort", getattr(self.instance, "cohort", None))
        group = attrs.get("group", getattr(self.instance, "group", None))
        target_groups = attrs.get("target_groups")
        trainer = attrs.get("trainer", getattr(self.instance, "trainer", None))

        _require_same_org(cohort, org, "cohort")
        _require_same_org(group, org, "group")

        if group is not None and cohort is not None and group.cohort_id != cohort.id:
            raise serializers.ValidationError(
                {"group": "Selected group does not belong to the selected cohort."}
            )

        if target_groups is not None:
            for target_group in target_groups:
                if target_group.organization_id != org.id or target_group.cohort_id != cohort.id:
                    raise serializers.ValidationError({"target_groups": "Every target group must belong to the selected cohort."})

        start_time = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end_time = attrs.get("end_time", getattr(self.instance, "end_time", None))
        if start_time and end_time and end_time <= start_time:
            raise serializers.ValidationError({"end_time": "End time must be after start time."})

        attendance_opens = attrs.get("attendance_opens_at", getattr(self.instance, "attendance_opens_at", None))
        attendance_closes = attrs.get("attendance_closes_at", getattr(self.instance, "attendance_closes_at", None))
        if attendance_opens and attendance_closes and attendance_closes <= attendance_opens:
            raise serializers.ValidationError({"attendance_closes_at": "Attendance must close after it opens."})

        if trainer is not None:
            _require_org_role(
                trainer,
                org,
                field_name="trainer",
                allowed_roles=(Membership.Role.TRAINER,),
            )

        request = self.context.get("request")
        if request and request.user.is_authenticated:
            has_area = (
                cohort.trainers.filter(pk=request.user.pk).exists()
                or cohort.program.trainers.filter(pk=request.user.pk).exists()
                or (group is not None and group.trainers.filter(pk=request.user.pk).exists())
            )
            if target_groups is not None and any(g.trainers.filter(pk=request.user.pk).exists() for g in target_groups):
                has_area = True
            if not has_area:
                raise serializers.ValidationError({"cohort": "You may only schedule sessions for an assigned cohort or group."})

        return attrs
