"""Analytics aggregation and AI risk prediction services."""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction

from apps.analytics.ml import score_learner_risk
from apps.analytics.models import LearnerRiskSnapshot
from apps.attendance.models import Attendance, Milestone, MilestoneProgress
from apps.attendance.services import compute_cohort_learner_progress, _session_applies_to_enrollment
from apps.cohorts.models import Cohort, Enrollment, Group, Program, Session
from apps.notifications.models import Notification


def _build_learner_feature_map(
    *,
    organization,
    cohort: Cohort,
) -> list[dict]:
    """
    Extract behavioral features and compute scikit-learn risk predictions for
    every active/completed learner enrolled in `cohort`.
    """
    enrollments = list(
        Enrollment.objects.select_related("learner")
        .filter(organization=organization, cohort=cohort)
        .exclude(status=Enrollment.Status.DROPPED)
        .order_by("learner_id")
    )
    if not enrollments:
        return []

    sessions = list(
        Session.objects.filter(organization=organization, cohort=cohort, is_published=True)
        .exclude(status__in=(Session.Status.CANCELLED, Session.Status.DRAFT))
        .prefetch_related("target_groups")
        .order_by("session_date", "start_time", "id")
    )
    session_ids = [s.id for s in sessions]

    attendances = list(
        Attendance.objects.filter(organization=organization, session_id__in=session_ids)
    )
    att_by_pair: dict[tuple[int, int], Attendance] = {
        (a.session_id, a.learner_id): a for a in attendances
    }
    sessions_with_any_attendance = {a.session_id for a in attendances}

    milestones = list(Milestone.objects.filter(organization=organization, cohort=cohort))
    total_milestone_weight = sum(m.weight for m in milestones)
    has_milestones = len(milestones) > 0

    completed_by_learner: dict[int, set[int]] = defaultdict(set)
    if has_milestones:
        for mp in MilestoneProgress.objects.filter(
            organization=organization,
            milestone__cohort=cohort,
            status=MilestoneProgress.Status.COMPLETED,
        ).only("milestone_id", "learner_id"):
            completed_by_learner[mp.learner_id].add(mp.milestone_id)

    predictions: list[dict] = []
    for enrollment in enrollments:
        learner = enrollment.learner
        # Include sessions that are completed, have an attendance record for this learner,
        # or have attendance recorded for the session at all (excludes future unstarted sessions).
        evaluated_sessions = [
            s
            for s in sessions
            if _session_applies_to_enrollment(s, enrollment.group_id)
            and (
                s.status == Session.Status.COMPLETED
                or s.id in sessions_with_any_attendance
                or (s.id, learner.id) in att_by_pair
            )
        ]

        attended_flags: list[int] = []
        late_count = 0
        part_scores: list[int] = []
        recorded_count = 0

        for sess in evaluated_sessions:
            att = att_by_pair.get((sess.id, learner.id))
            if att is not None:
                recorded_count += 1
                if att.status in (Attendance.Status.PRESENT, Attendance.Status.LATE):
                    attended_flags.append(1)
                    if att.status == Attendance.Status.LATE:
                        late_count += 1
                elif att.status == Attendance.Status.EXCUSED:
                    attended_flags.append(1)
                else:
                    attended_flags.append(0)
                if att.participation_score is not None:
                    part_scores.append(att.participation_score)
            else:
                attended_flags.append(0)

        total_eval = len(attended_flags)
        attendance_rate = (
            round((sum(attended_flags) / total_eval) * 100.0, 1) if total_eval > 0 else 0.0
        )
        late_ratio = round((late_count / total_eval) * 100.0, 1) if total_eval > 0 else 0.0

        recent_window = attended_flags[-3:] if total_eval > 0 else []
        recent_rate = (
            round((sum(recent_window) / len(recent_window)) * 100.0, 1)
            if recent_window
            else 0.0
        )

        earlier_window = attended_flags[:-3]
        if earlier_window:
            earlier_rate = (sum(earlier_window) / len(earlier_window)) * 100.0
            trend_delta = round(recent_rate - earlier_rate, 1)
        elif total_eval >= 2:
            midpoint = total_eval // 2
            first_half = (sum(attended_flags[:midpoint]) / midpoint) * 100.0
            second_half = (sum(attended_flags[midpoint:]) / (total_eval - midpoint)) * 100.0
            trend_delta = round(second_half - first_half, 1)
        else:
            trend_delta = 0.0

        consecutive_missed = 0
        for flag in reversed(attended_flags):
            if flag == 0:
                consecutive_missed += 1
            else:
                break

        avg_participation = (
            round(sum(part_scores) / len(part_scores), 1) if part_scores else 50.0
        )

        if has_milestones and total_milestone_weight > 0:
            done_ids = completed_by_learner[learner.id]
            done_weight = sum(m.weight for m in milestones if m.id in done_ids)
            milestone_rate = round((done_weight / total_milestone_weight) * 100.0, 1)
        else:
            milestone_rate = attendance_rate

        features = {
            "attendance_rate": attendance_rate,
            "recent_attendance_rate": recent_rate,
            "attendance_trend_delta": trend_delta,
            "consecutive_missed": float(consecutive_missed),
            "late_ratio": late_ratio,
            "avg_participation": avg_participation,
            "milestone_completion_rate": milestone_rate,
            "engagement_score": round(0.6 * attendance_rate + 0.4 * avg_participation, 1),
        }

        scored = score_learner_risk(
            features,
            recorded_sessions_count=total_eval if recorded_count > 0 else 0,
            has_milestones=has_milestones,
        )

        predictions.append(
            {
                "cohort_id": cohort.id,
                "cohort_name": cohort.name,
                "learner_id": learner.id,
                "group_id": enrollment.group_id,
                "learner_email": learner.email,
                "learner_name": (
                    f"{learner.first_name} {learner.last_name}".strip() or learner.username
                ),
                "risk_score": scored["risk_score"],
                "risk_level": scored["risk_level"],
                "indicators": scored["indicators"],
                "recommended_actions": scored["recommended_actions"],
                "features": features,
                "model_version": scored["model_version"],
            }
        )

    predictions.sort(key=lambda row: (-row["risk_score"], row["learner_id"]))
    return predictions


