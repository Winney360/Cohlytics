from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.cohorts.views import (
    CohortViewSet,
    EnrollmentViewSet,
    GroupViewSet,
    ProgramViewSet,
    SessionViewSet,
)

app_name = "cohorts"

router = DefaultRouter()
router.register("programs", ProgramViewSet, basename="program")
router.register("cohorts", CohortViewSet, basename="cohort")
router.register("groups", GroupViewSet, basename="group")
router.register("enrollments", EnrollmentViewSet, basename="enrollment")
router.register("sessions", SessionViewSet, basename="session")

urlpatterns = [
    path("", include(router.urls)),
]
