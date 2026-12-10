"""Idempotent management command to seed realistic demo data for Cohlytics."""

from datetime import date, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Membership, User
from apps.analytics.services import evaluate_and_save_cohort_risk
from apps.attendance.models import Attendance, Milestone, MilestoneProgress
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session
from apps.notifications.models import Announcement
from apps.notifications.services import dispatch_announcement_notifications
from apps.orgs.models import Organization, Subscription
from apps.orgs.services import PLAN_DEFAULT_MODULES


def _get_or_create_user(
    *, email: str, username: str, first_name: str, last_name: str, password: str
) -> User:
    user = User.objects.filter(email=email).first()
    if user is None:
        user = User.objects.create_user(
            email=email,
            username=username,
            first_name=first_name,
            last_name=last_name,
            password=password,
        )
    return user


def _get_or_create_org(*, name: str, slug: str, industry_type: str, plan: str) -> Organization:
    org, _ = Organization.objects.get_or_create(
        slug=slug,
        defaults={
            "name": name,
            "industry_type": industry_type,
            "subscription_plan": plan,
        },
    )
    Subscription.objects.get_or_create(
        organization=org,
        defaults={
            "plan": plan,
            "enabled_modules": PLAN_DEFAULT_MODULES[plan],
            "payment_status": Subscription.PaymentStatus.ACTIVE,
        },
    )
    return org


