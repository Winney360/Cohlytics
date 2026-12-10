from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analytics.models import LearnerRiskSnapshot
from apps.analytics.serializers import (
    CohortAnalyticsResponseSerializer,
    LearnerRiskPredictionSerializer,
    LearnerRiskSnapshotSerializer,
    OrganizationOverviewSerializer,
)
from apps.analytics.services import (
    compute_cohort_analytics,
    compute_organization_overview,
    evaluate_and_save_cohort_risk,
    predict_cohort_risk,
)
from apps.cohorts.models import Cohort
from apps.common.mixins import TenantScopedMixin
from apps.common.permissions import IsOrgTrainerOrAdmin
from apps.common.tenancy import resolve_tenant_membership


def _get_tenant_cohort_or_404(request, cohort_id: int) -> tuple[object, Cohort]:
    membership = resolve_tenant_membership(request)
    org = membership.organization
    cohort = get_object_or_404(
        Cohort.objects.select_related("program"),
        id=cohort_id,
        organization=org,
    )
    return org, cohort


@extend_schema(tags=["Analytics"], responses={200: OrganizationOverviewSerializer})
class OrganizationOverviewAnalyticsView(APIView):
    """Organization-wide cohort, attendance, and risk overview for trainers/admins."""

    permission_classes = (IsOrgTrainerOrAdmin,)
    serializer_class = OrganizationOverviewSerializer

    def get(self, request):
        org = resolve_tenant_membership(request).organization
        data = compute_organization_overview(organization=org)
        return Response(OrganizationOverviewSerializer(data).data, status=status.HTTP_200_OK)


@extend_schema(tags=["Analytics"], responses={200: CohortAnalyticsResponseSerializer})
class CohortAnalyticsView(APIView):
    """Detailed analytics dashboard for a single tenant-owned cohort."""

    permission_classes = (IsOrgTrainerOrAdmin,)
    serializer_class = CohortAnalyticsResponseSerializer

    def get(self, request, cohort_id: int):
        org, cohort = _get_tenant_cohort_or_404(request, cohort_id)
        data = compute_cohort_analytics(organization=org, cohort=cohort)
        return Response(
            CohortAnalyticsResponseSerializer(data).data, status=status.HTTP_200_OK
        )


@extend_schema(
    tags=["Analytics & AI Risk"],
    parameters=[
        OpenApiParameter(
            name="risk_level",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=False,
            enum=("HIGH", "MEDIUM", "LOW"),
            description="Filter predictions by risk level.",
        )
    ],
    responses={200: LearnerRiskPredictionSerializer(many=True)},
)
class CohortRiskPredictionView(APIView):
    """Compute live AI disengagement risk predictions for learners in a cohort."""

    permission_classes = (IsOrgTrainerOrAdmin,)
    serializer_class = LearnerRiskPredictionSerializer

    def get(self, request, cohort_id: int):
        org, cohort = _get_tenant_cohort_or_404(request, cohort_id)
        predictions = predict_cohort_risk(organization=org, cohort=cohort)
        risk_level = request.query_params.get("risk_level")
        if risk_level:
            predictions = [
                p for p in predictions if p["risk_level"] == risk_level.strip().upper()
            ]
        return Response(
            LearnerRiskPredictionSerializer(predictions, many=True).data,
            status=status.HTTP_200_OK,
        )


@extend_schema(
    tags=["Analytics & AI Risk"],
    request=None,
    responses={201: LearnerRiskSnapshotSerializer(many=True)},
)
class CohortRiskEvaluateView(APIView):
    """Run AI risk prediction for a cohort and persist LearnerRiskSnapshot rows."""

    permission_classes = (IsOrgTrainerOrAdmin,)
    serializer_class = LearnerRiskSnapshotSerializer

    def post(self, request, cohort_id: int):
        org, cohort = _get_tenant_cohort_or_404(request, cohort_id)
        snapshots = evaluate_and_save_cohort_risk(organization=org, cohort=cohort)
        return Response(
            LearnerRiskSnapshotSerializer(snapshots, many=True).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["Analytics & AI Risk"])
class RiskSnapshotListViewSet(
    TenantScopedMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Read-only tenant-scoped history of persisted learner risk evaluations."""

    queryset = LearnerRiskSnapshot.objects.select_related("cohort", "learner")
    serializer_class = LearnerRiskSnapshotSerializer
    permission_classes = (IsOrgTrainerOrAdmin,)
    filterset_fields = ("cohort", "learner", "risk_level")
    search_fields = ("learner__email", "cohort__name")
    ordering_fields = ("evaluated_at", "risk_score")
