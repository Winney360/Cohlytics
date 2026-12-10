from django.contrib import admin

from apps.notifications.models import Announcement, Notification


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "cohort", "group", "author", "is_pinned", "organization")
    list_filter = ("organization", "category", "is_pinned")
    search_fields = ("title", "body", "author__email")


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("title", "recipient", "notification_type", "is_read", "organization", "created_at")
    list_filter = ("organization", "notification_type", "is_read")
    search_fields = ("title", "recipient__email")
