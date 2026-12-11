"""Tenant-aware DRF permission classes."""

from rest_framework.permissions import BasePermission

from apps.accounts.models import Membership
from apps.common.tenancy import resolve_tenant_membership


class HasOrganizationMembership(BasePermission):
    """Requires an authenticated user with a resolved active organization membership."""

    message = "An active organization membership is required."
    allowed_roles: tuple[str, ...] | None = None

    def has_permission(self, request, view) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False

        membership = resolve_tenant_membership(request)
        if membership is None:
            return False

        if self.allowed_roles is not None and membership.role not in self.allowed_roles:
            self.message = "You do not have the required role in this organization."
            return False

        return True


class IsOrgAdmin(HasOrganizationMembership):
    """Allows access only to admins of the active organization."""

    allowed_roles = (Membership.Role.ADMIN,)


class IsOrgTrainer(HasOrganizationMembership):
    """Allows access only to trainers in the active organization."""

    allowed_roles = (Membership.Role.TRAINER,)


class IsOrgLearner(HasOrganizationMembership):
    """Allows access only to learners in the active organization."""

    allowed_roles = (Membership.Role.LEARNER,)


class IsOrgTrainerOrAdmin(HasOrganizationMembership):
    """Allows access to trainers and admins of the active organization."""

    allowed_roles = (Membership.Role.ADMIN, Membership.Role.TRAINER)


class HasSubscriptionModule(BasePermission):
    required_module = ""
    message = "This feature is not included in the organization’s current plan."

    def has_permission(self, request, view) -> bool:
        membership = resolve_tenant_membership(request)
        return bool(
            membership
            and membership.organization.subscription.enabled_modules.get(self.required_module, False)
        )


class HasAnalyticsModule(HasSubscriptionModule):
    required_module = "analytics"


class HasRiskPredictionModule(HasSubscriptionModule):
    required_module = "risk_prediction"
