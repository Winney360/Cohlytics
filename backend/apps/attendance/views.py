from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import viewsets

from apps.accounts.models import Membership
from apps.attendance.models import Attendance, LearnerProgress, Milestone, MilestoneProgress
from apps.attendance.serializers import (
    AttendanceSerializer,
    BulkAttendanceSerializer,
    LearnerProgressSummarySerializer,
    LearnerProgressRecordSerializer,
    MilestoneProgressSerializer,
    MilestoneSerializer,
    SelfCheckInSerializer,
    VerifyAttendanceSerializer,
)
from apps.attendance.services import compute_cohort_learner_progress, refresh_cohort_progress
from apps.cohorts.models import Cohort
from apps.common.mixins import TenantModelViewSet, TenantScopedMixin
from apps.common.permissions import HasOrganizationMembership, IsOrgLearner, IsOrgTrainer
from apps.common.tenancy import resolve_tenant_membership
from apps.common.assignments import assigned_full_cohort_ids, learner_session_filter, trainer_session_filter


@extend_schema(tags=["Attendance"])
class AttendanceViewSet(TenantModelViewSet):
    queryset = Attendance.objects.select_related(
        "session", "session__cohort", "learner", "verified_by"
    )
    serializer_class = AttendanceSerializer
    write_permission_class = IsOrgTrainer
    filterset_fields = ("session", "session__cohort", "learner", "status", "is_verified")
    search_fields = ("learner__email", "learner__username", "session__title")
    ordering_fields = ("session__session_date", "created_at", "status")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user).filter(learner_session_filter(user=self.request.user)).distinct()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(trainer_session_filter(user=self.request.user, organization=membership.organization)).distinct()
        return qs

    def perform_create(self, serializer):
        kwargs = {"organization": self.get_organization()}
        if serializer.validated_data.get("is_verified"):
            kwargs["verified_by"] = self.request.user
            kwargs["verified_at"] = timezone.now()
        attendance = serializer.save(**kwargs)
        refresh_cohort_progress(organization=attendance.organization, cohort_id=attendance.session.cohort_id, learner_ids={attendance.learner_id})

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
        attendance = serializer.save(**kwargs)
        refresh_cohort_progress(organization=attendance.organization, cohort_id=attendance.session.cohort_id, learner_ids={attendance.learner_id})

    def perform_destroy(self, instance):
        organization, cohort_id, learner_id = instance.organization, instance.session.cohort_id, instance.learner_id
        instance.delete()
        refresh_cohort_progress(organization=organization, cohort_id=cohort_id, learner_ids={learner_id})

    @extend_schema(
        request=BulkAttendanceSerializer,
        responses={200: AttendanceSerializer(many=True)},
    )
    @action(
        detail=False,
        methods=("post",),
        url_path="bulk-record",
        permission_classes=(IsOrgTrainer,),
    )
    def bulk_record(self, request):
        serializer = BulkAttendanceSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        records = serializer.save(verified_by=request.user)
        session = serializer.validated_data["session"]
        refresh_cohort_progress(organization=session.organization, cohort_id=session.cohort_id, learner_ids={record.learner_id for record in records})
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
        permission_classes=(IsOrgLearner,),
    )
    def check_in(self, request):
        serializer = SelfCheckInSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        attendance = serializer.save()
        refresh_cohort_progress(organization=attendance.organization, cohort_id=attendance.session.cohort_id, learner_ids={attendance.learner_id})
        return Response(AttendanceSerializer(attendance).data, status=status.HTTP_200_OK)

    @extend_schema(
        request=VerifyAttendanceSerializer,
        responses={200: AttendanceSerializer},
    )
    @action(
        detail=True,
        methods=("post",),
        url_path="verify",
        permission_classes=(IsOrgTrainer,),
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
        refresh_cohort_progress(organization=attendance.organization, cohort_id=attendance.session.cohort_id, learner_ids={attendance.learner_id})
        return Response(AttendanceSerializer(attendance).data, status=status.HTTP_200_OK)


@extend_schema(tags=["Milestones"])
class MilestoneViewSet(TenantModelViewSet):
    queryset = Milestone.objects.select_related("cohort")
    serializer_class = MilestoneSerializer
    write_permission_class = IsOrgTrainer
    filterset_fields = ("cohort",)
    search_fields = ("title", "description", "cohort__name")
    ordering_fields = ("order", "due_date", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(cohort_id__in=assigned_full_cohort_ids(user=self.request.user, organization=membership.organization))
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(cohort__enrollments__learner=self.request.user).distinct()
        return qs


@extend_schema(tags=["Milestones"])
class MilestoneProgressViewSet(TenantModelViewSet):
    queryset = MilestoneProgress.objects.select_related("milestone", "milestone__cohort", "learner")
    serializer_class = MilestoneProgressSerializer
    write_permission_class = IsOrgTrainer
    filterset_fields = ("milestone", "milestone__cohort", "learner", "status")
    search_fields = ("learner__email", "milestone__title")
    ordering_fields = ("updated_at", "completed_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(milestone__cohort_id__in=assigned_full_cohort_ids(user=self.request.user, organization=membership.organization))
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user)
        return qs

    def perform_create(self, serializer):
        kwargs = {"organization": self.get_organization()}
        if serializer.validated_data.get("status") == MilestoneProgress.Status.COMPLETED:
            kwargs["completed_at"] = timezone.now()
        progress = serializer.save(**kwargs)
        refresh_cohort_progress(organization=progress.organization, cohort_id=progress.milestone.cohort_id, learner_ids={progress.learner_id})

    def perform_update(self, serializer):
        kwargs = {}
        new_status = serializer.validated_data.get("status", serializer.instance.status)
        if new_status == MilestoneProgress.Status.COMPLETED:
            if serializer.instance.completed_at is None:
                kwargs["completed_at"] = timezone.now()
        elif "status" in serializer.validated_data:
            kwargs["completed_at"] = None
        progress = serializer.save(**kwargs)
        refresh_cohort_progress(organization=progress.organization, cohort_id=progress.milestone.cohort_id, learner_ids={progress.learner_id})

    def perform_destroy(self, instance):
        organization, cohort_id, learner_id = instance.organization, instance.milestone.cohort_id, instance.learner_id
        instance.delete()
        refresh_cohort_progress(organization=organization, cohort_id=cohort_id, learner_ids={learner_id})


class LearnerProgressRecordViewSet(TenantScopedMixin, viewsets.ReadOnlyModelViewSet):
    queryset = LearnerProgress.objects.select_related("cohort", "learner")
    serializer_class = LearnerProgressRecordSerializer
    permission_classes = (HasOrganizationMembership,)
    filterset_fields = ("cohort", "learner")
    ordering_fields = ("calculated_at", "engagement_score", "attendance_rate")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user)
        if membership.role == Membership.Role.TRAINER:
            return qs.filter(cohort_id__in=assigned_full_cohort_ids(user=self.request.user, organization=membership.organization))
        return qs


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

        if membership.role == Membership.Role.TRAINER:
            allowed_cohort_ids = list(assigned_full_cohort_ids(user=request.user, organization=org))
            if cohort_id is not None and cohort_id not in allowed_cohort_ids:
                raise ValidationError({"cohort": "You are not assigned to this cohort."})
            summary = []
            for assigned_id in ([cohort_id] if cohort_id is not None else allowed_cohort_ids):
                summary.extend(compute_cohort_learner_progress(organization=org, cohort_id=assigned_id, learner_id=learner_id))
        else:
            summary = compute_cohort_learner_progress(organization=org, cohort_id=cohort_id, learner_id=learner_id)
        return Response(
            LearnerProgressSummarySerializer(summary, many=True).data,
            status=status.HTTP_200_OK,
        )
