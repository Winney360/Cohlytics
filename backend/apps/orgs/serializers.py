from rest_framework import serializers
from django.db import transaction

from apps.orgs.models import Organization, Subscription
from apps.orgs.services import create_organization_with_admin, recommend_subscription_plan


class SubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subscription
        fields = ("plan", "enabled_modules", "payment_status", "updated_at")
        read_only_fields = fields


class OrganizationSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(max_length=255, required=False, allow_blank=False)
    organization_type = serializers.CharField(source="industry_type", required=False, allow_blank=True)
    subscription = SubscriptionSerializer(read_only=True)

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "industry_type",
            "organization_type",
            "usage_mode",
            "estimated_learners",
            "estimated_trainers",
            "estimated_cohorts",
            "estimated_programs",
            "subscription_plan",
            "subscription",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "subscription_plan", "subscription", "created_at", "updated_at")

    def validate_slug(self, value: str) -> str:
        qs = Organization.objects.filter(slug=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("An organization with this slug already exists.")
        return value

    def create(self, validated_data: dict) -> Organization:
        request = self.context["request"]
        usage_mode = validated_data.get("usage_mode", Organization.UsageMode.HAS_LMS)
        estimates = {key: validated_data.pop(key, 0) for key in (
            "estimated_learners", "estimated_trainers", "estimated_cohorts", "estimated_programs"
        )}
        plan = recommend_subscription_plan(
            usage_mode=usage_mode,
            learners=estimates["estimated_learners"],
            trainers=estimates["estimated_trainers"],
            cohorts=estimates["estimated_cohorts"],
            programs=estimates["estimated_programs"],
        )
        org, _ = create_organization_with_admin(
            name=validated_data["name"],
            owner=request.user,
            industry_type=validated_data.get("industry_type", ""),
            usage_mode=usage_mode,
            plan=plan,
            **estimates,
            slug=validated_data.get("slug"),
            make_default=True,
        )
        return org


class CurrentOrganizationUpdateSerializer(serializers.ModelSerializer):
    organization_type = serializers.CharField(source="industry_type", required=False, allow_blank=True)
    subscription = SubscriptionSerializer(read_only=True)

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "industry_type",
            "organization_type",
            "usage_mode",
            "estimated_learners",
            "estimated_trainers",
            "estimated_cohorts",
            "estimated_programs",
            "subscription_plan",
            "subscription",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "subscription_plan", "subscription", "created_at", "updated_at")


class OrganizationOnboardingSerializer(serializers.Serializer):
    usage_mode = serializers.ChoiceField(choices=Organization.UsageMode.choices)
    organization_type = serializers.CharField(max_length=120, allow_blank=False)
    estimated_learners = serializers.IntegerField(min_value=0)
    estimated_trainers = serializers.IntegerField(min_value=0)
    estimated_programs = serializers.IntegerField(min_value=0)
    estimated_cohorts = serializers.IntegerField(min_value=0)
    selected_plan = serializers.ChoiceField(choices=Organization.Plan.choices)

    @transaction.atomic
    def save(self, **kwargs):
        organization = self.context["organization"]
        data = self.validated_data
        plan = data["selected_plan"]
        organization.usage_mode = data["usage_mode"]
        organization.industry_type = data["organization_type"]
        organization.estimated_learners = data["estimated_learners"]
        organization.estimated_trainers = data["estimated_trainers"]
        organization.estimated_programs = data["estimated_programs"]
        organization.estimated_cohorts = data["estimated_cohorts"]
        organization.subscription_plan = plan
        organization.onboarding_completed = True
        organization.save(update_fields=(
            "usage_mode", "industry_type", "estimated_learners", "estimated_trainers",
            "estimated_programs", "estimated_cohorts", "subscription_plan",
            "onboarding_completed", "updated_at",
        ))
        from apps.orgs.services import PLAN_DEFAULT_MODULES
        subscription = organization.subscription
        subscription.plan = plan
        subscription.enabled_modules = PLAN_DEFAULT_MODULES[plan]
        subscription.save(update_fields=("plan", "enabled_modules", "updated_at"))
        return organization
