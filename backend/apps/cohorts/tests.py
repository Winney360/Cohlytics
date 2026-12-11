import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Membership, User
from apps.cohorts.models import Cohort, Group, Program, Session
from apps.orgs.services import create_organization_with_admin

pytestmark = pytest.mark.django_db


def _auth_client(user: User, org_id: int | None = None) -> APIClient:
    client = APIClient()
    resp = client.post(
        reverse("accounts:login"),
        data={"email": user.email, "password": "StrongPassword123!"},
        format="json",
    )
    assert resp.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.json()['access']}")
    if org_id is not None:
        client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resp.json()['access']}",
            HTTP_X_ORGANIZATION_ID=str(org_id),
        )
    return client


def test_end_to_end_cohort_workflow_and_role_permissions():
    admin = User.objects.create_user(
        email="admin@emobilis.org", username="em_admin", password="StrongPassword123!"
    )
    trainer = User.objects.create_user(
        email="trainer@emobilis.org", username="em_trainer", password="StrongPassword123!"
    )
    enrolled_learner = User.objects.create_user(
        email="alana@emobilis.org", username="alana", password="StrongPassword123!"
    )
    other_learner = User.objects.create_user(
        email="bob@emobilis.org", username="bob", password="StrongPassword123!"
    )

    org, _ = create_organization_with_admin(name="eMobilis", owner=admin)
    Membership.objects.create(user=trainer, organization=org, role=Membership.Role.TRAINER)
    Membership.objects.create(
        user=enrolled_learner, organization=org, role=Membership.Role.LEARNER
    )
    Membership.objects.create(
        user=other_learner, organization=org, role=Membership.Role.LEARNER
    )

    admin_client = _auth_client(admin)
    trainer_client = _auth_client(trainer)
    alana_client = _auth_client(enrolled_learner)
    bob_client = _auth_client(other_learner)

    # 1. Admin creates Program and Cohort; the assigned trainer creates groups and enrolls learners.
    prog_resp = admin_client.post(
        reverse("cohorts:program-list"),
        data={"name": "Web Development", "code": "WEB-101"},
        format="json",
    )
    assert prog_resp.status_code == 201
    program_id = prog_resp.json()["id"]

    cohort_resp = admin_client.post(
        reverse("cohorts:cohort-list"),
        data={
            "program": program_id,
            "name": "Cohort 6",
            "status": Cohort.Status.ACTIVE,
            "start_date": "2026-01-10",
            "end_date": "2026-04-10",
            "trainers": [trainer.id],
        },
        format="json",
    )
    assert cohort_resp.status_code == 201
    cohort_id = cohort_resp.json()["id"]
    assert cohort_resp.json()["trainers"] == [trainer.id]

    assert admin_client.post(
        reverse("cohorts:group-list"),
        data={"cohort": cohort_id, "name": "Group A"},
        format="json",
    ).status_code == 403
    group_resp = trainer_client.post(
        reverse("cohorts:group-list"),
        data={"cohort": cohort_id, "name": "Group A"},
        format="json",
    )
    assert group_resp.status_code == 201
    group_id = group_resp.json()["id"]
    assert group_resp.json()["code"].startswith("GRP-")

    assert admin_client.post(
        reverse("cohorts:enrollment-list"),
        data={"cohort": cohort_id, "group": group_id, "learner": enrolled_learner.id},
        format="json",
    ).status_code == 403
    enroll_resp = trainer_client.post(
        reverse("cohorts:enrollment-list"),
        data={"cohort": cohort_id, "group": group_id, "learner": enrolled_learner.id},
        format="json",
    )
    assert enroll_resp.status_code == 201

    # 2. Trainer creates Session (defaults trainer to current user)
    session_resp = trainer_client.post(
        reverse("cohorts:session-list"),
        data={
            "cohort": cohort_id,
            "group": group_id,
            "title": "Django REST Intro",
            "session_date": "2026-01-12",
            "duration_minutes": 90,
        },
        format="json",
    )
    assert session_resp.status_code == 201
    assert session_resp.json()["trainer"] == trainer.id

    # Trainer cannot create a Program (Admin only).
    assert (
        trainer_client.post(
            reverse("cohorts:program-list"),
            data={"name": "Unauthorized Program"},
            format="json",
        ).status_code
        == 403
    )

    # 3. Enrolled learner can view their cohort, group, enrollment, and session, but cannot mutate.
    assert alana_client.get(reverse("cohorts:cohort-list")).json()["count"] == 1
    assert alana_client.get(reverse("cohorts:group-list")).json()["count"] == 1
    assert alana_client.get(reverse("cohorts:enrollment-list")).json()["count"] == 1
    # Draft sessions stay hidden from learners until the trainer publishes them.
    assert alana_client.get(reverse("cohorts:session-list")).json()["count"] == 0
    assert (
        alana_client.post(
            reverse("cohorts:session-list"),
            data={"cohort": cohort_id, "title": "Nope", "session_date": "2026-01-13"},
            format="json",
        ).status_code
        == 403
    )

    # 4. Unenrolled learner in the same org does not see cohorts/groups/enrollments/sessions.
    assert bob_client.get(reverse("cohorts:cohort-list")).json()["count"] == 0
    assert bob_client.get(reverse("cohorts:group-list")).json()["count"] == 0
    assert bob_client.get(reverse("cohorts:enrollment-list")).json()["count"] == 0
    assert bob_client.get(reverse("cohorts:session-list")).json()["count"] == 0


