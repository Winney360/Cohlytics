import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Membership, User
from apps.orgs.models import Organization, Subscription
from apps.orgs.services import create_organization_with_admin

pytestmark = pytest.mark.django_db


@pytest.fixture
def api_client():
    return APIClient()


def test_health_check_and_openapi_schema(api_client):
    health = api_client.get(reverse("health-check"))
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "database": "ok"}

    schema = api_client.get(reverse("schema"))
    assert schema.status_code == 200


def test_register_with_organization_creates_user_org_subscription_and_admin_membership(api_client):
    response = api_client.post(
        reverse("accounts:register"),
        data={
            "email": "Ada@Example.com",
            "username": "ada",
            "password": "StrongPassword123!",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "organization_name": "eMobilis Academy",
            "industry_type": "Bootcamp",
        },
        format="json",
    )
    assert response.status_code == 201
    payload = response.json()
    assert "access" in payload and "refresh" in payload
    assert payload["user"]["email"] == "ada@example.com"
    assert len(payload["memberships"]) == 1
    assert payload["memberships"][0]["role"] == Membership.Role.ADMIN
    assert payload["memberships"][0]["is_default"] is True

    org = Organization.objects.get(name="eMobilis Academy")
    assert org.slug == "emobilis-academy"
    assert org.subscription.plan == Subscription.Plan.CORE
    assert org.subscription.payment_status == Subscription.PaymentStatus.TRIAL
    assert org.onboarding_completed is False


def test_registration_fields_are_separate_from_organization_onboarding(api_client):
    response = api_client.post(
        reverse("accounts:register"),
        data={
            "email": "onboard@example.com",
            "password": "StrongPassword123!",
            "first_name": "Amina",
            "last_name": "Otieno",
            "organization_name": "Amina Academy",
        },
        format="json",
    )
    assert response.status_code == 201
    org = Organization.objects.get(name="Amina Academy")
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
    completed = api_client.post(
        reverse("orgs:onboarding-complete"),
        data={
            "usage_mode": Organization.UsageMode.HAS_LMS,
            "organization_type": "bootcamp",
            "estimated_learners": 300,
            "estimated_trainers": 10,
            "estimated_programs": 3,
            "estimated_cohorts": 5,
            "selected_plan": Organization.Plan.ANALYTICS,
        },
        format="json",
    )
    assert completed.status_code == 200
    org.refresh_from_db()
    assert org.onboarding_completed is True
    assert org.usage_mode == Organization.UsageMode.HAS_LMS
    assert org.estimated_learners == 300
    assert org.subscription.plan == Subscription.Plan.ANALYTICS
    assert org.subscription.enabled_modules["risk_prediction"] is True


def test_login_refresh_logout_and_me(api_client):
    user = User.objects.create_user(
        email="trainer@example.com",
        username="trainer1",
        password="StrongPassword123!",
    )
    org, _ = create_organization_with_admin(name="JKUAT Hub", owner=user)

    login_resp = api_client.post(
        reverse("accounts:login"),
        data={"email": "trainer@example.com", "password": "StrongPassword123!"},
        format="json",
    )
    assert login_resp.status_code == 200
    tokens = login_resp.json()
    assert tokens["user"]["email"] == "trainer@example.com"
    assert tokens["memberships"][0]["organization_id"] == org.id

    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    me_resp = api_client.get(reverse("accounts:me"))
    assert me_resp.status_code == 200
    assert me_resp.json()["active_organization"]["id"] == org.id

    patch_me = api_client.patch(
        reverse("accounts:me"),
        data={"first_name": "Grace"},
        format="json",
    )
    assert patch_me.status_code == 200
    assert patch_me.json()["user"]["first_name"] == "Grace"

    refresh_resp = api_client.post(
        reverse("accounts:refresh"),
        data={"refresh": tokens["refresh"]},
        format="json",
    )
    assert refresh_resp.status_code == 200
    rotated_refresh = refresh_resp.json()["refresh"]

    logout_resp = api_client.post(
        reverse("accounts:logout"),
        data={"refresh": rotated_refresh},
        format="json",
    )
    assert logout_resp.status_code == 200

    reused_refresh = api_client.post(
        reverse("accounts:refresh"),
        data={"refresh": rotated_refresh},
        format="json",
    )
    assert reused_refresh.status_code == 401
