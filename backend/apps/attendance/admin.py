from django.contrib import admin

from apps.attendance.models import Attendance, Milestone, MilestoneProgress


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = (
        "learner",
        "session",
        "status",
        "participation_score",
        "is_verified",
        "organization",
    )
    list_filter = ("organization", "status", "is_verified")
    search_fields = ("learner__email", "session__title")


@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin):
    list_display = ("title", "cohort", "due_date", "weight", "order", "organization")
    list_filter = ("organization", "cohort")
    search_fields = ("title", "cohort__name")


@admin.register(MilestoneProgress)
class MilestoneProgressAdmin(admin.ModelAdmin):
    list_display = ("learner", "milestone", "status", "score", "completed_at", "organization")
    list_filter = ("organization", "status")
    search_fields = ("learner__email", "milestone__title")