def test_multi_org_learner_enrollment_isolation():
    owner_a = User.objects.create_user(
        email="owner@emobilis.org", username="owner_a", password="StrongPassword123!"
    )
    owner_b = User.objects.create_user(
        email="owner@jkuat.ac.ke", username="owner_b", password="StrongPassword123!"
    )
    alana = User.objects.create_user(
        email="alana@student.org", username="alana_multi", password="StrongPassword123!"
    )

    org_a, _ = create_organization_with_admin(name="eMobilis", owner=owner_a)
    org_b, _ = create_organization_with_admin(name="JKUAT", owner=owner_b)

    Membership.objects.create(
        user=alana, organization=org_a, role=Membership.Role.LEARNER, is_default=True
    )
    Membership.objects.create(
        user=alana, organization=org_b, role=Membership.Role.LEARNER, is_default=False
    )

    prog_a = Program.objects.create(organization=org_a, name="Web Development")
    cohort_a = Cohort.objects.create(
        organization=org_a, program=prog_a, name="Cohort 6", status=Cohort.Status.ACTIVE
    )
    trainer_a = User.objects.create_user(email="trainer@emobilis.org", username="trainer_multi_a", password="StrongPassword123!")
    Membership.objects.create(user=trainer_a, organization=org_a, role=Membership.Role.TRAINER)
    cohort_a.trainers.add(trainer_a)
    trainer_client_a = _auth_client(trainer_a, org_a.id)
    assert (
        trainer_client_a.post(
            reverse("cohorts:enrollment-list"),
            data={"cohort": cohort_a.id, "learner": alana.id},
            format="json",
        ).status_code
        == 201
    )

    prog_b = Program.objects.create(organization=org_b, name="AI Fundamentals")
    cohort_b = Cohort.objects.create(
        organization=org_b, program=prog_b, name="AI Cohort 1", status=Cohort.Status.ACTIVE
    )
    trainer_b = User.objects.create_user(email="trainer@jkuat.ac.ke", username="trainer_multi_b", password="StrongPassword123!")
    Membership.objects.create(user=trainer_b, organization=org_b, role=Membership.Role.TRAINER)
    cohort_b.trainers.add(trainer_b)
    trainer_client_b = _auth_client(trainer_b, org_b.id)
    assert (
        trainer_client_b.post(
            reverse("cohorts:enrollment-list"),
            data={"cohort": cohort_b.id, "learner": alana.id},
            format="json",
        ).status_code
        == 201
    )

    # Alana sees only eMobilis enrollment/cohort under org_a, and only JKUAT under org_b.
    alana_a = _auth_client(alana, org_a.id)
    cohorts_a = alana_a.get(reverse("cohorts:cohort-list")).json()["results"]
    assert [c["id"] for c in cohorts_a] == [cohort_a.id]

    alana_b = _auth_client(alana, org_b.id)
    cohorts_b = alana_b.get(reverse("cohorts:cohort-list")).json()["results"]
    assert [c["id"] for c in cohorts_b] == [cohort_b.id]