class Command(BaseCommand):
    help = "Seed idempotent demo organizations, users, cohorts, attendance, risk snapshots, and notifications."

    @transaction.atomic
    def handle(self, *args, **options):
        demo_password = "CohlyticsDemo123!"

        emobilis = _get_or_create_org(
            name="eMobilis Academy",
            slug="emobilis-academy",
            industry_type="Tech Bootcamp",
            plan=Organization.Plan.ANALYTICS,
        )
        jkuat = _get_or_create_org(
            name="JKUAT AI Hub",
            slug="jkuat-ai-hub",
            industry_type="University",
            plan=Organization.Plan.CORE,
        )

        admin_em = _get_or_create_user(
            email="admin@emobilis.org",
            username="emobilis_admin",
            first_name="Winnie",
            last_name="Nkatha",
            password=demo_password,
        )
        trainer_em = _get_or_create_user(
            email="trainer@emobilis.org",
            username="emobilis_trainer",
            first_name="Samuel",
            last_name="Kamau",
            password=demo_password,
        )
        admin_jk = _get_or_create_user(
            email="admin@jkuat.ac.ke",
            username="jkuat_admin",
            first_name="Grace",
            last_name="Wanjiku",
            password=demo_password,
        )
        alana = _get_or_create_user(
            email="alana@student.org",
            username="alana",
            first_name="Alana",
            last_name="Mwangi",
            password=demo_password,
        )
        brian = _get_or_create_user(
            email="brian@student.org",
            username="brian",
            first_name="Brian",
            last_name="Otieno",
            password=demo_password,
        )
        claire = _get_or_create_user(
            email="claire@student.org",
            username="claire",
            first_name="Claire",
            last_name="Mutua",
            password=demo_password,
        )
        david = _get_or_create_user(
            email="david@student.org",
            username="david",
            first_name="David",
            last_name="Kibet",
            password=demo_password,
        )

        # Memberships
        Membership.objects.get_or_create(
            user=admin_em,
            organization=emobilis,
            defaults={"role": Membership.Role.ADMIN, "is_default": True},
        )
        Membership.objects.get_or_create(
            user=trainer_em,
            organization=emobilis,
            defaults={"role": Membership.Role.TRAINER, "is_default": True},
        )
        Membership.objects.get_or_create(
            user=admin_jk,
            organization=jkuat,
            defaults={"role": Membership.Role.ADMIN, "is_default": True},
        )
        # Alana belongs to BOTH organizations (Section 8 example)
        Membership.objects.get_or_create(
            user=alana,
            organization=emobilis,
            defaults={"role": Membership.Role.LEARNER, "is_default": True},
        )
        Membership.objects.get_or_create(
            user=alana,
            organization=jkuat,
            defaults={"role": Membership.Role.LEARNER, "is_default": False},
        )
        for learner in (brian, claire, david):
            Membership.objects.get_or_create(
                user=learner,
                organization=emobilis,
                defaults={"role": Membership.Role.LEARNER, "is_default": True},
            )

        # Programs, Cohorts, Groups
        web_prog, _ = Program.objects.get_or_create(
            organization=emobilis,
            name="Web Development",
            defaults={
                "code": "WEB-601",
                "description": "Full-stack React & Django cohort training program.",
            },
        )
        cohort_6, _ = Cohort.objects.get_or_create(
            organization=emobilis,
            program=web_prog,
            name="Cohort 6",
            defaults={
                "status": Cohort.Status.ACTIVE,
                "start_date": date.today() - timedelta(days=30),
                "end_date": date.today() + timedelta(days=60),
            },
        )
        cohort_6.trainers.add(trainer_em)

        group_a, _ = Group.objects.get_or_create(
            organization=emobilis, cohort=cohort_6, name="Group A"
        )
        group_b, _ = Group.objects.get_or_create(
            organization=emobilis, cohort=cohort_6, name="Group B"
        )

        Enrollment.objects.get_or_create(
            organization=emobilis, cohort=cohort_6, learner=alana, defaults={"group": group_a}
        )
        Enrollment.objects.get_or_create(
            organization=emobilis, cohort=cohort_6, learner=brian, defaults={"group": group_a}
        )
        Enrollment.objects.get_or_create(
            organization=emobilis, cohort=cohort_6, learner=claire, defaults={"group": group_b}
        )
        Enrollment.objects.get_or_create(
            organization=emobilis, cohort=cohort_6, learner=david, defaults={"group": group_b}
        )

        # JKUAT Cohort for multi-org Alana demo
        ai_prog, _ = Program.objects.get_or_create(
            organization=jkuat,
            name="AI Fundamentals",
            defaults={"code": "AI-101", "description": "Applied machine learning fundamentals."},
        )
        ai_cohort_1, _ = Cohort.objects.get_or_create(
            organization=jkuat,
            program=ai_prog,
            name="AI Cohort 1",
            defaults={
                "status": Cohort.Status.ACTIVE,
                "start_date": date.today() - timedelta(days=14),
                "end_date": date.today() + timedelta(days=75),
            },
        )
        ai_cohort_1.trainers.add(admin_jk)
        Enrollment.objects.get_or_create(
            organization=jkuat, cohort=ai_cohort_1, learner=alana
        )

        # Milestones for Cohort 6
        ms1, _ = Milestone.objects.get_or_create(
            organization=emobilis,
            cohort=cohort_6,
            title="HTML & CSS Portfolio",
            defaults={"order": 1, "weight": 1, "due_date": date.today() - timedelta(days=14)},
        )
        ms2, _ = Milestone.objects.get_or_create(
            organization=emobilis,
            cohort=cohort_6,
            title="REST API with Django",
            defaults={"order": 2, "weight": 2, "due_date": date.today() + timedelta(days=10)},
        )
        for lrnr, done1, done2 in [
            (alana, True, True),
            (brian, True, False),
            (claire, True, False),
            (david, False, False),
        ]:
            MilestoneProgress.objects.get_or_create(
                organization=emobilis,
                milestone=ms1,
                learner=lrnr,
                defaults={
                    "status": (
                        MilestoneProgress.Status.COMPLETED
                        if done1
                        else MilestoneProgress.Status.NOT_STARTED
                    ),
                    "score": 88 if done1 else None,
                    "completed_at": timezone.now() if done1 else None,
                },
            )
            MilestoneProgress.objects.get_or_create(
                organization=emobilis,
                milestone=ms2,
                learner=lrnr,
                defaults={
                    "status": (
                        MilestoneProgress.Status.COMPLETED
                        if done2
                        else MilestoneProgress.Status.IN_PROGRESS
                    ),
                    "score": 92 if done2 else 55,
                    "completed_at": timezone.now() if done2 else None,
                },
            )

        # 5 completed sessions + 1 upcoming scheduled session in Cohort 6
        session_specs = [
            ("HTML & Semantic Web", -21, Session.Status.COMPLETED),
            ("CSS Flexbox & Bootstrap", -16, Session.Status.COMPLETED),
            ("JavaScript & Async Fetch", -11, Session.Status.COMPLETED),
            ("React Components & Router", -7, Session.Status.COMPLETED),
            ("Django Models & PostgreSQL", -3, Session.Status.COMPLETED),
            ("AI Risk Analytics Lab", 0, Session.Status.IN_PROGRESS),
        ]
        # Attendance trajectories:
        # Alana & Brian: strong (LOW risk)
        # Claire: dipping / late (MEDIUM risk)
        # David: attended first, missed last 4 with low participation (HIGH risk)
        trajectories = {
            alana.id: [
                (Attendance.Status.PRESENT, 92),
                (Attendance.Status.PRESENT, 88),
                (Attendance.Status.PRESENT, 90),
                (Attendance.Status.LATE, 80),
                (Attendance.Status.PRESENT, 94),
            ],
            brian.id: [
                (Attendance.Status.PRESENT, 85),
                (Attendance.Status.PRESENT, 82),
                (Attendance.Status.PRESENT, 88),
                (Attendance.Status.PRESENT, 90),
                (Attendance.Status.PRESENT, 86),
            ],
            claire.id: [
                (Attendance.Status.PRESENT, 75),
                (Attendance.Status.LATE, 65),
                (Attendance.Status.PRESENT, 60),
                (Attendance.Status.ABSENT, 20),
                (Attendance.Status.LATE, 55),
            ],
            david.id: [
                (Attendance.Status.PRESENT, 55),
                (Attendance.Status.ABSENT, 20),
                (Attendance.Status.ABSENT, 15),
                (Attendance.Status.ABSENT, 10),
                (Attendance.Status.ABSENT, 10),
            ],
        }

        for idx, (title, day_offset, sess_status) in enumerate(session_specs):
            sess, _ = Session.objects.get_or_create(
                organization=emobilis,
                cohort=cohort_6,
                title=title,
                defaults={
                    "trainer": trainer_em,
                    "session_date": date.today() + timedelta(days=day_offset),
                    "start_time": time(9, 0),
                    "duration_minutes": 90,
                    "status": sess_status,
                },
            )
            if idx < 5:
                for lrnr in (alana, brian, claire, david):
                    att_status, part_score = trajectories[lrnr.id][idx]
                    Attendance.objects.get_or_create(
                        organization=emobilis,
                        session=sess,
                        learner=lrnr,
                        defaults={
                            "status": att_status,
                            "participation_score": part_score,
                            "is_verified": True,
                            "verified_by": trainer_em,
                            "verified_at": timezone.now(),
                            "verification_details": {"method": "trainer_bulk"},
                        },
                    )

        # JKUAT Session for Alana
        Session.objects.get_or_create(
            organization=jkuat,
            cohort=ai_cohort_1,
            title="Intro to Supervised Learning",
            defaults={
                "trainer": admin_jk,
                "session_date": date.today(),
                "start_time": time(14, 0),
                "duration_minutes": 120,
                "status": Session.Status.IN_PROGRESS,
            },
        )

        # Risk snapshots if none exist yet for Cohort 6
        if not cohort_6.risk_snapshots.exists():
            evaluate_and_save_cohort_risk(organization=emobilis, cohort=cohort_6)

        # Seed welcome announcement if none exist yet
        if not Announcement.objects.filter(organization=emobilis).exists():
            ann = Announcement.objects.create(
                organization=emobilis,
                cohort=cohort_6,
                author=trainer_em,
                title="Welcome to Web Development Cohort 6",
                body="Please check in at the start of each live session and review Milestone 2 deliverables.",
                category=Announcement.Category.IMPORTANT_UPDATE,
                is_pinned=True,
            )
            dispatch_announcement_notifications(ann)

        self.stdout.write(
            self.style.SUCCESS(
                "Seeded Cohlytics demo data successfully (demo password: CohlyticsDemo123!)."
            )
        )
