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
    class Meta:
        model = Program
        fields = (
            "id",
            "name",
            "code",
            "description",
            "is_active",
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
                allowed_roles=(Membership.Role.ADMIN, Membership.Role.TRAINER),
            )

        return attrs


class GroupSerializer(TenantSerializerMixin, serializers.ModelSerializer):
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)

    class Meta:
        model = Group
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "name",
            "description",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "cohort_name", "created_at", "updated_at")

    def validate(self, attrs: dict) -> dict:
        org = self.active_organization
        cohort = attrs.get("cohort", getattr(self.instance, "cohort", None))
        name = attrs.get("name", getattr(self.instance, "name", None))

        _require_same_org(cohort, org, "cohort")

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
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)
    group_name = serializers.CharField(source="group.name", read_only=True, default=None)
    trainer_detail = UserSummarySerializer(source="trainer", read_only=True, default=None)

    class Meta:
        model = Session
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "group",
            "group_name",
            "trainer",
            "trainer_detail",
            "title",
            "description",
            "session_date",
            "start_time",
            "duration_minutes",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "cohort_name",
            "group_name",
            "trainer_detail",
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
        trainer = attrs.get("trainer", getattr(self.instance, "trainer", None))

        _require_same_org(cohort, org, "cohort")
        _require_same_org(group, org, "group")

        if group is not None and cohort is not None and group.cohort_id != cohort.id:
            raise serializers.ValidationError(
                {"group": "Selected group does not belong to the selected cohort."}
            )

        if trainer is not None:
            _require_org_role(
                trainer,
                org,
                field_name="trainer",
                allowed_roles=(Membership.Role.ADMIN, Membership.Role.TRAINER),
            )

        return attrs
