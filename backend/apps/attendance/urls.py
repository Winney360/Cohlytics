from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.attendance.views import (
    AttendanceViewSet,
    LearnerProgressView,
    MilestoneProgressViewSet,
    MilestoneViewSet,
)

app_name = "attendance"

router = DefaultRouter()
router.register("attendance", AttendanceViewSet, basename="attendance")
router.register("milestones", MilestoneViewSet, basename="milestone")
router.register("milestone-progress", MilestoneProgressViewSet, basename="milestone-progress")

urlpatterns = [
    path("", include(router.urls)),
    path("progress/", LearnerProgressView.as_view(), name="learner-progress"),
]
