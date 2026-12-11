import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Membership, User
from apps.attendance.models import Attendance, Milestone, MilestoneProgress
from apps.cohorts.models import Cohort, Enrollment, Program, Session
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


def test_cohort_analytics_overview_and_ai_risk_prediction():
    admin = User.objects.create_user(
        email="admin@analytics.org", username="an_admin", password="StrongPassword123!"
    )
    trainer = User.objects.create_user(
        email="trainer@analytics.org", username="an_trainer", password="StrongPassword123!"
    )
    engaged = User.objects.create_user(
        email="engaged@analytics.org", username="an_engaged", password="StrongPassword123!"
    )
    at_risk = User.objects.create_user(
        email="alana@analytics.org", username="an_alana", password="StrongPassword123!"
    )

    org, _ = create_organization_with_admin(name="Analytics Academy", owner=admin)
    org.subscription.enabled_modules.update(analytics=True, risk_prediction=True)
    org.subscription.save(update_fields=("enabled_modules", "updated_at"))
    Membership.objects.create(user=trainer, organization=org, role=Membership.Role.TRAINER)
    Membership.objects.create(user=engaged, organization=org, role=Membership.Role.LEARNER)
    Membership.objects.create(user=at_risk, organization=org, role=Membership.Role.LEARNER)

    program = Program.objects.create(organization=org, name="Data Science")
    cohort = Cohort.objects.create(
        organization=org, program=program, name="Cohort 1", status=Cohort.Status.ACTIVE
    )
    program.trainers.add(trainer)
    Enrollment.objects.create(organization=org, cohort=cohort, learner=engaged)
    Enrollment.objects.create(organization=org, cohort=cohort, learner=at_risk)

    m1 = Milestone.objects.create(organization=org, cohort=cohort, title="Python Basics", weight=1)
    MilestoneProgress.objects.create(
        organization=org,
        milestone=m1,
        learner=engaged,
        status=MilestoneProgress.Status.COMPLETED,
        score=95,
    )

    # 5 completed sessions: engaged attends all 5 with high participation;
    # at_risk attends first 2 then misses 3 consecutive sessions with low participation.
    dates = ["2026-02-01", "2026-02-03", "2026-02-05", "2026-02-07", "2026-02-09"]
    for idx, dt in enumerate(dates):
        sess = Session.objects.create(
            organization=org,
            cohort=cohort,
            trainer=trainer,
            title=f"Session {idx + 1}",
            session_date=dt,
            status=Session.Status.COMPLETED,
                is_published=True,
        )
        Attendance.objects.create(
            organization=org,
            session=sess,
            learner=engaged,
            status=Attendance.Status.PRESENT,
            participation_score=90,
            is_verified=True,
        )
        if idx < 2:
            Attendance.objects.create(
                organization=org,
                session=sess,
                learner=at_risk,
                status=Attendance.Status.PRESENT,
                participation_score=35,
                is_verified=True,
            )
        else:
            Attendance.objects.create(
                organization=org,
                session=sess,
                learner=at_risk,
                status=Attendance.Status.ABSENT,
                participation_score=10,
                is_verified=True,
            )

    trainer_client = _auth_client(trainer, org.id)

    # 1. Organization overview
    overview = trainer_client.get(reverse("analytics:overview"))
    assert overview.status_code == 200
    ov = overview.json()
    assert ov["total_programs"] == 1
    assert ov["total_cohorts"] == 1
    assert ov["active_cohorts"] == 1
    assert ov["total_enrollments"] == 2
    assert ov["high_risk_learners_count"] == 1

    # 2. Cohort analytics dashboard
    cohort_analytics = trainer_client.get(
        reverse("analytics:cohort-detail", kwargs={"cohort_id": cohort.id})
    )
    assert cohort_analytics.status_code == 200
    ca = cohort_analytics.json()
    assert ca["summary"]["learners_total"] == 2
    assert ca["summary"]["sessions_total"] == 5
    assert ca["summary"]["risk_summary"] == {"HIGH": 1, "MEDIUM": 0, "LOW": 1}
    assert len(ca["attendance_trend"]) == 5
    assert ca["attendance_trend"][0]["attendance_rate"] == 100.0
    assert ca["attendance_trend"][-1]["attendance_rate"] == 50.0
    assert len(ca["trainer_summary"]) == 1
    assert ca["trainer_summary"][0]["sessions_count"] == 5

    # 3. Live AI risk predictions
    risk_resp = trainer_client.get(
        reverse("analytics:cohort-risk", kwargs={"cohort_id": cohort.id})
    )
    assert risk_resp.status_code == 200
    preds = {p["learner_id"]: p for p in risk_resp.json()}
    assert preds[engaged.id]["risk_level"] == "LOW"
    assert preds[engaged.id]["risk_score"] < 35.0
    assert preds[at_risk.id]["risk_level"] == "HIGH"
    assert preds[at_risk.id]["risk_score"] >= 65.0
    joined_indicators = " ".join(preds[at_risk.id]["indicators"]).lower()
    assert "reduced" in joined_indicators
    assert "missed 3 consecutive sessions" in joined_indicators

    # 4. Persist risk snapshots and query snapshot history
    eval_resp = trainer_client.post(
        reverse("analytics:cohort-risk-evaluate", kwargs={"cohort_id": cohort.id})
    )
    assert eval_resp.status_code == 201
    assert len(eval_resp.json()) == 2

    snaps_high = trainer_client.get(
        reverse("analytics:risk-snapshot-list"), {"risk_level": "HIGH"}
    )
    assert snaps_high.status_code == 200
    assert snaps_high.json()["count"] == 1
    assert snaps_high.json()["results"][0]["learner"] == at_risk.id


