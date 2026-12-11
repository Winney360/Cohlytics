"""Progress and engagement aggregation services for Cohlytics."""

from __future__ import annotations

from collections import defaultdict
from django.utils import timezone

from apps.attendance.models import Attendance, LearnerProgress, Milestone, MilestoneProgress
from apps.cohorts.models import Enrollment, Session


def classify_participation(avg_score: float | None) -> str:
    """Map numeric participation score (0-100) to human-readable level."""
    if avg_score is None:
        return "N/A"
    if avg_score >= 75:
        return "High"
    if avg_score >= 45:
        return "Medium"
    return "Low"


def compute_cohort_learner_progress(
    *,
    organization,
    cohort_id: int | None = None,
    learner_id: int | None = None,
) -> list[dict]:
    """
    Compute attendance, participation, milestone completion, and overall progress
    for each enrolled learner in `organization` (batched to avoid N+1 queries).
    """
    enrollments_qs = (
        Enrollment.objects.select_related("cohort", "cohort__program", "group", "learner")
        .filter(organization=organization)
        .exclude(status=Enrollment.Status.DROPPED)
        .order_by("cohort_id", "learner_id")
    )
    if cohort_id is not None:
        enrollments_qs = enrollments_qs.filter(cohort_id=cohort_id)
    if learner_id is not None:
        enrollments_qs = enrollments_qs.filter(learner_id=learner_id)

    enrollments = list(enrollments_qs)
    if not enrollments:
        return []

    cohort_ids = {e.cohort_id for e in enrollments}
    learner_ids = {e.learner_id for e in enrollments}

    # Batch load relevant non-cancelled sessions per cohort.
    sessions_by_cohort: dict[int, list[Session]] = defaultdict(list)
    for sess in (
        Session.objects.filter(organization=organization, cohort_id__in=cohort_ids, is_published=True, session_date__lte=timezone.localdate())
        .exclude(status__in=(Session.Status.CANCELLED, Session.Status.DRAFT))
        .prefetch_related("target_groups")
        .only("id", "cohort_id", "group_id")
    ):
        sessions_by_cohort[sess.cohort_id].append(sess)

    # Batch load attendance records keyed by (session_id, learner_id).
    attendance_map: dict[tuple[int, int], Attendance] = {}
    for att in Attendance.objects.filter(
        organization=organization,
        session__cohort_id__in=cohort_ids,
        learner_id__in=learner_ids,
    ).only("session_id", "learner_id", "status", "participation_score"):
        attendance_map[(att.session_id, att.learner_id)] = att

    # Batch load milestones per cohort.
    milestones_by_cohort: dict[int, list[Milestone]] = defaultdict(list)
    for ms in Milestone.objects.filter(
        organization=organization, cohort_id__in=cohort_ids
    ).only("id", "cohort_id", "weight"):
        milestones_by_cohort[ms.cohort_id].append(ms)

    # Batch load completed milestone IDs per learner.
    completed_milestones_by_learner: dict[int, set[int]] = defaultdict(set)
    for mp in MilestoneProgress.objects.filter(
        organization=organization,
        milestone__cohort_id__in=cohort_ids,
        learner_id__in=learner_ids,
        status=MilestoneProgress.Status.COMPLETED,
    ).only("milestone_id", "learner_id"):
        completed_milestones_by_learner[mp.learner_id].add(mp.milestone_id)

    results: list[dict] = []
    for enrollment in enrollments:
        applicable_sessions = [
            s
            for s in sessions_by_cohort[enrollment.cohort_id]
            if _session_applies_to_enrollment(s, enrollment.group_id)
        ]
        sessions_total = len(applicable_sessions)

        attended = 0
        late = 0
        absent = 0
        excused = 0
        part_scores: list[int] = []
        attended_part_scores: list[int] = []

        for sess in applicable_sessions:
            att = attendance_map.get((sess.id, enrollment.learner_id))
            if att is None:
                continue
            if att.status == Attendance.Status.PRESENT:
                attended += 1
            elif att.status == Attendance.Status.LATE:
                attended += 1
                late += 1
            elif att.status == Attendance.Status.ABSENT:
                absent += 1
            elif att.status == Attendance.Status.EXCUSED:
                excused += 1

            if att.participation_score is not None:
                part_scores.append(att.participation_score)
                if att.status in (Attendance.Status.PRESENT, Attendance.Status.LATE):
                    attended_part_scores.append(att.participation_score)

        attendance_rate = (
            round((attended / sessions_total) * 100, 1) if sessions_total > 0 else 0.0
        )
        avg_participation = (
            round(sum(part_scores) / len(part_scores), 1) if part_scores else None
        )

        milestones = milestones_by_cohort[enrollment.cohort_id]
        milestones_total = len(milestones)
        completed_ids = completed_milestones_by_learner[enrollment.learner_id]
        milestones_completed = sum(1 for ms in milestones if ms.id in completed_ids)
        total_weight = sum(ms.weight for ms in milestones)
        completed_weight = sum(ms.weight for ms in milestones if ms.id in completed_ids)
        milestone_completion_rate = (
            round((completed_weight / total_weight) * 100, 1) if total_weight > 0 else 0.0
        )

        attended_participation = (
            round(sum(attended_part_scores) / len(attended_part_scores), 1)
            if attended_part_scores
            else None
        )
        participation_component = (
            attended_participation
            if attended_participation is not None
            else attendance_rate
        )
        milestone_component = milestone_completion_rate if milestones_total > 0 else attendance_rate
        overall_progress = round(0.4 * attendance_rate + 0.3 * milestone_component + 0.3 * participation_component, 1)

        results.append(
            {
                "cohort_id": enrollment.cohort_id,
                "group_id": enrollment.group_id,
                "cohort_name": enrollment.cohort.name,
                "program_name": enrollment.cohort.program.name,
                "learner_id": enrollment.learner_id,
                "learner_email": enrollment.learner.email,
                "learner_name": (
                    f"{enrollment.learner.first_name} {enrollment.learner.last_name}".strip()
                    or enrollment.learner.username
                ),
                "enrollment_status": enrollment.status,
                "sessions_total": sessions_total,
                "sessions_attended": attended,
                "sessions_late": late,
                "sessions_absent": absent,
                "sessions_excused": excused,
                "attendance_rate": attendance_rate,
                "avg_participation": avg_participation,
                "participation_level": classify_participation(avg_participation),
                "milestones_total": milestones_total,
                "milestones_completed": milestones_completed,
                "milestone_completion_rate": milestone_completion_rate,
                "overall_progress": overall_progress,
                "engagement_score": round(
                    0.6 * attendance_rate + 0.4 * (avg_participation if avg_participation is not None else attendance_rate),
                    1,
                ),
            }
        )

    return results