def test_cross_tenant_reference_and_validation_guards():
    admin_a = User.objects.create_user(
        email="admin@orga.com", username="admin_a", password="StrongPassword123!"
    )
    admin_b = User.objects.create_user(
        email="admin@orgb.com", username="admin_b", password="StrongPassword123!"
    )
    learner_a = User.objects.create_user(
        email="learner@orga.com", username="learner_a", password="StrongPassword123!"
    )

    org_a, _ = create_organization_with_admin(name="Org A", owner=admin_a)
    org_b, _ = create_organization_with_admin(name="Org B", owner=admin_b)
    Membership.objects.create(user=learner_a, organization=org_a, role=Membership.Role.LEARNER)

    prog_a = Program.objects.create(organization=org_a, name="Program A")
    cohort_a1 = Cohort.objects.create(organization=org_a, program=prog_a, name="Cohort A1")
    cohort_a2 = Cohort.objects.create(organization=org_a, program=prog_a, name="Cohort A2")
    group_a2 = Group.objects.create(organization=org_a, cohort=cohort_a2, name="Group in A2")

    prog_b = Program.objects.create(organization=org_b, name="Program B")
    cohort_b = Cohort.objects.create(organization=org_b, program=prog_b, name="Cohort B")
    session_b = Session.objects.create(
        organization=org_b, cohort=cohort_b, title="Org B Session", session_date="2026-02-01"
    )

    client_a = _auth_client(admin_a, org_a.id)
    trainer_a = User.objects.create_user(email="trainer@orga.com", username="trainer_a", password="StrongPassword123!")
    Membership.objects.create(user=trainer_a, organization=org_a, role=Membership.Role.TRAINER)
    cohort_a1.trainers.add(trainer_a)
    trainer_client_a = _auth_client(trainer_a, org_a.id)

    # Cannot create Cohort in Org A referencing Org B's Program.
    assert (
        client_a.post(
            reverse("cohorts:cohort-list"),
            data={"program": prog_b.id, "name": "Cross Cohort"},
            format="json",
        ).status_code
        == 400
    )

    # Cannot assign Org B's admin as trainer on Org A's Cohort.
    assert (
        client_a.post(
            reverse("cohorts:cohort-list"),
            data={"program": prog_a.id, "name": "Bad Trainer Cohort", "trainers": [admin_b.id]},
            format="json",
        ).status_code
        == 400
    )

    # Cannot create Cohort with end_date < start_date.
    assert (
        client_a.post(
            reverse("cohorts:cohort-list"),
            data={
                "program": prog_a.id,
                "name": "Bad Dates",
                "start_date": "2026-05-10",
                "end_date": "2026-05-01",
            },
            format="json",
        ).status_code
        == 400
    )

    # Cannot enroll learner into Cohort A1 with a Group belonging to Cohort A2.
    assert (
        trainer_client_a.post(
            reverse("cohorts:enrollment-list"),
            data={"cohort": cohort_a1.id, "group": group_a2.id, "learner": learner_a.id},
            format="json",
        ).status_code
        == 400
    )

    # Cannot enroll an admin/trainer or an out-of-org user as a learner.
    assert (
        trainer_client_a.post(
            reverse("cohorts:enrollment-list"),
            data={"cohort": cohort_a1.id, "learner": admin_a.id},
            format="json",
        ).status_code
        == 400
    )
    assert (
        trainer_client_a.post(
            reverse("cohorts:enrollment-list"),
            data={"cohort": cohort_a1.id, "learner": admin_b.id},
            format="json",
        ).status_code
        == 400
    )

    # Only assigned trainers can create sessions; admins only manage structure.
    assert (
        client_a.post(
            reverse("cohorts:session-list"),
            data={
                "cohort": cohort_a1.id,
                "title": "Zero Duration",
                "session_date": "2026-02-01",
                "duration_minutes": 0,
            },
            format="json",
        ).status_code
        == 403
    )

    # Cross-tenant detail lookup returns 404.
    assert (
        client_a.get(
            reverse("cohorts:session-detail", kwargs={"pk": session_b.id})
        ).status_code
        == 404
    )