def test_new_cohort_with_no_attendance_returns_low_risk_and_enforces_isolation():
    admin_a = User.objects.create_user(
        email="a@iso.org", username="iso_a", password="StrongPassword123!"
    )
    admin_b = User.objects.create_user(
        email="b@iso.org", username="iso_b", password="StrongPassword123!"
    )
    learner_a = User.objects.create_user(
        email="la@iso.org", username="iso_la", password="StrongPassword123!"
    )

    org_a, _ = create_organization_with_admin(name="Org A", owner=admin_a)
    org_a.subscription.enabled_modules.update(analytics=True, risk_prediction=True)
    org_a.subscription.save(update_fields=("enabled_modules", "updated_at"))
    org_b, _ = create_organization_with_admin(name="Org B", owner=admin_b)
    Membership.objects.create(user=learner_a, organization=org_a, role=Membership.Role.LEARNER)

    prog_a = Program.objects.create(organization=org_a, name="Prog A")
    cohort_a = Cohort.objects.create(organization=org_a, program=prog_a, name="Cohort A")
    Enrollment.objects.create(organization=org_a, cohort=cohort_a, learner=learner_a)

    prog_b = Program.objects.create(organization=org_b, name="Prog B")
    cohort_b = Cohort.objects.create(organization=org_b, program=prog_b, name="Cohort B")

    client_a = _auth_client(admin_a, org_a.id)
    learner_client = _auth_client(learner_a, org_a.id)

    # Zero recorded sessions -> LOW risk (not falsely flagged HIGH)
    risk_a = client_a.get(
        reverse("analytics:cohort-risk", kwargs={"cohort_id": cohort_a.id})
    )
    assert risk_a.status_code == 200
    assert risk_a.json()[0]["risk_level"] == "LOW"
    assert risk_a.json()[0]["risk_score"] == 0.0

    # Learners cannot access trainer/admin analytics endpoints
    assert learner_client.get(reverse("analytics:overview")).status_code == 403
    assert (
        learner_client.get(
            reverse("analytics:cohort-risk", kwargs={"cohort_id": cohort_a.id})
        ).status_code
        == 403
    )

    # Cross-tenant cohort lookup returns 404
    assert (
        client_a.get(
            reverse("analytics:cohort-detail", kwargs={"cohort_id": cohort_b.id})
        ).status_code
        == 404
    )
    assert (
        client_a.post(
            reverse("analytics:cohort-risk-evaluate", kwargs={"cohort_id": cohort_b.id})
        ).status_code
        == 404
    )