def _session_applies_to_enrollment(session: Session, group_id: int | None) -> bool:
    target_group_ids = {group.id for group in session.target_groups.all()}
    if session.group_id:
        target_group_ids.add(session.group_id)
    return not target_group_ids or group_id in target_group_ids


def refresh_cohort_progress(*, organization, cohort_id: int, learner_ids: set[int] | None = None) -> list[LearnerProgress]:
    """Recalculate and persist latest progress summaries for affected learners."""
    summaries = compute_cohort_learner_progress(organization=organization, cohort_id=cohort_id)
    if learner_ids is not None:
        summaries = [item for item in summaries if item["learner_id"] in learner_ids]
    valid_ids = {item["learner_id"] for item in summaries}
    stale = LearnerProgress.objects.filter(organization=organization, cohort_id=cohort_id)
    if learner_ids is not None:
        stale = stale.filter(learner_id__in=learner_ids)
    stale.exclude(learner_id__in=valid_ids).delete()
    records = []
    for item in summaries:
        record, _ = LearnerProgress.objects.update_or_create(
            organization=organization,
            cohort_id=cohort_id,
            learner_id=item["learner_id"],
            defaults={
                "attendance_rate": item["attendance_rate"],
                "participation_score": item["avg_participation"],
                "sessions_attended": item["sessions_attended"],
                "sessions_total": item["sessions_total"],
                "completion_rate": item["milestone_completion_rate"],
                "overall_progress": item["overall_progress"],
                "engagement_score": item["engagement_score"],
            },
        )
        records.append(record)
    return records
