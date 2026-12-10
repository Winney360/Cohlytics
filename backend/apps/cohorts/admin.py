from django.contrib import admin

from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session


@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "organization", "is_active", "created_at")
    list_filter = ("organization", "is_active")
    search_fields = ("name", "code")


@admin.register(Cohort)
class CohortAdmin(admin.ModelAdmin):
    list_display = ("name", "program", "organization", "status", "start_date", "end_date")
    list_filter = ("organization", "status", "program")
    search_fields = ("name", "program__name")


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("name", "cohort", "organization", "created_at")
    list_filter = ("organization", "cohort")
    search_fields = ("name", "cohort__name")


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("learner", "cohort", "group", "organization", "status", "enrolled_at")
    list_filter = ("organization", "status", "cohort")
    search_fields = ("learner__email", "learner__username", "cohort__name")


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("title", "cohort", "trainer", "session_date", "duration_minutes", "status")
    list_filter = ("organization", "status", "cohort")
    search_fields = ("title", "cohort__name", "trainer__email")
