from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.accounts.models import Invitation, Membership, User
from apps.accounts.serializers import (
    InvitationAcceptanceSerializer,
    InvitationCreateSerializer,
    CohlyticsTokenObtainPairSerializer,
    LogoutSerializer,
    MeResponseSerializer,
    MeUpdateSerializer,
    OrganizationMemberSerializer,
    RegisterSerializer,
    SwitchOrganizationSerializer,
    UserSummarySerializer,
    get_active_memberships_data,
)
from apps.common.mixins import TenantScopedMixin
from apps.common.permissions import HasOrganizationMembership, IsOrgAdmin
from apps.common.tenancy import resolve_tenant_membership


def _build_me_payload(request) -> dict:
    active_membership = resolve_tenant_membership(request)
    active_org = None
    if active_membership is not None:
        active_org = {
            "id": active_membership.organization_id,
            "name": active_membership.organization.name,
            "slug": active_membership.organization.slug,
            "role": active_membership.role,
            "onboarding_completed": active_membership.organization.onboarding_completed,
        }
    return {
        "user": UserSummarySerializer(request.user).data,
        "memberships": get_active_memberships_data(request.user),
        "active_organization": active_org,
    }


@extend_schema(tags=["Auth"])
class RegisterView(APIView):
    """Create an admin account and its initial organization for onboarding."""

    permission_classes = (AllowAny,)
    authentication_classes = ()
    serializer_class = RegisterSerializer

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        refresh = RefreshToken.for_user(user)
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": UserSummarySerializer(user).data,
                "memberships": get_active_memberships_data(user),
            },
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["Auth"])
class LoginView(TokenObtainPairView):
    """Obtain JWT access & refresh tokens using email and password."""

    permission_classes = (AllowAny,)
    serializer_class = CohlyticsTokenObtainPairSerializer


@extend_schema(tags=["Auth"])
class RefreshView(TokenRefreshView):
    """Refresh an access token using a valid refresh token."""

    permission_classes = (AllowAny,)


@extend_schema(tags=["Auth"])
class LogoutView(APIView):
    """Blacklist the provided refresh token to log out."""

    permission_classes = (IsAuthenticated,)
    serializer_class = LogoutSerializer

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"detail": "Successfully logged out."}, status=status.HTTP_200_OK)


@extend_schema(tags=["Auth"])
class MeView(APIView):
    """Return or update the authenticated user's profile and active tenant context."""

    permission_classes = (IsAuthenticated,)
    serializer_class = MeResponseSerializer

    @extend_schema(responses={200: MeResponseSerializer})
    def get(self, request):
        return Response(_build_me_payload(request), status=status.HTTP_200_OK)

    @extend_schema(request=MeUpdateSerializer, responses={200: MeResponseSerializer})
    def patch(self, request):
        serializer = MeUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(_build_me_payload(request), status=status.HTTP_200_OK)


