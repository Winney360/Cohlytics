import re
from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Membership, User
from apps.cohorts.models import Cohort, Program
from apps.orgs.services import create_organization_with_admin

pytestmark = pytest.mark.django_db


@pytest.fixture
def api_client():
    return APIClient()


def _auth_client_for(user: User) -> APIClient:
    client = APIClient()
    resp = client.post(
        reverse("accounts:login"),
        data={"email": user.email, "password": "StrongPassword123!"},
        format="json",
    )
    assert resp.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.json()['access']}")
    return client


def test_multi_org_tenant_isolation_and_header_switching():
    alana = User.objects.create_user(
        email="alana@example.com",
        username="alana",
        password="StrongPassword123!",
    )
    other_owner = User.objects.create_user(
        email="owner@other.com",
        username="otherowner",
        password="StrongPassword123!",
    )

    org_a, _ = create_organization_with_admin(name="Org Alpha", owner=alana)
    org_b, _ = create_organization_with_admin(name="Org Beta", owner=other_owner)
    org_c, other_member = create_organization_with_admin(name="Org Gamma", owner=other_owner)

    # Alana is a learner in Org Beta, and has NO membership in Org Gamma.
    Membership.objects.create(
        user=alana,
        organization=org_b,
        role=Membership.Role.LEARNER,
        is_default=False,
    )

    client = _auth_client_for(alana)

    # List orgs only returns orgs where Alana holds an active membership.
    orgs_resp = client.get(reverse("orgs:organization-list-create"))
    assert orgs_resp.status_code == 200
    returned_ids = {o["id"] for o in orgs_resp.json()["results"]}
    assert returned_ids == {org_a.id, org_b.id}

    # Default context resolves to Org Alpha (where Alana is admin).
    current_a = client.get(reverse("orgs:organization-current"))
    assert current_a.status_code == 200
    assert current_a.json()["id"] == org_a.id

    # Switching via X-Organization-ID resolves Org Beta (where Alana is learner).
    current_b = client.get(
        reverse("orgs:organization-current"),
        HTTP_X_ORGANIZATION_ID=str(org_b.id),
    )
    assert current_b.status_code == 200
    assert current_b.json()["id"] == org_b.id

    # Learner cannot update Org Beta settings.
    forbidden_patch = client.patch(
        reverse("orgs:organization-current"),
        data={"name": "Hacked Beta"},
        format="json",
        HTTP_X_ORGANIZATION_ID=str(org_b.id),
    )
    assert forbidden_patch.status_code == 403

    # Learner cannot view Org Beta member roster.
    forbidden_members = client.get(
        reverse("orgs:organization-member-list"),
        HTTP_X_ORGANIZATION_ID=str(org_b.id),
    )
    assert forbidden_members.status_code == 403

    # Accessing Org Gamma via header is strictly forbidden.
    cross_tenant = client.get(
        reverse("orgs:organization-current"),
        HTTP_X_ORGANIZATION_ID=str(org_c.id),
    )
    assert cross_tenant.status_code == 403

    # Malformed X-Organization-ID returns 400.
    malformed = client.get(
        reverse("orgs:organization-current"),
        HTTP_X_ORGANIZATION_ID="not-an-int",
    )
    assert malformed.status_code == 400

    # Cross-tenant membership ID lookup returns 404 (not leaked across tenants).
    cross_member_detail = client.get(
        reverse("orgs:organization-member-detail", kwargs={"pk": other_member.id})
    )
    assert cross_member_detail.status_code == 404


def test_member_management_roles_and_last_admin_guard():
    admin_user = User.objects.create_user(
        email="admin@sic.org",
        username="sic_admin",
        password="StrongPassword123!",
    )
    _org, admin_membership = create_organization_with_admin(name="SIC Kenya", owner=admin_user)
    client = _auth_client_for(admin_user)

    program = Program.objects.create(organization=_org, name="Software Development")
    cohort = Cohort.objects.create(organization=_org, program=program, name="Cohort 1")
    with patch("apps.accounts.serializers.send_mail") as send_mail:
        invite = client.post(
            reverse("accounts:invitation-create"),
            data={"email": "trainer@sic.org", "first_name": "Sam", "cohort": cohort.id},
            format="json",
        )
        assert invite.status_code == 201
        token = re.search(r"token=([A-Za-z0-9_-]+)", send_mail.call_args.args[1]).group(1)
    accepted = APIClient().post(reverse("accounts:invitation-accept"), data={"token": token, "password": "StrongPassword123!"}, format="json")
    assert accepted.status_code == 200
    trainer_membership_id = Membership.objects.get(user__email="trainer@sic.org", organization=_org).id

    # Admin cannot demote themselves if they are the only active admin.
    demote_self = client.patch(
        reverse("orgs:organization-member-detail", kwargs={"pk": admin_membership.id}),
        data={"role": Membership.Role.TRAINER},
        format="json",
    )
    assert demote_self.status_code == 400

    # Trainers cannot view the organization-wide member directory or add members directly.
    trainer_user = User.objects.get(email="trainer@sic.org")
    trainer_client = _auth_client_for(trainer_user)
    assert trainer_client.get(reverse("orgs:organization-member-list")).status_code == 403
    assert trainer_client.post(reverse("orgs:organization-list-create"), data={"name": "Unauthorized workspace"}, format="json").status_code == 403
    assert (
        trainer_client.post(
            reverse("orgs:organization-member-list"),
            data={"email": "learner@sic.org", "role": Membership.Role.LEARNER},
            format="json",
        ).status_code
        == 405
    )

    # Admin can promote trainer to admin, then remove the original membership or switch default org.
    promote = client.patch(
        reverse("orgs:organization-member-detail", kwargs={"pk": trainer_membership_id}),
        data={"role": Membership.Role.ADMIN},
        format="json",
    )
    assert promote.status_code == 200
    assert promote.json()["role"] == Membership.Role.ADMIN


def test_switch_default_organization():
    user = User.objects.create_user(
        email="multi@example.com",
        username="multi",
        password="StrongPassword123!",
    )
    org1, _ = create_organization_with_admin(name="First Org", owner=user)
    org2, _ = create_organization_with_admin(name="Second Org", owner=user, make_default=False)

    client = _auth_client_for(user)
    me_before = client.get(reverse("accounts:me"))
    assert me_before.json()["active_organization"]["id"] == org1.id

    switch_resp = client.post(
        reverse("accounts:switch-organization"),
        data={"organization_id": org2.id},
        format="json",
    )
    assert switch_resp.status_code == 200
    assert switch_resp.json()["active_organization"]["id"] == org2.id
