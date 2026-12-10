from drf_spectacular.utils import extend_schema

from apps.accounts.models import Membership
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session
from apps.cohorts.serializers import (
    CohortSerializer,
    EnrollmentSerializer,
    GroupSerializer,
    ProgramSerializer,
    SessionSerializer,
)
from apps.common.mixins import TenantModelViewSet
from apps.common.permissions import IsOrgTrainerOrAdmin


@extend_schema(tags=["Programs"])
class ProgramViewSet(TenantModelViewSet):
    queryset = Program.objects.all()
    serializer_class = ProgramSerializer
    filterset_fields = ("is_active",)
    search_fields = ("name", "code", "description")
    ordering_fields = ("name", "created_at")


@extend_schema(tags=["Cohorts"])
class CohortViewSet(TenantModelViewSet):
    queryset = Cohort.objects.select_related("program").prefetch_related("trainers")
    serializer_class = CohortSerializer
    filterset_fields = ("program", "status")
    search_fields = ("name", "program__name")
    ordering_fields = ("start_date", "end_date", "name", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(enrollments__learner=self.request.user).distinct()
        return qs


@extend_schema(tags=["Groups"])
class GroupViewSet(TenantModelViewSet):
    queryset = Group.objects.select_related("cohort", "cohort__program")
    serializer_class = GroupSerializer
    filterset_fields = ("cohort",)
    search_fields = ("name", "cohort__name")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(cohort__enrollments__learner=self.request.user).distinct()
        return qs


@extend_schema(tags=["Enrollments"])
class EnrollmentViewSet(TenantModelViewSet):
    queryset = Enrollment.objects.select_related("cohort", "group", "learner")
    serializer_class = EnrollmentSerializer
    filterset_fields = ("cohort", "group", "status", "learner")
    search_fields = ("learner__email", "learner__username", "cohort__name")
    ordering_fields = ("enrolled_at", "status")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(learner=self.request.user)
        return qs


@extend_schema(tags=["Sessions"])
class SessionViewSet(TenantModelViewSet):
    queryset = Session.objects.select_related("cohort", "group", "trainer")
    serializer_class = SessionSerializer
    write_permission_class = IsOrgTrainerOrAdmin
    filterset_fields = ("cohort", "group", "trainer", "status", "session_date")
    search_fields = ("title", "description", "cohort__name")
    ordering_fields = ("session_date", "start_time", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        membership = self.get_membership()
        if membership.role == Membership.Role.LEARNER:
            return qs.filter(cohort__enrollments__learner=self.request.user).distinct()
        return qs

    def perform_create(self, serializer):
        kwargs = {"organization": self.get_organization()}
        if "trainer" not in serializer.validated_data:
            kwargs["trainer"] = self.request.user
        serializer.save(**kwargs)