def predict_cohort_risk(*, organization, cohort: Cohort) -> list[dict]:
    """Compute live risk predictions for all enrolled learners in `cohort`."""
    return _build_learner_feature_map(organization=organization, cohort=cohort)


@transaction.atomic
def evaluate_and_save_cohort_risk(
    *, organization, cohort: Cohort
) -> list[LearnerRiskSnapshot]:
    """Run risk prediction for `cohort` and persist LearnerRiskSnapshot rows."""
    predictions = _build_learner_feature_map(organization=organization, cohort=cohort)
    if not predictions:
        return []

    previous_by_learner = {}
    for item in predictions:
        previous_by_learner[item["learner_id"]] = LearnerRiskSnapshot.objects.filter(
            organization=organization, cohort=cohort, learner_id=item["learner_id"]
        ).order_by("-evaluated_at").first()
    snapshots = [
        LearnerRiskSnapshot(
            organization=organization,
            cohort=cohort,
            learner_id=item["learner_id"],
            risk_score=item["risk_score"],
            risk_level=item["risk_level"],
            indicators=item["indicators"],
            recommended_actions=item["recommended_actions"],
            features=item["features"],
            model_version=item["model_version"],
        )
        for item in predictions
    ]
    created = LearnerRiskSnapshot.objects.bulk_create(snapshots)
    alerts = []
    snapshot_by_learner = {snapshot.learner_id: snapshot for snapshot in created}
    for item in predictions:
        previous = previous_by_learner[item["learner_id"]]
        if item["risk_level"] != "HIGH" or (previous and previous.risk_level == "HIGH"):
            continue
        learner_name = item["learner_name"]
        snapshot = snapshot_by_learner[item["learner_id"]]
        trainer_ids = set(cohort.trainers.values_list("id", flat=True))
        trainer_ids.update(cohort.program.trainers.values_list("id", flat=True))
        if item["group_id"]:
            group_trainers = cohort.groups.filter(pk=item["group_id"]).values_list("trainers__id", flat=True)
            trainer_ids.update(trainer_id for trainer_id in group_trainers if trainer_id is not None)
        for trainer_id in trainer_ids:
            alerts.append(Notification(
                organization=organization,
                recipient_id=trainer_id,
                risk_snapshot=snapshot,
                notification_type=Notification.Type.RISK_ALERT,
                title=f"Learner needs a check-in: {learner_name}",
                message=" ".join(item["indicators"][:2]),
                metadata={"cohort_id": cohort.id, "learner_id": item["learner_id"], "risk_score": item["risk_score"]},
            ))
    if alerts:
        Notification.objects.bulk_create(alerts, ignore_conflicts=True)
    return created