@extend_schema(tags=["Auth"])
class SwitchDefaultOrganizationView(APIView):
    """Persist a different active organization membership as the user's default."""

    permission_classes = (IsAuthenticated,)
    serializer_class = SwitchOrganizationSerializer

    def post(self, request):
        serializer = SwitchOrganizationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org_id = serializer.validated_data["organization_id"]

        with transaction.atomic():
            membership = Membership.objects.select_related("organization").filter(
                user=request.user,
                organization_id=org_id,
                is_active=True,
            ).first()
            if membership is None:
                return Response(
                    {"detail": "You do not have an active membership in this organization."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            Membership.objects.filter(user=request.user, is_default=True).exclude(
                pk=membership.pk
            ).update(is_default=False)
            if not membership.is_default:
                membership.is_default = True
                membership.save(update_fields=["is_default", "updated_at"])

        # Clear per-request cache so _build_me_payload reflects the updated default.
        if hasattr(request, "_tenant_membership_cache"):
            delattr(request, "_tenant_membership_cache")

        return Response(_build_me_payload(request), status=status.HTTP_200_OK)


@extend_schema(tags=["Organization Members"])
class OrganizationMemberViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """
    Manage memberships within the active organization.

    Strictly tenant-scoped via TenantScopedMixin: cross-tenant membership IDs
    return 404 Not Found.
    """

    queryset = Membership.objects.select_related("user", "organization").order_by("id")
    serializer_class = OrganizationMemberSerializer
    http_method_names = ("get", "patch", "delete", "head", "options")

    def get_permissions(self):
        return [IsOrgAdmin()]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if getattr(self, "swagger_fake_view", False):
            return context
        if self.request and self.request.user.is_authenticated:
            membership = resolve_tenant_membership(self.request)
            if membership is not None:
                context["organization"] = membership.organization
        return context

    def _ensure_not_last_active_admin(self, instance: Membership, new_role: str | None = None, new_active: bool | None = None):
        was_active_admin = instance.role == Membership.Role.ADMIN and instance.is_active
        if not was_active_admin:
            return
        resulting_role = new_role if new_role is not None else instance.role
        resulting_active = new_active if new_active is not None else instance.is_active
        if resulting_role == Membership.Role.ADMIN and resulting_active:
            return
        other_admins_exist = (
            Membership.objects.filter(
                organization=instance.organization,
                role=Membership.Role.ADMIN,
                is_active=True,
            )
            .exclude(pk=instance.pk)
            .exists()
        )
        if not other_admins_exist:
            raise ValidationError(
                {"detail": "An organization must retain at least one active admin."}
            )

    def perform_update(self, serializer):
        instance = serializer.instance
        new_role = serializer.validated_data.get("role", instance.role)
        new_active = serializer.validated_data.get("is_active", instance.is_active)
        self._ensure_not_last_active_admin(instance, new_role=new_role, new_active=new_active)
        serializer.save()

    def perform_destroy(self, instance):
        self._ensure_not_last_active_admin(instance, new_active=False)
        instance.delete()


@extend_schema(tags=["Invitations"])
class InvitationCreateView(APIView):
    """Admins invite trainers; trainers invite learners into assigned areas."""

    permission_classes = (HasOrganizationMembership,)

    def get(self, request):
        membership = resolve_tenant_membership(request)
        if membership.role not in (Membership.Role.ADMIN, Membership.Role.TRAINER):
            return Response({"detail": "You cannot view invitations."}, status=status.HTTP_403_FORBIDDEN)
        invitations = Invitation.objects.filter(organization=membership.organization, role=Membership.Role.TRAINER if membership.role == Membership.Role.ADMIN else Membership.Role.LEARNER, status=Invitation.Status.PENDING, expires_at__gt=timezone.now())
        if membership.role == Membership.Role.TRAINER:
            invitations = invitations.filter(invited_by=request.user)
        invitations = invitations.order_by("-created_at")[:100]
        return Response([{"id": item.id, "email": item.email, "role": item.role, "status": item.status, "expires_at": item.expires_at, "cohort_name": item.cohort.name if item.cohort else None, "group_name": item.group.name if item.group else None} for item in invitations])

    def post(self, request):
        membership = resolve_tenant_membership(request)
        if membership.role not in (Membership.Role.ADMIN, Membership.Role.TRAINER):
            return Response({"detail": "Only admins and trainers can invite members."}, status=status.HTTP_403_FORBIDDEN)
        role = Membership.Role.TRAINER if membership.role == Membership.Role.ADMIN else Membership.Role.LEARNER
        serializer = InvitationCreateSerializer(data=request.data, context={"request": request, "organization": membership.organization, "role": role})
        serializer.is_valid(raise_exception=True)
        invitation = serializer.save()
        return Response({"id": invitation.id, "email": invitation.email, "role": invitation.role, "status": invitation.status, "expires_at": invitation.expires_at}, status=status.HTTP_201_CREATED)


@extend_schema(tags=["Invitations"])
class InvitationAcceptView(APIView):
    """Accept a single-use invitation and create its role-specific membership."""

    permission_classes = ()
    authentication_classes = ()

    def get(self, request):
        token = request.query_params.get("token", "")
        invitation = Invitation.objects.select_related("organization").filter(token_digest=Invitation.digest_token(token)).first()
        if not invitation or not invitation.is_valid:
            return Response({"detail": "This invitation is invalid, expired, or already used."}, status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.filter(email__iexact=invitation.email).first()
        return Response({"email": invitation.email, "organization_name": invitation.organization.name, "role": invitation.role, "requires_password": not user or not user.has_usable_password()})

    def post(self, request):
        serializer = InvitationAcceptanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response({"detail": "Invitation accepted. Sign in with your email and password.", "email": user.email}, status=status.HTTP_200_OK)
