from django.contrib import admin

from apps.analytics.models import LearnerRiskSnapshot


@admin.register(LearnerRiskSnapshot)
class LearnerRiskSnapshotAdmin(admin.ModelAdmin):
    list_display = (
        "learner",
        "cohort",
        "risk_level",
        "risk_score",
        "model_version",
        "evaluated_at",
        "organization",
    )
    list_filter = ("organization", "risk_level", "cohort")
    search_fields = ("learner__email", "cohort__name")
