import pytest
from datetime import timedelta
from django.utils import timezone
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Membership, User
from apps.attendance.models import Attendance, Milestone, MilestoneProgress
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session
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
    headers = {"HTTP_AUTHORIZATION": f"Bearer {resp.json()['access']}"}
    if org_id is not None:
        headers["HTTP_X_ORGANIZATION_ID"] = str(org_id)
    client.credentials(**headers)
    return client


def test_self_checkin_and_trainer_verification_flow():
    admin = User.objects.create_user(
        email="admin@att.org", username="att_admin", password="StrongPassword123!"
    )
    trainer = User.objects.create_user(
        email="trainer@att.org", username="att_trainer", password="StrongPassword123!"
    )
    learner = User.objects.create_user(
        email="alana@att.org", username="att_alana", password="StrongPassword123!"
    )

    org, _ = create_organization_with_admin(name="Att Org", owner=admin)
    Membership.objects.create(user=trainer, organization=org, role=Membership.Role.TRAINER)
    Membership.objects.create(user=learner, organization=org, role=Membership.Role.LEARNER)

    program = Program.objects.create(organization=org, name="Python")
    cohort = Cohort.objects.create(
        organization=org, program=program, name="Cohort 1", status=Cohort.Status.ACTIVE
    )
    cohort.trainers.add(trainer)
    Enrollment.objects.create(organization=org, cohort=cohort, learner=learner)
    session = Session.objects.create(
        organization=org,
        cohort=cohort,
        trainer=trainer,
        title="Models & Migrations",
        session_date="2026-03-01",
        status=Session.Status.IN_PROGRESS,
        is_published=True,
        attendance_opens_at=timezone.now() - timedelta(minutes=5),
        attendance_closes_at=timezone.now() + timedelta(minutes=30),
        attendance_opened_at=timezone.now() - timedelta(minutes=1),
    )

    learner_client = _auth_client(learner, org.id)
    trainer_client = _auth_client(trainer, org.id)

    # Learner checks in
    checkin_resp = learner_client.post(
        reverse("attendance:attendance-check-in"),
        data={"session": session.id, "verification_details": {"device": "web"}},
        format="json",
    )
    assert checkin_resp.status_code == 200
    att_data = checkin_resp.json()
    assert att_data["status"] == Attendance.Status.PRESENT
    assert att_data["is_verified"] is False
    assert att_data["verification_details"]["method"] == "self_checkin"

    # Learner cannot verify their own attendance
    assert (
        learner_client.post(
            reverse("attendance:attendance-verify", kwargs={"pk": att_data["id"]}),
            data={"participation_score": 100},
            format="json",
        ).status_code
        == 403
    )

    # Trainer verifies attendance and scores participation
    verify_resp = trainer_client.post(
        reverse("attendance:attendance-verify", kwargs={"pk": att_data["id"]}),
        data={"status": Attendance.Status.LATE, "participation_score": 85},
        format="json",
    )
    assert verify_resp.status_code == 200
    verified = verify_resp.json()
    assert verified["is_verified"] is True
    assert verified["status"] == Attendance.Status.LATE
    assert verified["participation_score"] == 85
    assert verified["verified_by"] == trainer.id

    # Once verified, learner cannot overwrite via self check-in
    retry_checkin = learner_client.post(
        reverse("attendance:attendance-check-in"),
        data={"session": session.id},
        format="json",
    )
    assert retry_checkin.status_code == 400


def test_bulk_attendance_and_group_validation():
    admin = User.objects.create_user(
        email="admin@bulk.org", username="bulk_admin", password="StrongPassword123!"
    )
    learner_a = User.objects.create_user(
        email="la@bulk.org", username="bulk_la", password="StrongPassword123!"
    )
    learner_b = User.objects.create_user(
        email="lb@bulk.org", username="bulk_lb", password="StrongPassword123!"
    )

    org, _ = create_organization_with_admin(name="Bulk Org", owner=admin)
    Membership.objects.create(user=learner_a, organization=org, role=Membership.Role.LEARNER)
    Membership.objects.create(user=learner_b, organization=org, role=Membership.Role.LEARNER)

    program = Program.objects.create(organization=org, name="Data")
    cohort = Cohort.objects.create(organization=org, program=program, name="C1")
    trainer = User.objects.create_user(email="trainer@bulk.org", username="bulk_trainer", password="StrongPassword123!")
    Membership.objects.create(user=trainer, organization=org, role=Membership.Role.TRAINER)
    cohort.trainers.add(trainer)
    group_a = Group.objects.create(organization=org, cohort=cohort, name="Group A")
    group_b = Group.objects.create(organization=org, cohort=cohort, name="Group B")
    Enrollment.objects.create(organization=org, cohort=cohort, group=group_a, learner=learner_a)
    Enrollment.objects.create(organization=org, cohort=cohort, group=group_b, learner=learner_b)

    cohort_session = Session.objects.create(
        organization=org, cohort=cohort, title="All Hands", session_date="2026-03-02"
    )
    group_a_session = Session.objects.create(
        organization=org,
        cohort=cohort,
        group=group_a,
        title="Group A Lab",
        session_date="2026-03-03",
    )

    client = _auth_client(trainer, org.id)

    # Bulk mark cohort-wide session
    bulk_resp = client.post(
        reverse("attendance:attendance-bulk-record"),
        data={
            "session": cohort_session.id,
            "records": [
                {"learner": learner_a.id, "status": "present", "participation_score": 90},
                {"learner": learner_b.id, "status": "absent", "participation_score": 0},
            ],
        },
        format="json",
    )
    assert bulk_resp.status_code == 200
    assert len(bulk_resp.json()) == 2

    # Reject learner_b in group_a_session
    bad_group = client.post(
        reverse("attendance:attendance-bulk-record"),
        data={
            "session": group_a_session.id,
            "records": [{"learner": learner_b.id, "status": "present"}],
        },
        format="json",
    )
    assert bad_group.status_code == 400


