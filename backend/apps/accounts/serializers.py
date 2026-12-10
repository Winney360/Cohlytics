from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils.text import slugify
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Membership, User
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
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    organization_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    industry_type = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate_username(self, value: str) -> str:
        cleaned = value.strip()
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return cleaned

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    @transaction.atomic
    def create(self, validated_data: dict) -> User:
        org_name = validated_data.pop("organization_name", "").strip()
        industry_type = validated_data.pop("industry_type", "").strip()
        password = validated_data.pop("password")

        user = User.objects.create_user(password=password, **validated_data)
        if org_name:
            create_organization_with_admin(
                name=org_name,
                owner=user,
                industry_type=industry_type,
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


class AddOrganizationMemberSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=Membership.Role.choices)
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=False, style={"input_type": "password"}
    )

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    @transaction.atomic
    def create(self, validated_data: dict) -> Membership:
        organization = self.context["organization"]
        email = validated_data["email"]
        role = validated_data["role"]

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            raw_username = validated_data.get("username", "").strip()
            if raw_username:
                if User.objects.filter(username__iexact=raw_username).exists():
                    raise serializers.ValidationError(
                        {"username": "A user with this username already exists."}
                    )
                username = raw_username
            else:
                username = _generate_unique_username(email)

            password = validated_data.get("password")
            user = User(
                email=email,
                username=username,
                first_name=validated_data.get("first_name", ""),
                last_name=validated_data.get("last_name", ""),
            )
            if password:
                user.set_password(password)
            else:
                user.set_unusable_password()
            user.save()

        if Membership.objects.filter(user=user, organization=organization).exists():
            raise serializers.ValidationError(
                {"email": "This user already has a membership in this organization."}
            )

        has_default = Membership.objects.filter(user=user, is_default=True).exists()
        return Membership.objects.create(
            user=user,
            organization=organization,
            role=role,
            is_active=True,
            is_default=not has_default,
        )
