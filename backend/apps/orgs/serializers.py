from rest_framework import serializers

from apps.orgs.models import Organization, Subscription
from apps.orgs.services import create_organization_with_admin


class SubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subscription
        fields = ("plan", "enabled_modules", "payment_status", "updated_at")
        read_only_fields = fields


class OrganizationSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(max_length=255, required=False, allow_blank=False)
    subscription = SubscriptionSerializer(read_only=True)

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "industry_type",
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
        org, _ = create_organization_with_admin(
            name=validated_data["name"],
            owner=request.user,
            industry_type=validated_data.get("industry_type", ""),
            slug=validated_data.get("slug"),
            make_default=True,
        )
        return org


class CurrentOrganizationUpdateSerializer(serializers.ModelSerializer):
    subscription = SubscriptionSerializer(read_only=True)

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "industry_type",
            "subscription_plan",
            "subscription",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "subscription_plan", "subscription", "created_at", "updated_at")
