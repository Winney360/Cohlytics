from django.shortcuts import get_object_or_404
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Membership
from apps.analytics.models import Intervention, LearnerRiskSnapshot
from apps.analytics.serializers import (
    CohortAnalyticsResponseSerializer,
    GroupAnalyticsResponseSerializer,
    LearnerRiskPredictionSerializer,
    LearnerRiskSnapshotSerializer,
    InterventionSerializer,
    OrganizationOverviewSerializer,
)
from apps.analytics.services import (
    compute_cohort_analytics,
    compute_group_analytics,
    compute_organization_overview,
    evaluate_and_save_cohort_risk,
    predict_cohort_risk,
)
from apps.cohorts.models import Cohort, Group
from apps.common.mixins import TenantScopedMixin
from apps.common.permissions import (
    HasAnalyticsModule,
    HasRiskPredictionModule,
    IsOrgTrainer,
    IsOrgTrainerOrAdmin,
)
from apps.common.assignments import assigned_full_cohort_ids, assigned_group_ids
from apps.common.tenancy import resolve_tenant_membership


def _get_tenant_cohort_or_404(request, cohort_id: int) -> tuple[object, Cohort]:
    membership = resolve_tenant_membership(request)
    org = membership.organization
    cohort = get_object_or_404(
        Cohort.objects.select_related("program"),
        id=cohort_id,
        organization=org,
    )
    if membership.role == Membership.Role.TRAINER and not Cohort.objects.filter(
        pk=cohort.pk, organization=org
    ).filter(
        Q(trainers=request.user) | Q(program__trainers=request.user)
    ).exists():
        from django.http import Http404
        raise Http404
    return org, cohort


@extend_schema(tags=["Analytics"], responses={200: OrganizationOverviewSerializer})
class OrganizationOverviewAnalyticsView(APIView):
    """Organization-wide cohort, attendance, and risk overview for trainers/admins."""

    permission_classes = (IsOrgTrainerOrAdmin,)
    serializer_class = OrganizationOverviewSerializer

    def get(self, request):
        membership = resolve_tenant_membership(request)
        org = membership.organization
        cohort_ids = list(assigned_full_cohort_ids(user=request.user, organization=org)) if membership.role == Membership.Role.TRAINER else None
        data = compute_organization_overview(
            organization=org,
            cohort_ids=cohort_ids,
            include_risk=org.subscription.enabled_modules.get("risk_prediction", False),
        )
        return Response(OrganizationOverviewSerializer(data).data, status=status.HTTP_200_OK)


@extend_schema(tags=["Analytics"], responses={200: CohortAnalyticsResponseSerializer})
class CohortAnalyticsView(APIView):
    """Detailed analytics dashboard for a single tenant-owned cohort."""

    permission_classes = (IsOrgTrainerOrAdmin, HasAnalyticsModule)
    serializer_class = CohortAnalyticsResponseSerializer

    def get(self, request, cohort_id: int):
        org, cohort = _get_tenant_cohort_or_404(request, cohort_id)
        data = compute_cohort_analytics(
            organization=org,
            cohort=cohort,
            include_risk=org.subscription.enabled_modules.get("risk_prediction", False),
        )
        return Response(
            CohortAnalyticsResponseSerializer(data).data, status=status.HTTP_200_OK
        )


@extend_schema(tags=["Analytics"], responses={200: GroupAnalyticsResponseSerializer})
class GroupAnalyticsView(APIView):
    """Performance and risk data scoped to one tenant group."""

    permission_classes = (IsOrgTrainerOrAdmin, HasAnalyticsModule)
    serializer_class = GroupAnalyticsResponseSerializer

    def get(self, request, group_id: int):
        membership = resolve_tenant_membership(request)
        group = get_object_or_404(Group.objects.select_related("cohort", "cohort__program"), pk=group_id, organization=membership.organization)
        if membership.role == Membership.Role.TRAINER and not (
            group.trainers.filter(pk=request.user.pk).exists()
            or group.cohort.trainers.filter(pk=request.user.pk).exists()
            or group.cohort.program.trainers.filter(pk=request.user.pk).exists()
        ):
            from django.http import Http404
            raise Http404
        data = compute_group_analytics(
            organization=membership.organization,
            group=group,
            include_risk=membership.organization.subscription.enabled_modules.get("risk_prediction", False),
        )
        return Response(GroupAnalyticsResponseSerializer(data).data, status=status.HTTP_200_OK)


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

    permission_classes = (IsOrgTrainerOrAdmin, HasRiskPredictionModule)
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

    permission_classes = (IsOrgTrainerOrAdmin, HasRiskPredictionModule)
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
    permission_classes = (IsOrgTrainerOrAdmin, HasRiskPredictionModule)
    filterset_fields = ("cohort", "learner", "risk_level")
    search_fields = ("learner__email", "cohort__name")
    ordering_fields = ("evaluated_at", "risk_score")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs.none()
        membership = resolve_tenant_membership(self.request)
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(cohort_id__in=assigned_full_cohort_ids(user=self.request.user, organization=membership.organization))
        return qs


@extend_schema(tags=["Interventions"])
class InterventionViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    queryset = Intervention.objects.select_related("cohort", "learner", "assigned_trainer", "risk_snapshot")
    serializer_class = InterventionSerializer
    http_method_names = ("get", "post", "patch", "head", "options")
    filterset_fields = ("cohort", "learner", "status", "assigned_trainer")
    ordering_fields = ("created_at", "updated_at", "status")

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsOrgTrainerOrAdmin(), HasRiskPredictionModule()]
        return [IsOrgTrainer(), HasRiskPredictionModule()]

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs.none()
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            full_cohorts = assigned_full_cohort_ids(user=self.request.user, organization=membership.organization)
            groups = assigned_group_ids(user=self.request.user, organization=membership.organization)
            return qs.filter(Q(cohort_id__in=full_cohorts) | Q(learner__enrollments__group_id__in=groups)).distinct()
        return qs

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.request and self.request.user.is_authenticated:
            context["organization"] = resolve_tenant_membership(self.request).organization
        return context

    def perform_create(self, serializer):
        serializer.save(
            organization=self.get_organization(),
            assigned_trainer=self.request.user,
            created_by=self.request.user,
        )

    def perform_update(self, serializer):
        new_status = serializer.validated_data.get("status", serializer.instance.status)
        updates = {}
        if new_status == Intervention.Status.CONTACTED and serializer.instance.contacted_at is None:
            updates["contacted_at"] = timezone.now()
        if new_status == Intervention.Status.RESOLVED and serializer.instance.resolved_at is None:
            updates["resolved_at"] = timezone.now()
        if new_status != Intervention.Status.RESOLVED and serializer.instance.status == Intervention.Status.RESOLVED:
            updates["resolved_at"] = None
        serializer.save(**updates)
