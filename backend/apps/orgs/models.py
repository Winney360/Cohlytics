"""
Organization and Subscription models.

DB learning notes:
- Organization is the "tenant" root. Almost every other business table points
  to an organization through a foreign key.
- Subscription is OneToOne with Organization:
    * OneToOne = a ForeignKey + unique constraint.
    * It means each organization has exactly one subscription row.
  We keep plan on Organization too as a denormalized convenience for quick reads
  (the subscription is the source of truth).
- JSONField stores structured module flags (Postgres stores this as jsonb).
"""

from django.db import models

from apps.common.models import TimeStampedModel


class Organization(TimeStampedModel):
    class UsageMode(models.TextChoices):
        NO_LMS = "no_lms", "No LMS"
        HAS_LMS = "has_lms", "Has LMS"

    class Plan(models.TextChoices):
        CORE = "core", "Core"
        ANALYTICS = "analytics", "Analytics"
        LEARNING_PLATFORM = "learning_platform", "Learning Platform"

    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    industry_type = models.CharField(max_length=120, blank=True)
    usage_mode = models.CharField(max_length=20, choices=UsageMode.choices, blank=True)
    estimated_learners = models.PositiveIntegerField(default=0)
    estimated_trainers = models.PositiveIntegerField(default=0)
    estimated_cohorts = models.PositiveIntegerField(default=0)
    estimated_programs = models.PositiveIntegerField(default=0)
    onboarding_completed = models.BooleanField(default=True)
    subscription_plan = models.CharField(
        max_length=30,
        choices=Plan.choices,
        default=Plan.CORE,
    )

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Subscription(TimeStampedModel):
    class Plan(models.TextChoices):
        CORE = "core", "Core"
        ANALYTICS = "analytics", "Analytics"
        LEARNING_PLATFORM = "learning_platform", "Learning Platform"

    class PaymentStatus(models.TextChoices):
        TRIAL = "trial", "Trial"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name="subscription",
    )
    plan = models.CharField(max_length=30, choices=Plan.choices, default=Plan.CORE)
    # Example: {"analytics": true, "risk_prediction": true, "learning_platform": false}
    enabled_modules = models.JSONField(default=dict, blank=True)
    payment_status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.TRIAL,
    )

    def __str__(self) -> str:
        return f"{self.organization} - {self.plan} ({self.payment_status})"
