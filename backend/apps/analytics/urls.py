from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.analytics.views import (
    CohortAnalyticsView,
    GroupAnalyticsView,
    CohortRiskEvaluateView,
    InterventionViewSet,
    CohortRiskPredictionView,
    OrganizationOverviewAnalyticsView,
    RiskSnapshotListViewSet,
)

app_name = "analytics"

router = DefaultRouter()
router.register("risk-snapshots", RiskSnapshotListViewSet, basename="risk-snapshot")
router.register("interventions", InterventionViewSet, basename="intervention")

urlpatterns = [
    path("overview/", OrganizationOverviewAnalyticsView.as_view(), name="overview"),
    path("cohorts/<int:cohort_id>/", CohortAnalyticsView.as_view(), name="cohort-detail"),
    path("groups/<int:group_id>/", GroupAnalyticsView.as_view(), name="group-detail"),
    path(
        "cohorts/<int:cohort_id>/risk/",
        CohortRiskPredictionView.as_view(),
        name="cohort-risk",
    ),
    path(
        "cohorts/<int:cohort_id>/evaluate-risk/",
        CohortRiskEvaluateView.as_view(),
        name="cohort-risk-evaluate",
    ),
    path("", include(router.urls)),
]
