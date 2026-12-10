from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.accounts.models import Membership
from apps.accounts.serializers import (
    AddOrganizationMemberSerializer,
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
from apps.common.permissions import IsOrgAdmin, IsOrgTrainerOrAdmin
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
        }
    return {
        "user": UserSummarySerializer(request.user).data,
        "memberships": get_active_memberships_data(request.user),
        "active_organization": active_org,
    }


@extend_schema(tags=["Auth"])
class RegisterView(APIView):
    """Register a new user account (and optionally provision their first organization)."""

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
    http_method_names = ("get", "post", "patch", "delete", "head", "options")

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsOrgTrainerOrAdmin()]
        return [IsOrgAdmin()]

    def get_serializer_class(self):
        if self.action == "create":
            return AddOrganizationMemberSerializer
        return OrganizationMemberSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if getattr(self, "swagger_fake_view", False):
            return context
        if self.request and self.request.user.is_authenticated:
            membership = resolve_tenant_membership(self.request)
            if membership is not None:
                context["organization"] = membership.organization
        return context

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = serializer.save()
        output = OrganizationMemberSerializer(membership)
        return Response(output.data, status=status.HTTP_201_CREATED)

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
