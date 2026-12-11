from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.accounts.views import OrganizationMemberViewSet
from apps.orgs.views import (
    CurrentOrganizationView,
    CurrentSubscriptionView,
    CompleteOrganizationOnboardingView,
    OrganizationListCreateView,
    PlanRecommendationView,
)

app_name = "orgs"

router = DefaultRouter()
router.register("members", OrganizationMemberViewSet, basename="organization-member")

urlpatterns = [
    path("recommend-plan/", PlanRecommendationView.as_view(), name="plan-recommendation"),
    path("onboarding/complete/", CompleteOrganizationOnboardingView.as_view(), name="onboarding-complete"),
    path("", OrganizationListCreateView.as_view(), name="organization-list-create"),
    path("current/", CurrentOrganizationView.as_view(), name="organization-current"),
    path("subscription/", CurrentSubscriptionView.as_view(), name="organization-subscription"),
    path("", include(router.urls)),
]
