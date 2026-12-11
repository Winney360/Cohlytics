from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import HasOrganizationMembership, IsOrgAdmin
from apps.common.tenancy import resolve_tenant_membership
from apps.orgs.models import Organization
from apps.orgs.models import Subscription
from apps.orgs.services import recommend_subscription_plan
from apps.orgs.serializers import (
    CurrentOrganizationUpdateSerializer,
    OrganizationSerializer,
    OrganizationOnboardingSerializer,
    SubscriptionSerializer,
)


class OrganizationListCreateView(generics.ListCreateAPIView):
    """
    GET: List organizations where the authenticated user holds an active membership.
    POST: Create a new organization and assign the creator as its Admin.
    """

    serializer_class = OrganizationSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Organization.objects.none()
        return (
            Organization.objects.select_related("subscription")
            .filter(memberships__user=self.request.user, memberships__is_active=True)
            .distinct()
        )

    def perform_create(self, serializer):
        memberships = self.request.user.memberships.filter(is_active=True)
        if memberships.exists() and not memberships.filter(role="admin").exists():
            raise PermissionDenied("Only organization admins can create another organization.")
        serializer.save()


@extend_schema(tags=["Organizations"])
class CurrentOrganizationView(generics.RetrieveUpdateAPIView):
    """Retrieve or update the active tenant organization (resolved via header or default)."""

    serializer_class = CurrentOrganizationUpdateSerializer

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsOrgAdmin()]
        return [HasOrganizationMembership()]

    def get_object(self):
        return resolve_tenant_membership(self.request).organization


class PlanRecommendationView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        usage_mode = request.data.get("usage_mode", Organization.UsageMode.HAS_LMS)
        if usage_mode not in Organization.UsageMode.values:
            return Response({"usage_mode": "Choose no_lms or has_lms."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            counts = {key: int(request.data.get(key, 0)) for key in (
                "estimated_learners", "estimated_trainers", "estimated_cohorts", "estimated_programs"
            )}
        except (TypeError, ValueError):
            return Response({"detail": "Organization estimates must be non-negative integers."}, status=status.HTTP_400_BAD_REQUEST)
        if any(value < 0 for value in counts.values()):
            return Response({"detail": "Organization estimates must be non-negative integers."}, status=status.HTTP_400_BAD_REQUEST)
        plan = recommend_subscription_plan(
            usage_mode=usage_mode,
            learners=counts["estimated_learners"],
            trainers=counts["estimated_trainers"],
            cohorts=counts["estimated_cohorts"],
            programs=counts["estimated_programs"],
        )
        price_ranges = {
            Organization.Plan.CORE: "KSh 5,000–10,000/month",
            Organization.Plan.ANALYTICS: "KSh 15,000–25,000/month",
            Organization.Plan.LEARNING_PLATFORM: "KSh 30,000–50,000/month",
        }
        return Response({"plan": plan, "estimated_price": price_ranges[plan]}, status=status.HTTP_200_OK)


class CompleteOrganizationOnboardingView(APIView):
    permission_classes = (IsOrgAdmin,)

    def post(self, request):
        organization = resolve_tenant_membership(request).organization
        serializer = OrganizationOnboardingSerializer(
            data=request.data, context={"organization": organization}
        )
        serializer.is_valid(raise_exception=True)
        organization = serializer.save()
        return Response({
            "onboarding_completed": organization.onboarding_completed,
            "subscription_plan": organization.subscription_plan,
        })


class CurrentSubscriptionView(APIView):
    permission_classes = (HasOrganizationMembership,)

    def get_object(self):
        organization = resolve_tenant_membership(self.request).organization
        return Subscription.objects.get(organization=organization)

    def get(self, request):
        return Response(SubscriptionSerializer(self.get_object()).data)
