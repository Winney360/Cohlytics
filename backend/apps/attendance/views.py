from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Membership
from apps.attendance.models import Attendance, Milestone, MilestoneProgress
from apps.attendance.serializers import (
    AttendanceSerializer,
    BulkAttendanceSerializer,
    LearnerProgressSummarySerializer,
    MilestoneProgressSerializer,
    MilestoneSerializer,
    SelfCheckInSerializer,
    VerifyAttendanceSerializer,
)
from apps.attendance.services import compute_cohort_learner_progress
from apps.cohorts.models import Cohort
from apps.common.mixins import TenantModelViewSet
from apps.common.permissions import HasOrganizationMembership, IsOrgTrainerOrAdmin
from apps.common.tenancy import resolve_tenant_membership


@extend_schema(tags=["Attendance"])
class AttendanceViewSet(TenantModelViewSet):
    queryset = Attendance.objects.select_related(
        "session", "session__cohort", "learner", "verified_by"
    )
    serializer_class = AttendanceSerializer
    write_permission_class = IsOrgTrainerOrAdmin
    filterset_fields = ("session", "session__cohort", "learner", "status", "is_verified")
    search_fields = ("learner__email", "learner__username", "session__title")
    ordering_fields = ("session__session_date", "created_at", "status")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user)
        return qs

    def perform_create(self, serializer):
        kwargs = {"organization": self.get_organization()}
        if serializer.validated_data.get("is_verified"):
            kwargs["verified_by"] = self.request.user
            kwargs["verified_at"] = timezone.now()
        serializer.save(**kwargs)

    def perform_update(self, serializer):
        kwargs = {}
        was_verified = serializer.instance.is_verified
        will_verify = serializer.validated_data.get("is_verified", was_verified)
        if will_verify and not was_verified:
            kwargs["verified_by"] = self.request.user
            kwargs["verified_at"] = timezone.now()
        elif "is_verified" in serializer.validated_data and not will_verify:
            kwargs["verified_by"] = None
            kwargs["verified_at"] = None
        serializer.save(**kwargs)

    @extend_schema(
        request=BulkAttendanceSerializer,
        responses={200: AttendanceSerializer(many=True)},
    )
    @action(
        detail=False,
        methods=("post",),
        url_path="bulk-record",
        permission_classes=(IsOrgTrainerOrAdmin,),
    )
    def bulk_record(self, request):
        serializer = BulkAttendanceSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        records = serializer.save(verified_by=request.user)
        return Response(
            AttendanceSerializer(records, many=True).data, status=status.HTTP_200_OK
        )

    @extend_schema(
        request=SelfCheckInSerializer,
        responses={200: AttendanceSerializer},
    )
    @action(
        detail=False,
        methods=("post",),
        url_path="check-in",
        permission_classes=(HasOrganizationMembership,),
    )
    def check_in(self, request):
        serializer = SelfCheckInSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        attendance = serializer.save()
        return Response(AttendanceSerializer(attendance).data, status=status.HTTP_200_OK)

    @extend_schema(
        request=VerifyAttendanceSerializer,
        responses={200: AttendanceSerializer},
    )
    @action(
        detail=True,
        methods=("post",),
        url_path="verify",
        permission_classes=(IsOrgTrainerOrAdmin,),
    )
    def verify(self, request, pk=None):
        attendance = self.get_object()
        serializer = VerifyAttendanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        if "status" in data:
            attendance.status = data["status"]
        if "participation_score" in data:
            attendance.participation_score = data["participation_score"]
        if "notes" in data:
            attendance.notes = data["notes"]
        if "verification_details" in data:
            attendance.verification_details = data["verification_details"]

        attendance.is_verified = True
        attendance.verified_by = request.user
        attendance.verified_at = timezone.now()
        attendance.save()
        return Response(AttendanceSerializer(attendance).data, status=status.HTTP_200_OK)


@extend_schema(tags=["Milestones"])
class MilestoneViewSet(TenantModelViewSet):
    queryset = Milestone.objects.select_related("cohort")
    serializer_class = MilestoneSerializer
    write_permission_class = IsOrgTrainerOrAdmin
    filterset_fields = ("cohort",)
    search_fields = ("title", "description", "cohort__name")
    ordering_fields = ("order", "due_date", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(cohort__enrollments__learner=self.request.user).distinct()
        return qs


@extend_schema(tags=["Milestones"])
class MilestoneProgressViewSet(TenantModelViewSet):
    queryset = MilestoneProgress.objects.select_related("milestone", "milestone__cohort", "learner")
    serializer_class = MilestoneProgressSerializer
    write_permission_class = IsOrgTrainerOrAdmin
    filterset_fields = ("milestone", "milestone__cohort", "learner", "status")
    search_fields = ("learner__email", "milestone__title")
    ordering_fields = ("updated_at", "completed_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user)
        return qs

    def perform_create(self, serializer):
        kwargs = {"organization": self.get_organization()}
        if serializer.validated_data.get("status") == MilestoneProgress.Status.COMPLETED:
            kwargs["completed_at"] = timezone.now()
        serializer.save(**kwargs)

    def perform_update(self, serializer):
        kwargs = {}
        new_status = serializer.validated_data.get("status", serializer.instance.status)
        if new_status == MilestoneProgress.Status.COMPLETED:
            if serializer.instance.completed_at is None:
                kwargs["completed_at"] = timezone.now()
        elif "status" in serializer.validated_data:
            kwargs["completed_at"] = None
        serializer.save(**kwargs)


@extend_schema(
    tags=["Progress"],
    parameters=[
        OpenApiParameter(
            name="cohort",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            required=False,
            description="Filter progress summary to a specific cohort ID.",
        ),
        OpenApiParameter(
            name="learner",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            required=False,
            description="Filter progress summary to a specific learner ID (trainers/admins only).",
        ),
    ],
    responses={200: LearnerProgressSummarySerializer(many=True)},
)
class LearnerProgressView(APIView):
    """Aggregated attendance, participation, and milestone progress per learner/cohort."""

    permission_classes = (HasOrganizationMembership,)

    def get(self, request):
        membership = resolve_tenant_membership(request)
        org = membership.organization

        raw_cohort_id = request.query_params.get("cohort")
        cohort_id = None
        if raw_cohort_id:
            try:
                cohort_id = int(raw_cohort_id)
            except ValueError as exc:
                raise ValidationError({"cohort": "Invalid cohort ID."}) from exc
            if not Cohort.objects.filter(id=cohort_id, organization=org).exists():
                raise ValidationError({"cohort": "Cohort not found in the active organization."})

        if membership.role == Membership.Role.LEARNER:
            learner_id = request.user.id
        else:
            raw_learner_id = request.query_params.get("learner")
            learner_id = None
            if raw_learner_id:
                try:
                    learner_id = int(raw_learner_id)
                except ValueError as exc:
                    raise ValidationError({"learner": "Invalid learner ID."}) from exc

        summary = compute_cohort_learner_progress(
            organization=org,
            cohort_id=cohort_id,
            learner_id=learner_id,
        )
        return Response(
            LearnerProgressSummarySerializer(summary, many=True).data,
            status=status.HTTP_200_OK,
        )
