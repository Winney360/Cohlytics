from django.contrib.auth.password_validation import validate_password
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils.text import slugify
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Invitation, Membership, User
from apps.cohorts.models import Cohort, Group, Program, Enrollment
from apps.orgs.models import Organization
from apps.orgs.services import create_organization_with_admin


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "email", "username", "first_name", "last_name")
        read_only_fields = ("id", "email")


class MembershipSummarySerializer(serializers.ModelSerializer):
    organization_id = serializers.IntegerField(source="organization.id", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_slug = serializers.CharField(source="organization.slug", read_only=True)

    class Meta:
        model = Membership
        fields = (
            "id",
            "organization_id",
            "organization_name",
            "organization_slug",
            "role",
            "is_active",
            "is_default",
        )
        read_only_fields = fields


def get_active_memberships_data(user: User) -> list[dict]:
    memberships = (
        Membership.objects.select_related("organization")
        .filter(user=user, is_active=True)
        .order_by("-is_default", "id")
    )
    return MembershipSummarySerializer(memberships, many=True).data


class CohlyticsTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Issues JWT tokens along with user profile and active organization memberships."""

    def validate(self, attrs: dict) -> dict:
        data = super().validate(attrs)
        data["user"] = UserSummarySerializer(self.user).data
        data["memberships"] = get_active_memberships_data(self.user)
        return data


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    organization_name = serializers.CharField(max_length=255, required=True, allow_blank=False)

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate_username(self, value: str) -> str:
        cleaned = value.strip()
        if cleaned and User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return cleaned

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    @transaction.atomic
    def create(self, validated_data: dict) -> User:
        org_name = validated_data.pop("organization_name").strip()
        password = validated_data.pop("password")
        username = validated_data.pop("username", "").strip() or _generate_unique_username(validated_data["email"])

        user = User.objects.create_user(password=password, username=username, **validated_data)
        create_organization_with_admin(
            name=org_name,
            owner=user,
            plan=Organization.Plan.CORE,
            onboarding_completed=False,
            make_default=True,
        )
        return user


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()

    def validate(self, attrs: dict) -> dict:
        self.token = attrs["refresh"]
        return attrs

    def save(self, **kwargs) -> None:
        try:
            RefreshToken(self.token).blacklist()
        except TokenError as exc:
            raise serializers.ValidationError({"refresh": "Invalid or expired refresh token."}) from exc


class MeUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name")

    def validate_username(self, value: str) -> str:
        cleaned = value.strip()
        if User.objects.filter(username__iexact=cleaned).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return cleaned


class ActiveOrganizationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    slug = serializers.CharField()
    role = serializers.ChoiceField(choices=Membership.Role.choices)
    onboarding_completed = serializers.BooleanField()


class MeResponseSerializer(serializers.Serializer):
    user = UserSummarySerializer()
    memberships = MembershipSummarySerializer(many=True)
    active_organization = ActiveOrganizationSerializer(allow_null=True)


class SwitchOrganizationSerializer(serializers.Serializer):
    organization_id = serializers.IntegerField()


class OrganizationMemberSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ("id", "user", "role", "is_active", "is_default", "created_at")
        read_only_fields = ("id", "user", "is_default", "created_at")


def _generate_unique_username(email: str) -> str:
    local_part = slugify(email.split("@")[0]) or "user"
    candidate = local_part[:140]
    counter = 2
    while User.objects.filter(username__iexact=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{local_part[: 140 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


class InvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    program = serializers.PrimaryKeyRelatedField(queryset=Program.objects.all(), required=False, allow_null=True)
    cohort = serializers.PrimaryKeyRelatedField(queryset=Cohort.objects.all(), required=False, allow_null=True)
    group = serializers.PrimaryKeyRelatedField(queryset=Group.objects.all(), required=False, allow_null=True)

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        org = self.context["organization"]
        inviter = self.context["request"].user
        role = self.context["role"]
        email = attrs["email"]
        if Membership.objects.filter(organization=org, user__email__iexact=email).exists():
            raise serializers.ValidationError({"email": "This person already belongs to the organization."})
        program, cohort, group = attrs.get("program"), attrs.get("cohort"), attrs.get("group")
        for field, obj in (("program", program), ("cohort", cohort), ("group", group)):
            if obj and obj.organization_id != org.id:
                raise serializers.ValidationError({field: "Selected learning area is outside this organization."})
        if cohort and program and cohort.program_id != program.id:
            raise serializers.ValidationError({"cohort": "Selected cohort does not belong to the selected program."})
        if group and (not cohort or group.cohort_id != cohort.id):
            raise serializers.ValidationError({"group": "Select a group from the selected cohort."})
        if role == Membership.Role.TRAINER:
            if not program and not cohort:
                raise serializers.ValidationError({"cohort": "Assign the trainer to a program or cohort."})
        else:
            if not cohort:
                raise serializers.ValidationError({"cohort": "Select the learner's cohort."})
            if not group:
                raise serializers.ValidationError({"group": "Select the learner's group."})
            from apps.common.assignments import assigned_full_cohort_ids, assigned_group_ids
            groups = assigned_group_ids(user=inviter, organization=org)
            if group.id not in groups:
                raise serializers.ValidationError({"cohort": "You may only invite learners into your assigned cohort or group."})
            if group and group.cohort_id != cohort.id:
                raise serializers.ValidationError({"group": "Select a group from the selected cohort."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        org = self.context["organization"]
        request = self.context["request"]
        role = self.context["role"]
        Invitation.objects.filter(organization=org, email__iexact=validated_data["email"], status=Invitation.Status.PENDING).update(status=Invitation.Status.REVOKED)
        token, digest = Invitation.issue_token()
        cohort = validated_data.get("cohort")
        program = validated_data.get("program") or (cohort.program if cohort else None)
        invitation = Invitation.objects.create(
            organization=org,
            email=validated_data["email"],
            role=role,
            first_name=validated_data.get("first_name", ""),
            last_name=validated_data.get("last_name", ""),
            program=program,
            cohort=cohort,
            group=validated_data.get("group"),
            token_digest=digest,
            expires_at=Invitation.default_expiry(),
            invited_by=request.user,
        )
        frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:5173").rstrip("/")
        link = f"{frontend_url}/accept-invitation?token={token}"
        program_name = program.name if program else "Not assigned"
        cohort_name = cohort.name if cohort else "Not assigned"
        group_name = validated_data["group"].name if validated_data.get("group") else "Not assigned"
        send_mail(
            f"Invitation to join {org.name} on Cohlytics",
            f"You have been invited to join Cohlytics.\n\nOrganization: {org.name}\nProgram: {program_name}\nCohort: {cohort_name}\nGroup: {group_name}\nRole: {role}\n\nAccept your invitation here: {link}\nThis link expires in 7 days.",
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=[invitation.email],
            fail_silently=False,
        )
        self.invitation = invitation
        return invitation


class InvitationAcceptanceSerializer(serializers.Serializer):
    token = serializers.CharField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=False)

    def validate(self, attrs):
        invitation = Invitation.objects.select_related("organization", "program", "cohort", "group").filter(
            token_digest=Invitation.digest_token(attrs["token"])
        ).first()
        if not invitation or not invitation.is_valid:
            raise serializers.ValidationError({"token": "This invitation is invalid, expired, or already used."})
        user = User.objects.filter(email__iexact=invitation.email).first()
        if user:
            if not user.is_active:
                raise serializers.ValidationError({"email": "This account is disabled. Contact an organization admin."})
            if not user.has_usable_password() and not attrs.get("password"):
                raise serializers.ValidationError({"password": "Create a password to accept this invitation."})
        elif not attrs.get("password"):
            raise serializers.ValidationError({"password": "Create a password to accept this invitation."})
        if attrs.get("password") and (user is None or not user.has_usable_password()):
            validate_password(attrs["password"], user=user)
        attrs["invitation"] = invitation
        attrs["existing_user"] = user
        return attrs

    @transaction.atomic
    def save(self):
        invitation = Invitation.objects.select_for_update().select_related("organization", "program", "cohort", "group").get(pk=self.validated_data["invitation"].pk)
        if not invitation.is_valid:
            raise serializers.ValidationError({"token": "This invitation is invalid, expired, or already used."})
        user = self.validated_data["existing_user"]
        password = self.validated_data.get("password")
        if user is None:
            user = User.objects.create_user(
                email=invitation.email,
                username=_generate_unique_username(invitation.email),
                first_name=invitation.first_name,
                last_name=invitation.last_name,
                password=password,
            )
        elif password and not user.has_usable_password():
            user.set_password(password)
            user.save(update_fields=("password",))
        Membership.objects.create(user=user, organization=invitation.organization, role=invitation.role, is_active=True, is_default=not Membership.objects.filter(user=user, is_default=True).exists())
        if invitation.role == Membership.Role.TRAINER:
            if invitation.program_id:
                invitation.program.trainers.add(user)
            if invitation.cohort_id:
                invitation.cohort.trainers.add(user)
            if invitation.group_id:
                invitation.group.trainers.add(user)
        elif invitation.cohort_id:
            Enrollment.objects.create(
                organization=invitation.organization,
                cohort=invitation.cohort,
                group=invitation.group,
                learner=user,
            )
            from apps.attendance.services import refresh_cohort_progress
            refresh_cohort_progress(organization=invitation.organization, cohort_id=invitation.cohort_id, learner_ids={user.id})
        invitation.status = Invitation.Status.ACCEPTED
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=("status", "accepted_at", "updated_at"))
        return user
