"""
Tenant resolution utilities for multi-tenant request isolation.

Design:
- Users can belong to multiple organizations via `accounts.Membership`.
- Each API request resolves the active `Membership` (and therefore active `Organization`)
  AFTER DRF JWT authentication has populated `request.user`:
    1. If `X-Organization-ID` header is present, require an active membership in that org.
    2. Else if `X-Organization-Slug` header is present, require an active membership in that org.
    3. Otherwise fall back to the user's default active membership (or first active one).
- Cross-tenant headers where the user has no active membership raise PermissionDenied (403).
"""

from __future__ import annotations

from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import Membership

ORG_ID_HEADER = "HTTP_X_ORGANIZATION_ID"
ORG_SLUG_HEADER = "HTTP_X_ORGANIZATION_SLUG"


def resolve_tenant_membership(request) -> Membership | None:
    """
    Resolve and cache the active Membership for the authenticated request user.

    Returns None when the user is unauthenticated or has no active memberships
    and no explicit tenant header was sent.
    Raises ValidationError (400) for malformed X-Organization-ID, or
    PermissionDenied (403) when an explicit tenant header targets an org the
    user does not actively belong to.
    """
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return None

    cache = getattr(request, "_tenant_membership_cache", None)
    if cache is not None and cache[0] == user.pk:
        return cache[1]

    base_qs = Membership.objects.select_related(
        "organization", "organization__subscription"
    ).filter(user=user, is_active=True)

    raw_org_id = request.META.get(ORG_ID_HEADER)
    raw_org_slug = request.META.get(ORG_SLUG_HEADER)

    if raw_org_id is not None and raw_org_id != "":
        try:
            org_id = int(raw_org_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                {"detail": "Invalid X-Organization-ID header; expected an integer."}
            ) from exc
        membership = base_qs.filter(organization_id=org_id).first()
        if membership is None:
            raise PermissionDenied(
                "You do not have an active membership in the requested organization."
            )
    elif raw_org_slug:
        membership = base_qs.filter(organization__slug=raw_org_slug.strip()).first()
        if membership is None:
            raise PermissionDenied(
                "You do not have an active membership in the requested organization."
            )
    else:
        membership = base_qs.order_by("-is_default", "id").first()

    request._tenant_membership_cache = (user.pk, membership)
    request.membership = membership
    request.organization = membership.organization if membership else None
    return membership
