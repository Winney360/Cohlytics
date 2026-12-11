"""
Attendance, participation, and learner progress models.

DB learning notes:
- Attendance links a Session and a Learner (User), scoped by `organization`.
  UniqueConstraint(session, learner) guarantees at most one attendance row per
  learner per session while preserving full session-by-session history.
- Milestone & MilestoneProgress track non-attendance learning milestones so
  progress reflects both participation and completion.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import OrganizationOwnedModel


class Attendance(OrganizationOwnedModel):
    """Session-level attendance, verification, and participation score for a learner."""

    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        LATE = "late", "Late"
        ABSENT = "absent", "Absent"
        EXCUSED = "excused", "Excused"

    session = models.ForeignKey(
        "cohorts.Session",
        on_delete=models.CASCADE,
        related_name="attendances",
    )
    learner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attendances",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PRESENT,
    )
    participation_score = models.PositiveSmallIntegerField(null=True, blank=True)
    is_verified = models.BooleanField(default=False)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_attendances",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    checked_in_at = models.DateTimeField(null=True, blank=True)
    verification_details = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ("-session__session_date", "learner_id")
        constraints = [
            models.UniqueConstraint(
                fields=["session", "learner"],
                name="uniq_attendance_session_learner",
            ),
            models.CheckConstraint(
                condition=Q(participation_score__isnull=True)
                | Q(participation_score__lte=100),
                name="chk_attendance_part_0_100",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "session", "status"],
                name="idx_attend_org_sess_stat",
            ),
            models.Index(
                fields=["organization", "learner", "status"],
                name="idx_attend_org_lrnr_stat",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.learner} @ {self.session} ({self.status})"


class Milestone(OrganizationOwnedModel):
    """A learning milestone defined for a Cohort."""

    cohort = models.ForeignKey(
        "cohorts.Cohort",
        on_delete=models.CASCADE,
        related_name="milestones",
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    weight = models.PositiveSmallIntegerField(default=1)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("order", "due_date", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["cohort", "title"],
                name="uniq_milestone_cohort_title",
            ),
            models.CheckConstraint(
                condition=Q(weight__gt=0),
                name="chk_milestone_weight_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.cohort.name}: {self.title}"


class MilestoneProgress(OrganizationOwnedModel):
    """Tracks an individual learner's completion of a Cohort Milestone."""

    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not started"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    milestone = models.ForeignKey(
        Milestone,
        on_delete=models.CASCADE,
        related_name="learner_progress",
    )
    learner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="milestone_progress",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NOT_STARTED,
    )
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ("milestone__order", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["milestone", "learner"],
                name="uniq_milestone_prog_learner",
            ),
            models.CheckConstraint(
                condition=Q(score__isnull=True) | Q(score__lte=100),
                name="chk_milestone_score_0_100",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "learner", "status"],
                name="idx_mprog_org_lrnr_stat",
            )
        ]

    def __str__(self) -> str:
        return f"{self.learner} - {self.milestone} ({self.status})"


class LearnerProgress(OrganizationOwnedModel):
    """Latest materialized progress summary for one learner in one cohort."""

    cohort = models.ForeignKey("cohorts.Cohort", on_delete=models.CASCADE, related_name="progress_records")
    learner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="progress_records")
    attendance_rate = models.FloatField(default=0)
    participation_score = models.FloatField(null=True, blank=True)
    sessions_attended = models.PositiveIntegerField(default=0)
    sessions_total = models.PositiveIntegerField(default=0)
    completion_rate = models.FloatField(default=0)
    overall_progress = models.FloatField(default=0)
    engagement_score = models.FloatField(default=0)
    calculated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("organization", "cohort", "learner"), name="uniq_progress_org_cohort_learner"),
            models.CheckConstraint(condition=Q(attendance_rate__gte=0) & Q(attendance_rate__lte=100), name="chk_progress_attendance_0_100"),
            models.CheckConstraint(condition=Q(completion_rate__gte=0) & Q(completion_rate__lte=100), name="chk_progress_completion_0_100"),
            models.CheckConstraint(condition=Q(overall_progress__gte=0) & Q(overall_progress__lte=100), name="chk_progress_overall_0_100"),
            models.CheckConstraint(condition=Q(engagement_score__gte=0) & Q(engagement_score__lte=100), name="chk_progress_engagement_0_100"),
        ]
        indexes = [models.Index(fields=("organization", "cohort", "engagement_score"), name="idx_progress_org_cohort_eng")]

    def __str__(self) -> str:
        return f"{self.learner} progress in {self.cohort}"
