"""Domain services for Organization & Subscription provisioning."""

from __future__ import annotations

from django.db import transaction
from django.utils.text import slugify

from apps.accounts.models import Membership, User
from apps.orgs.models import Organization, Subscription

PLAN_DEFAULT_MODULES: dict[str, dict[str, bool]] = {
    Organization.Plan.CORE: {
        "cohort_management": True,
        "attendance": True,
        "analytics": False,
        "risk_prediction": False,
        "learning_platform": False,
    },
    Organization.Plan.ANALYTICS: {
        "cohort_management": True,
        "attendance": True,
        "analytics": True,
        "risk_prediction": True,
        "learning_platform": False,
    },
    Organization.Plan.LEARNING_PLATFORM: {
        "cohort_management": True,
        "attendance": True,
        "analytics": True,
        "risk_prediction": True,
        "learning_platform": True,
    },
}


def recommend_subscription_plan(*, usage_mode: str, learners: int, trainers: int, cohorts: int, programs: int) -> str:
    """Recommend a starting tier from declared scale and whether an LMS exists."""
    if usage_mode == Organization.UsageMode.NO_LMS:
        return Organization.Plan.LEARNING_PLATFORM
    if learners > 100 or trainers > 10 or cohorts > 8 or programs > 5:
        return Organization.Plan.ANALYTICS
    return Organization.Plan.CORE


def generate_unique_org_slug(name: str) -> str:
    """Return a unique URL-safe slug derived from `name`."""
    base_slug = slugify(name) or "organization"
    candidate = base_slug
    counter = 2
    while Organization.objects.filter(slug=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base_slug[: 255 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


@transaction.atomic
def create_organization_with_admin(
    *,
    name: str,
    owner: User,
    industry_type: str = "",
    usage_mode: str = "",
    estimated_learners: int = 0,
    estimated_trainers: int = 0,
    estimated_cohorts: int = 0,
    estimated_programs: int = 0,
    plan: str = Organization.Plan.CORE,
    onboarding_completed: bool = True,
    slug: str | None = None,
    make_default: bool = True,
) -> tuple[Organization, Membership]:
    """
    Atomically provision a new Organization, its Subscription, and the owner's
    admin Membership.
    """
    resolved_slug = slug or generate_unique_org_slug(name)
    organization = Organization.objects.create(
        name=name,
        slug=resolved_slug,
        industry_type=industry_type,
        usage_mode=usage_mode,
        estimated_learners=estimated_learners,
        estimated_trainers=estimated_trainers,
        estimated_cohorts=estimated_cohorts,
        estimated_programs=estimated_programs,
        subscription_plan=plan,
        onboarding_completed=onboarding_completed,
    )
    Subscription.objects.create(
        organization=organization,
        plan=plan,
        enabled_modules=PLAN_DEFAULT_MODULES.get(plan, PLAN_DEFAULT_MODULES[Organization.Plan.CORE]),
        payment_status=Subscription.PaymentStatus.TRIAL,
    )

    if make_default:
        Membership.objects.filter(user=owner, is_default=True).update(is_default=False)

    has_any_default = Membership.objects.filter(user=owner, is_default=True).exists()
    membership = Membership.objects.create(
        user=owner,
        organization=organization,
        role=Membership.Role.ADMIN,
        is_active=True,
        is_default=make_default or not has_any_default,
    )
    return organization, membership