def test_progress_aggregation_milestones_and_tenant_scoping():
    admin = User.objects.create_user(
        email="admin@prog.org", username="prog_admin", password="StrongPassword123!"
    )
    other_admin = User.objects.create_user(
        email="other@prog.org", username="prog_other", password="StrongPassword123!"
    )
    learner1 = User.objects.create_user(
        email="l1@prog.org", username="prog_l1", password="StrongPassword123!"
    )
    learner2 = User.objects.create_user(
        email="l2@prog.org", username="prog_l2", password="StrongPassword123!"
    )

    org, _ = create_organization_with_admin(name="Progress Org", owner=admin)
    other_org, _ = create_organization_with_admin(name="Other Org", owner=other_admin)
    Membership.objects.create(user=learner1, organization=org, role=Membership.Role.LEARNER)
    Membership.objects.create(user=learner2, organization=org, role=Membership.Role.LEARNER)

    program = Program.objects.create(organization=org, name="Web Dev")
    cohort = Cohort.objects.create(organization=org, program=program, name="Cohort 6")
    trainer = User.objects.create_user(email="trainer@prog.org", username="prog_trainer", password="StrongPassword123!")
    Membership.objects.create(user=trainer, organization=org, role=Membership.Role.TRAINER)
    cohort.trainers.add(trainer)
    other_prog = Program.objects.create(organization=other_org, name="Other Prog")
    other_cohort = Cohort.objects.create(organization=other_org, program=other_prog, name="Other C")

    Enrollment.objects.create(organization=org, cohort=cohort, learner=learner1)
    Enrollment.objects.create(organization=org, cohort=cohort, learner=learner2)

    s1 = Session.objects.create(
        organization=org, cohort=cohort, title="S1", session_date="2026-03-01", is_published=True
    )
    s2 = Session.objects.create(
        organization=org, cohort=cohort, title="S2", session_date="2026-03-02", is_published=True
    )
    # Cancelled session should NOT count toward sessions_total
    Session.objects.create(
        organization=org,
        cohort=cohort,
        title="Cancelled",
        session_date="2026-03-03",
        status=Session.Status.CANCELLED,
    )

    Attendance.objects.create(
        organization=org,
        session=s1,
        learner=learner1,
        status=Attendance.Status.PRESENT,
        participation_score=90,
        is_verified=True,
    )
    Attendance.objects.create(
        organization=org,
        session=s2,
        learner=learner1,
        status=Attendance.Status.LATE,
        participation_score=70,
        is_verified=True,
    )
    Attendance.objects.create(
        organization=org,
        session=s1,
        learner=learner2,
        status=Attendance.Status.ABSENT,
        participation_score=20,
        is_verified=True,
    )

    m1 = Milestone.objects.create(organization=org, cohort=cohort, title="HTML/CSS", weight=1)
    Milestone.objects.create(organization=org, cohort=cohort, title="React Project", weight=3)

    admin_client = _auth_client(admin, org.id)
    trainer_client = _auth_client(trainer, org.id)
    mp_resp = trainer_client.post(
        reverse("attendance:milestone-progress-list"),
        data={
            "milestone": m1.id,
            "learner": learner1.id,
            "status": MilestoneProgress.Status.COMPLETED,
            "score": 92,
        },
        format="json",
    )
    assert mp_resp.status_code == 201
    assert mp_resp.json()["completed_at"] is not None

    # Admin gets both learners' progress rows
    progress_resp = admin_client.get(
        reverse("attendance:learner-progress"), {"cohort": cohort.id}
    )
    assert progress_resp.status_code == 200
    rows = {r["learner_id"]: r for r in progress_resp.json()}
    assert set(rows.keys()) == {learner1.id, learner2.id}

    l1 = rows[learner1.id]
    assert l1["sessions_total"] == 2
    assert l1["sessions_attended"] == 2
    assert l1["sessions_late"] == 1
    assert l1["attendance_rate"] == 100.0
    assert l1["avg_participation"] == 80.0
    assert l1["participation_level"] == "High"
    assert l1["milestones_total"] == 2
    assert l1["milestones_completed"] == 1
    # Weighted milestone completion: 1 / (1 + 3) = 25.0%
    assert l1["milestone_completion_rate"] == 25.0
    # Overall progress weights attendance, milestones, and participation.
    assert l1["overall_progress"] == 71.5

    l2 = rows[learner2.id]
    assert l2["attendance_rate"] == 0.0
    assert l2["participation_level"] == "Low"
    assert l2["overall_progress"] == 0.0

    # Learner1 can only see their own progress (even if querying learner=learner2.id)
    l1_client = _auth_client(learner1, org.id)
    l1_prog = l1_client.get(
        reverse("attendance:learner-progress"),
        {"cohort": cohort.id, "learner": learner2.id},
    )
    assert l1_prog.status_code == 200
    assert [r["learner_id"] for r in l1_prog.json()] == [learner1.id]

    # Cross-tenant cohort filter is rejected
    assert (
        admin_client.get(
            reverse("attendance:learner-progress"), {"cohort": other_cohort.id}
        ).status_code
        == 400
    )
