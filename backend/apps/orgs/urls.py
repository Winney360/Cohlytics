from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.accounts.views import OrganizationMemberViewSet
from apps.orgs.views import CurrentOrganizationView, OrganizationListCreateView

app_name = "orgs"

router = DefaultRouter()
router.register("members", OrganizationMemberViewSet, basename="organization-member")

urlpatterns = [
    path("", OrganizationListCreateView.as_view(), name="organization-list-create"),
    path("current/", CurrentOrganizationView.as_view(), name="organization-current"),
    path("", include(router.urls)),
]
