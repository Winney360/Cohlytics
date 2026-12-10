from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from apps.common.permissions import HasOrganizationMembership, IsOrgAdmin
from apps.common.tenancy import resolve_tenant_membership
from apps.orgs.models import Organization
from apps.orgs.serializers import (
    CurrentOrganizationUpdateSerializer,
    OrganizationSerializer,
)


class OrganizationListCreateView(generics.ListCreateAPIView):
    """
    GET: List organizations where the authenticated user holds an active membership.
    POST: Create a new organization and assign the creator as its Admin.
    """

    serializer_class = OrganizationSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Organization.objects.none()
        return (
            Organization.objects.select_related("subscription")
            .filter(memberships__user=self.request.user, memberships__is_active=True)
            .distinct()
        )


@extend_schema(tags=["Organizations"])
class CurrentOrganizationView(generics.RetrieveUpdateAPIView):
    """Retrieve or update the active tenant organization (resolved via header or default)."""

    serializer_class = CurrentOrganizationUpdateSerializer

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsOrgAdmin()]
        return [HasOrganizationMembership()]

    def get_object(self):
        return resolve_tenant_membership(self.request).organization
