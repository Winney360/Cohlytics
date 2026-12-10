from django.contrib import admin

from .models import Organization, Subscription


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "industry_type", "subscription_plan", "created_at")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("organization", "plan", "payment_status", "updated_at")
    list_filter = ("plan", "payment_status")
