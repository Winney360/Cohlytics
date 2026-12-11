import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Membership, User
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session
from apps.notifications.models import Notification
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


def test_announcement_fanout_group_scoping_and_read_inbox():
    admin = User.objects.create_user(
        email="admin@notif.org", username="n_admin", password="StrongPassword123!"
    )
    trainer = User.objects.create_user(
        email="trainer@notif.org", username="n_trainer", password="StrongPassword123!"
    )
    learner_a = User.objects.create_user(
        email="la@notif.org", username="n_la", password="StrongPassword123!"
    )
    learner_b = User.objects.create_user(
        email="lb@notif.org", username="n_lb", password="StrongPassword123!"
    )

    org, _ = create_organization_with_admin(name="Notif Org", owner=admin)
    Membership.objects.create(user=trainer, organization=org, role=Membership.Role.TRAINER)
    Membership.objects.create(user=learner_a, organization=org, role=Membership.Role.LEARNER)
    Membership.objects.create(user=learner_b, organization=org, role=Membership.Role.LEARNER)

    program = Program.objects.create(organization=org, name="Web Dev")
    cohort = Cohort.objects.create(organization=org, program=program, name="Cohort 6")
    cohort.trainers.add(trainer)
    group_a = Group.objects.create(organization=org, cohort=cohort, name="Group A")
    group_b = Group.objects.create(organization=org, cohort=cohort, name="Group B")

    Enrollment.objects.create(organization=org, cohort=cohort, group=group_a, learner=learner_a)
    Enrollment.objects.create(organization=org, cohort=cohort, group=group_b, learner=learner_b)

    trainer_client = _auth_client(trainer, org.id)
    la_client = _auth_client(learner_a, org.id)
    lb_client = _auth_client(learner_b, org.id)

    # 1. Group A announcement only notifies learner_a
    ann_group_a = trainer_client.post(
        reverse("notifications:announcement-list"),
        data={
            "cohort": cohort.id,
            "group": group_a.id,
            "title": "Group A Standup",
            "body": "Join at 9am.",
        },
        format="json",
    )
    assert ann_group_a.status_code == 201

    assert la_client.get(reverse("notifications:announcement-list")).json()["count"] == 1
    assert lb_client.get(reverse("notifications:announcement-list")).json()["count"] == 0

    la_unread = la_client.get(reverse("notifications:notification-unread-count"))
    assert la_unread.status_code == 200
    assert la_unread.json()["unread_count"] == 1
    assert lb_client.get(reverse("notifications:notification-unread-count")).json()["unread_count"] == 0

    # 2. Org-wide announcement reaches active members (both learners + admin, excluding author)
    ann_org = _auth_client(admin, org.id).post(
        reverse("notifications:announcement-list"),
        data={"title": "Holiday Notice", "body": "Closed Friday.", "is_pinned": True},
        format="json",
    )
    assert ann_org.status_code == 201
    assert lb_client.get(reverse("notifications:notification-unread-count")).json()["unread_count"] == 1

    # Learner cannot create announcements
    assert (
        la_client.post(
            reverse("notifications:announcement-list"),
            data={"title": "Spam", "body": "Nope"},
            format="json",
        ).status_code
        == 403
    )

    # Learner A marks one notification read, then marks all read
    la_notifs = la_client.get(reverse("notifications:notification-list")).json()["results"]
    assert len(la_notifs) == 2

    # Learner B cannot mark Learner A's notification read (404)
    assert (
        lb_client.post(
            reverse("notifications:notification-mark-read", kwargs={"pk": la_notifs[0]["id"]})
        ).status_code
        == 404
    )

    mark_one = la_client.post(
        reverse("notifications:notification-mark-read", kwargs={"pk": la_notifs[0]["id"]})
    )
    assert mark_one.status_code == 200
    assert mark_one.json()["is_read"] is True
    assert la_client.get(reverse("notifications:notification-unread-count")).json()["unread_count"] == 1

    mark_all = la_client.post(reverse("notifications:notification-mark-all-read"))
    assert mark_all.status_code == 200
    assert mark_all.json()["marked_read"] == 1
    assert la_client.get(reverse("notifications:notification-unread-count")).json()["unread_count"] == 0


def test_session_reminders_and_cross_tenant_guards():
    admin_a = User.objects.create_user(
        email="a@rem.org", username="rem_a", password="StrongPassword123!"
    )
    admin_b = User.objects.create_user(
        email="b@rem.org", username="rem_b", password="StrongPassword123!"
    )
    learner_a = User.objects.create_user(
        email="la@rem.org", username="rem_la", password="StrongPassword123!"
    )

    org_a, _ = create_organization_with_admin(name="Org A", owner=admin_a)
    org_b, _ = create_organization_with_admin(name="Org B", owner=admin_b)
    Membership.objects.create(user=learner_a, organization=org_a, role=Membership.Role.LEARNER)

    prog_a = Program.objects.create(organization=org_a, name="Prog A")
    cohort_a = Cohort.objects.create(organization=org_a, program=prog_a, name="C1")
    trainer = User.objects.create_user(email="trainer@rem.org", username="rem_trainer", password="StrongPassword123!")
    Membership.objects.create(user=trainer, organization=org_a, role=Membership.Role.TRAINER)
    cohort_a.trainers.add(trainer)
    Enrollment.objects.create(organization=org_a, cohort=cohort_a, learner=learner_a)
    sess_a = Session.objects.create(
        organization=org_a,
        cohort=cohort_a,
        title="React Hooks",
        session_date="2026-04-01",
        trainer=trainer,
        is_published=True,
    )
    cancelled_a = Session.objects.create(
        organization=org_a,
        cohort=cohort_a,
        title="Cancelled",
        session_date="2026-04-02",
        status=Session.Status.CANCELLED,
    )

    prog_b = Program.objects.create(organization=org_b, name="Prog B")
    cohort_b = Cohort.objects.create(organization=org_b, program=prog_b, name="C2")
    sess_b = Session.objects.create(
        organization=org_b,
        cohort=cohort_b,
        title="Org B Session",
        session_date="2026-04-01",
    )

    client_a = _auth_client(trainer, org_a.id)
    rem = client_a.post(
        reverse("notifications:session-reminders"),
        data={"session": sess_a.id},
        format="json",
    )
    assert rem.status_code == 200
    assert rem.json() == {"session_id": sess_a.id, "notifications_sent": 1}
    assert Notification.objects.filter(
        organization=org_a,
        recipient=learner_a,
        notification_type=Notification.Type.SESSION_REMINDER,
    ).count() == 1

    # Cancelled or cross-tenant sessions are rejected
    assert (
        client_a.post(
            reverse("notifications:session-reminders"),
            data={"session": cancelled_a.id},
            format="json",
        ).status_code
        == 400
    )
    assert (
        client_a.post(
            reverse("notifications:session-reminders"),
            data={"session": sess_b.id},
            format="json",
        ).status_code
        == 400
    )
