from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.notifications.views import (
    AnnouncementViewSet,
    NotificationViewSet,
    SessionReminderView,
)

app_name = "notifications"

router = DefaultRouter()
router.register("announcements", AnnouncementViewSet, basename="announcement")
router.register("notifications", NotificationViewSet, basename="notification")

urlpatterns = [
    path("notifications/session-reminders/", SessionReminderView.as_view(), name="session-reminders"),
    path("", include(router.urls)),
]
