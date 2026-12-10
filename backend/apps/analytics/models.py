"""
Analytics & AI Learner Risk Prediction models.

Stores point-in-time risk evaluations produced by the scikit-learn risk
prediction pipeline so trainers and admins can track early warnings and
intervention outcomes over time.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import OrganizationOwnedModel


class LearnerRiskSnapshot(OrganizationOwnedModel):
    """Persisted AI risk score and explainable indicators for a learner in a cohort."""

    class RiskLevel(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"

    cohort = models.ForeignKey(
        "cohorts.Cohort",
        on_delete=models.CASCADE,
        related_name="risk_snapshots",
    )
    learner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="risk_snapshots",
    )
    risk_score = models.FloatField()
    risk_level = models.CharField(max_length=10, choices=RiskLevel.choices)
    indicators = models.JSONField(default=list, blank=True)
    recommended_actions = models.JSONField(default=list, blank=True)
    features = models.JSONField(default=dict, blank=True)
    model_version = models.CharField(max_length=50, default="logreg-v1")
    evaluated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-evaluated_at", "-risk_score")
        constraints = [
            models.CheckConstraint(
                condition=Q(risk_score__gte=0.0) & Q(risk_score__lte=100.0),
                name="chk_risk_score_0_100",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "cohort", "risk_level"],
                name="idx_risk_org_cohort_lvl",
            ),
            models.Index(
                fields=["organization", "learner", "evaluated_at"],
                name="idx_risk_org_lrnr_eval",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.learner} @ {self.cohort} [{self.risk_level}: {self.risk_score:.1f}]"