def compute_cohort_analytics(*, organization, cohort: Cohort, include_risk: bool = True) -> dict:
    """Build detailed cohort dashboard analytics (trends, participation, trainers, risk)."""
    progress_rows = compute_cohort_learner_progress(
        organization=organization, cohort_id=cohort.id
    )
    learners_total = len(progress_rows)

    participation_dist = {"High": 0, "Medium": 0, "Low": 0, "N/A": 0}
    part_values: list[float] = []
    for row in progress_rows:
        participation_dist[row["participation_level"]] += 1
        if row["avg_participation"] is not None:
            part_values.append(row["avg_participation"])

    avg_attendance_rate = (
        round(sum(r["attendance_rate"] for r in progress_rows) / learners_total, 1)
        if learners_total > 0
        else 0.0
    )
    avg_overall_progress = (
        round(sum(r["overall_progress"] for r in progress_rows) / learners_total, 1)
        if learners_total > 0
        else 0.0
    )
    avg_participation = (
        round(sum(part_values) / len(part_values), 1) if part_values else None
    )

    enrollments = list(
        Enrollment.objects.filter(organization=organization, cohort=cohort)
        .exclude(status=Enrollment.Status.DROPPED)
        .only("learner_id", "group_id")
    )
    sessions = list(
        Session.objects.select_related("trainer")
        .filter(organization=organization, cohort=cohort, is_published=True)
        .exclude(status__in=(Session.Status.CANCELLED, Session.Status.DRAFT))
        .prefetch_related("target_groups")
        .order_by("session_date", "start_time", "id")
    )
    attendances = list(
        Attendance.objects.filter(
            organization=organization,
            session_id__in=[s.id for s in sessions],
        )
    )
    att_by_session: dict[int, list[Attendance]] = defaultdict(list)
    for att in attendances:
        att_by_session[att.session_id].append(att)

    attendance_trend: list[dict] = []
    trainer_buckets: dict[int, dict] = {}

    for sess in sessions:
        target_group_ids = {group.id for group in sess.target_groups.all()}
        if sess.group_id:
            target_group_ids.add(sess.group_id)
        expected = sum(
            1
            for e in enrollments
            if not target_group_ids or e.group_id in target_group_ids
        )
        sess_atts = att_by_session[sess.id]
        present_count = sum(1 for a in sess_atts if a.status == Attendance.Status.PRESENT)
        late_count = sum(1 for a in sess_atts if a.status == Attendance.Status.LATE)
        absent_count = sum(1 for a in sess_atts if a.status == Attendance.Status.ABSENT)
        excused_count = sum(1 for a in sess_atts if a.status == Attendance.Status.EXCUSED)
        attended = present_count + late_count
        sess_rate = round((attended / expected) * 100.0, 1) if expected > 0 else 0.0
        sess_part_scores = [
            a.participation_score for a in sess_atts if a.participation_score is not None
        ]
        sess_avg_part = (
            round(sum(sess_part_scores) / len(sess_part_scores), 1)
            if sess_part_scores
            else None
        )

        attendance_trend.append(
            {
                "session_id": sess.id,
                "title": sess.title,
                "session_date": sess.session_date,
                "status": sess.status,
                "expected_learners": expected,
                "present_count": present_count,
                "late_count": late_count,
                "absent_count": absent_count,
                "excused_count": excused_count,
                "attendance_rate": sess_rate,
                "avg_participation": sess_avg_part,
            }
        )

        if sess.trainer is not None:
            t_id = sess.trainer_id
            if t_id not in trainer_buckets:
                trainer_buckets[t_id] = {
                    "trainer_id": t_id,
                    "trainer_email": sess.trainer.email,
                    "trainer_name": (
                        f"{sess.trainer.first_name} {sess.trainer.last_name}".strip()
                        or sess.trainer.username
                    ),
                    "sessions_count": 0,
                    "_rates": [],
                    "_parts": [],
                }
            bucket = trainer_buckets[t_id]
            bucket["sessions_count"] += 1
            bucket["_rates"].append(sess_rate)
            if sess_avg_part is not None:
                bucket["_parts"].append(sess_avg_part)

    trainer_summary = [
        {
            "trainer_id": b["trainer_id"],
            "trainer_email": b["trainer_email"],
            "trainer_name": b["trainer_name"],
            "sessions_count": b["sessions_count"],
            "avg_attendance_rate": round(sum(b["_rates"]) / len(b["_rates"]), 1),
            "avg_participation": (
                round(sum(b["_parts"]) / len(b["_parts"]), 1) if b["_parts"] else None
            ),
        }
        for b in trainer_buckets.values()
    ]

    risk_predictions = predict_cohort_risk(organization=organization, cohort=cohort) if include_risk else []
    risk_summary = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for pred in risk_predictions:
        risk_summary[pred["risk_level"]] += 1

    return {
        "cohort": {
            "id": cohort.id,
            "name": cohort.name,
            "program_id": cohort.program_id,
            "program_name": cohort.program.name,
            "status": cohort.status,
            "start_date": cohort.start_date,
            "end_date": cohort.end_date,
        },
        "summary": {
            "learners_total": learners_total,
            "sessions_total": len(sessions),
            "sessions_completed": sum(
                1 for s in sessions if s.status == Session.Status.COMPLETED
            ),
            "avg_attendance_rate": avg_attendance_rate,
            "avg_participation": avg_participation,
            "avg_overall_progress": avg_overall_progress,
            "participation_distribution": participation_dist,
            "risk_summary": risk_summary,
        },
        "attendance_trend": attendance_trend,
        "trainer_summary": trainer_summary,
    }


