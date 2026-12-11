"""
Core learning structure models: Program, Cohort, Group, Enrollment, and Session.

DB learning notes:
- Every model inherits OrganizationOwnedModel so every row carries an explicit
  `organization_id` foreign key for strict, indexed tenant isolation.
- Cross-table relationships (e.g. Cohort -> Program, Group -> Cohort) are
  constrained to the same organization at validation/serializer boundaries.
- Enrollment models the many-to-many link between learners (User) and cohorts,
  enabling a learner to be enrolled in multiple cohorts across organizations.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
import secrets

from apps.common.models import OrganizationOwnedModel


def generate_group_code():
    return f"GRP-{secrets.token_hex(6).upper()}"


class Program(OrganizationOwnedModel):
    """A structured learning program within an organization (e.g. Web Development)."""

    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    trainers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="assigned_programs",
    )

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="uniq_program_org_name",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "is_active"], name="idx_program_org_active"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.organization})"


class Cohort(OrganizationOwnedModel):
    """A specific intake/run of a Program (e.g. Web Development Cohort 6)."""

    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        ARCHIVED = "archived", "Archived"

    program = models.ForeignKey(
        Program,
        on_delete=models.CASCADE,
        related_name="cohorts",
    )
    name = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PLANNED,
    )
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    trainers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="assigned_cohorts",
    )

    class Meta:
        ordering = ("-start_date", "name")
        constraints = [
            models.UniqueConstraint(
                fields=["program", "name"],
                name="uniq_cohort_program_name",
            ),
            models.CheckConstraint(
                condition=Q(start_date__isnull=True)
                | Q(end_date__isnull=True)
                | Q(end_date__gte=models.F("start_date")),
                name="chk_cohort_end_after_start",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="idx_cohort_org_status"),
        ]

    def __str__(self) -> str:
        return f"{self.program.name} - {self.name}"


class Group(OrganizationOwnedModel):
    """A learner subdivision within a Cohort (e.g. Group A, Group B)."""

    cohort = models.ForeignKey(
        Cohort,
        on_delete=models.CASCADE,
        related_name="groups",
    )
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=16, unique=True, editable=False, default=generate_group_code)
    description = models.TextField(blank=True)
    trainers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="assigned_groups",
    )

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(
                fields=["cohort", "name"],
                name="uniq_group_cohort_name",
            )
        ]

    def __str__(self) -> str:
        return f"{self.cohort.name} / {self.name}"


class Enrollment(OrganizationOwnedModel):
    """Connects a learner (User) to a Cohort and optional Group."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        DROPPED = "dropped", "Dropped"
        DEFERRED = "deferred", "Deferred"

    cohort = models.ForeignKey(
        Cohort,
        on_delete=models.CASCADE,
        related_name="enrollments",
    )
    group = models.ForeignKey(
        Group,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enrollments",
    )
    learner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="enrollments",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-enrolled_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["cohort", "learner"],
                name="uniq_enrollment_cohort_learner",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "cohort", "status"],
                name="idx_enroll_org_cohort_stat",
            ),
            models.Index(
                fields=["learner", "status"],
                name="idx_enrollment_learner_status",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.learner} -> {self.cohort}"


class Session(OrganizationOwnedModel):
    """A scheduled learning session for a Cohort (and optional Group)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    cohort = models.ForeignKey(
        Cohort,
        on_delete=models.CASCADE,
        related_name="sessions",
    )
    group = models.ForeignKey(
        Group,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sessions",
    )
    target_groups = models.ManyToManyField(
        Group,
        blank=True,
        related_name="targeted_sessions",
    )
    trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="led_sessions",
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    session_date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(default=60)
    meeting_platform = models.CharField(max_length=40, blank=True)
    meeting_link = models.URLField(blank=True)
    attendance_opens_at = models.DateTimeField(null=True, blank=True)
    attendance_closes_at = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=False)
    attendance_opened_at = models.DateTimeField(null=True, blank=True)
    attendance_closed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SCHEDULED,
    )

    class Meta:
        ordering = ("-session_date", "-start_time", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(duration_minutes__gt=0),
                name="chk_session_duration_positive",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "cohort", "session_date"],
                name="idx_session_org_cohort_date",
            ),
            models.Index(
                fields=["trainer", "session_date"],
                name="idx_session_trainer_date",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.session_date})"
