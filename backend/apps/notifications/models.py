"""Communication, announcement, and learner notification models."""

from django.conf import settings
from django.db import models

from apps.common.models import OrganizationOwnedModel


class Announcement(OrganizationOwnedModel):
    """Org-, cohort-, or group-scoped announcement authored by a trainer or admin."""

    class Category(models.TextChoices):
        ANNOUNCEMENT = "announcement", "Announcement"
        SESSION_REMINDER = "session_reminder", "Session reminder"
        IMPORTANT_UPDATE = "important_update", "Important update"

    cohort = models.ForeignKey(
        "cohorts.Cohort",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="announcements",
    )
    group = models.ForeignKey(
        "cohorts.Group",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="announcements",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="authored_announcements",
    )
    title = models.CharField(max_length=255)
    body = models.TextField()
    category = models.CharField(
        max_length=25,
        choices=Category.choices,
        default=Category.ANNOUNCEMENT,
    )
    is_pinned = models.BooleanField(default=False)
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-is_pinned", "-published_at", "-id")
        indexes = [
            models.Index(
                fields=["organization", "cohort", "published_at"],
                name="idx_ann_org_cohort_pub",
            )
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.organization})"


class Notification(OrganizationOwnedModel):
    """Per-user inbox notification scoped to an organization."""

    class Type(models.TextChoices):
        ANNOUNCEMENT = "announcement", "Announcement"
        SESSION_REMINDER = "session_reminder", "Session reminder"
        RISK_ALERT = "risk_alert", "Risk alert"
        SYSTEM = "system", "System"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    announcement = models.ForeignKey(
        Announcement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    session = models.ForeignKey(
        "cohorts.Session",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    risk_snapshot = models.ForeignKey(
        "analytics.LearnerRiskSnapshot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    notification_type = models.CharField(
        max_length=25,
        choices=Type.choices,
        default=Type.ANNOUNCEMENT,
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("is_read", "-created_at", "-id")
        indexes = [
            models.Index(
                fields=["organization", "recipient", "is_read"],
                name="idx_notif_org_rec_read",
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("recipient", "risk_snapshot", "notification_type"),
                condition=models.Q(risk_snapshot__isnull=False),
                name="uniq_risk_notification_per_recipient",
            )
        ]

    def __str__(self) -> str:
        return f"{self.recipient} <- {self.title}"