def compute_group_analytics(*, organization, group: Group, include_risk: bool = True) -> dict:
    """Return group-only performance, session attendance, and risk summaries."""
    from apps.attendance.services import _session_applies_to_enrollment

    progress_rows = [
        row for row in compute_cohort_learner_progress(organization=organization, cohort_id=group.cohort_id)
        if row["group_id"] == group.id
    ]
    learner_ids = {row["learner_id"] for row in progress_rows}
    sessions = list(
        Session.objects.filter(organization=organization, cohort_id=group.cohort_id, is_published=True)
        .exclude(status__in=(Session.Status.DRAFT, Session.Status.CANCELLED))
        .prefetch_related("target_groups")
        .order_by("session_date", "start_time", "id")
    )
    enrollments = list(Enrollment.objects.filter(organization=organization, cohort_id=group.cohort_id, group_id=group.id).exclude(status=Enrollment.Status.DROPPED))
    attendance_by_session = defaultdict(list)
    for attendance in Attendance.objects.filter(organization=organization, session__in=sessions, learner_id__in=learner_ids):
        attendance_by_session[attendance.session_id].append(attendance)
    attendance_trend = []
    for session in sessions:
        if not _session_applies_to_enrollment(session, group.id):
            continue
        records = attendance_by_session[session.id]
        present = sum(item.status in (Attendance.Status.PRESENT, Attendance.Status.LATE) for item in records)
        expected = len(enrollments)
        attendance_trend.append({
            "session_id": session.id,
            "title": session.title,
            "session_date": session.session_date,
            "expected_learners": expected,
            "attended": present,
            "attendance_rate": round(100 * present / expected, 1) if expected else 0.0,
        })
    predictions = [item for item in predict_cohort_risk(organization=organization, cohort=group.cohort) if item["group_id"] == group.id] if include_risk else []
    risks = {level: sum(item["risk_level"] == level for item in predictions) for level in ("HIGH", "MEDIUM", "LOW")}
    count = len(progress_rows)
    def mean(key):
        return round(sum(row[key] or 0 for row in progress_rows) / count, 1) if count else 0.0
    return {
        "group": {"id": group.id, "name": group.name, "code": group.code, "cohort_id": group.cohort_id, "cohort_name": group.cohort.name, "program_name": group.cohort.program.name},
        "summary": {"learners_total": count, "avg_attendance_rate": mean("attendance_rate"), "avg_overall_progress": mean("overall_progress"), "avg_engagement_score": mean("engagement_score"), "risk_summary": risks},
        "attendance_trend": attendance_trend,
        "learners": [{**row, "risk": next((item for item in predictions if item["learner_id"] == row["learner_id"]), None)} for row in progress_rows],
    }


