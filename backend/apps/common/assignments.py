"""Query helpers for limiting trainer reads and writes to assigned learning areas."""

from django.db.models import Q, QuerySet

from apps.cohorts.models import Cohort, Group


def assigned_cohort_ids(*, user, organization) -> QuerySet:
    return Cohort.objects.filter(organization=organization).filter(
        Q(trainers=user) | Q(program__trainers=user) | Q(groups__trainers=user)
    ).values_list("id", flat=True)


def assigned_full_cohort_ids(*, user, organization) -> QuerySet:
    """Cohorts where the trainer has whole-cohort rather than group-only scope."""
    return Cohort.objects.filter(organization=organization).filter(
        Q(trainers=user) | Q(program__trainers=user)
    ).values_list("id", flat=True)


def assigned_group_ids(*, user, organization) -> QuerySet:
    return Group.objects.filter(organization=organization).filter(
        Q(trainers=user) | Q(cohort__trainers=user) | Q(cohort__program__trainers=user)
    ).values_list("id", flat=True)


def trainer_cohort_filter(*, user, organization, cohort_path="cohort") -> Q:
    prefix = f"{cohort_path}__" if cohort_path else ""
    return (
        Q(**{f"{prefix}trainers": user})
        | Q(**{f"{prefix}program__trainers": user})
        | Q(**{f"{prefix}groups__trainers": user})
    )


def trainer_session_filter(*, user, organization, session_path: str = "session") -> Q:
    prefix = f"{session_path}__" if session_path else ""
    return (
        Q(**{f"{prefix}cohort__trainers": user})
        | Q(**{f"{prefix}cohort__program__trainers": user})
        | Q(**{f"{prefix}group__trainers": user})
        | Q(**{f"{prefix}target_groups__trainers": user})
    )


def learner_session_filter(*, user) -> Q:
    from apps.cohorts.models import Enrollment

    enrollments = Enrollment.objects.filter(learner=user).exclude(status=Enrollment.Status.DROPPED)
    cohort_ids = enrollments.values_list("cohort_id", flat=True)
    group_ids = enrollments.values_list("group_id", flat=True)
    return (
        Q(cohort_id__in=cohort_ids, group__isnull=True, target_groups__isnull=True)
        | Q(cohort_id__in=cohort_ids, group_id__in=group_ids)
        | Q(cohort_id__in=cohort_ids, target_groups__in=group_ids)
    )
