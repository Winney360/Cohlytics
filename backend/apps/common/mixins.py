"""ViewSet/View mixins that enforce strict tenant scoping."""

from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied

from apps.common.permissions import HasOrganizationMembership, IsOrgAdmin
from apps.common.tenancy import resolve_tenant_membership


class TenantScopedMixin:
    """
    Filters querysets by the resolved organization and binds newly created rows
    to that organization automatically.
    """

    def get_membership(self):
        membership = resolve_tenant_membership(self.request)
        if membership is None:
            raise PermissionDenied("An active organization membership is required.")
        return membership

    def get_organization(self):
        return self.get_membership().organization

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return super().get_queryset().none()
        return super().get_queryset().filter(organization=self.get_organization())

    def perform_create(self, serializer):
        serializer.save(organization=self.get_organization())


class TenantModelViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """Shared base ViewSet providing tenant context and default read/write permissions."""

    read_permission_class = HasOrganizationMembership
    write_permission_class = IsOrgAdmin

    def get_permissions(self):
        action_fn = getattr(self, self.action or "", None)
        if action_fn is not None and "permission_classes" in getattr(action_fn, "kwargs", {}):
            return super().get_permissions()
        if self.action in ("list", "retrieve"):
            return [self.read_permission_class()]
        return [self.write_permission_class()]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if getattr(self, "swagger_fake_view", False):
            return context
        if self.request and self.request.user.is_authenticated:
            membership = resolve_tenant_membership(self.request)
            if membership is not None:
                context["organization"] = membership.organization
        return context