def compute_organization_overview(*, organization, cohort_ids: list[int] | None = None, include_risk: bool = True) -> dict:
    """Compute organization-level analytics KPIs and per-cohort summaries."""
    cohorts_qs = Cohort.objects.select_related("program").filter(organization=organization).exclude(status=Cohort.Status.ARCHIVED)
    if cohort_ids is not None:
        cohorts_qs = cohorts_qs.filter(id__in=cohort_ids)
    cohorts = list(cohorts_qs.order_by("-start_date", "id"))
    active_cohorts = sum(1 for c in cohorts if c.status == Cohort.Status.ACTIVE)

    progress_rows = []
    for cohort in cohorts:
        progress_rows.extend(compute_cohort_learner_progress(organization=organization, cohort_id=cohort.id))
    total_sessions = (
        Session.objects.filter(organization=organization, cohort_id__in=[c.id for c in cohorts], is_published=True)
        .exclude(status__in=(Session.Status.CANCELLED, Session.Status.DRAFT)).count()
    )

    program_count = Program.objects.filter(organization=organization, is_active=True, cohorts__in=cohorts).distinct().count() if cohort_ids is not None else Program.objects.filter(organization=organization, is_active=True).count()

    by_cohort_progress: dict[int, list[dict]] = defaultdict(list)
    for row in progress_rows:
        by_cohort_progress[row["cohort_id"]].append(row)

    high_risk_count = 0
    cohort_summaries: list[dict] = []
    for cohort in cohorts:
        rows = by_cohort_progress[cohort.id]
        learner_count = len(rows)
        avg_att = (
            round(sum(r["attendance_rate"] for r in rows) / learner_count, 1)
            if learner_count > 0
            else 0.0
        )
        avg_prog = (
            round(sum(r["overall_progress"] for r in rows) / learner_count, 1)
            if learner_count > 0
            else 0.0
        )
        preds = predict_cohort_risk(organization=organization, cohort=cohort) if include_risk else []
        cohort_high_risk = sum(1 for p in preds if p["risk_level"] == "HIGH")
        high_risk_count += cohort_high_risk
        cohort_summaries.append(
            {
                "cohort_id": cohort.id,
                "cohort_name": cohort.name,
                "program_name": cohort.program.name,
                "status": cohort.status,
                "learners_count": learner_count,
                "avg_attendance_rate": avg_att,
                "avg_overall_progress": avg_prog,
                "high_risk_count": cohort_high_risk,
            }
        )

    part_values = [
        r["avg_participation"] for r in progress_rows if r["avg_participation"] is not None
    ]
    return {
        "total_programs": program_count,
        "total_cohorts": len(cohorts),
        "active_cohorts": active_cohorts,
        "total_enrollments": len(progress_rows),
        "total_learners": len({row["learner_id"] for row in progress_rows}),
        "total_sessions": total_sessions,
        "avg_attendance_rate": (
            round(sum(r["attendance_rate"] for r in progress_rows) / len(progress_rows), 1)
            if progress_rows
            else 0.0
        ),
        "avg_participation": (
            round(sum(part_values) / len(part_values), 1) if part_values else None
        ),
        "completion_rate": round(sum(row["overall_progress"] for row in progress_rows) / len(progress_rows), 1) if progress_rows else 0.0,
        "high_risk_learners_count": high_risk_count,
        "cohort_summaries": cohort_summaries,
    }
