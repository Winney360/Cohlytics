"""Notification fan-out and session reminder services."""

from __future__ import annotations

from apps.accounts.models import Membership
from apps.cohorts.models import Enrollment, Session
from apps.notifications.models import Announcement, Notification


def _get_announcement_recipient_ids(announcement: Announcement) -> list[int]:
    if announcement.cohort_id is not None:
        qs = Enrollment.objects.filter(
            organization=announcement.organization,
            cohort_id=announcement.cohort_id,
        ).exclude(status=Enrollment.Status.DROPPED)
        if announcement.group_id is not None:
            qs = qs.filter(group_id=announcement.group_id)
        recipient_ids = set(qs.values_list("learner_id", flat=True))
    else:
        recipient_ids = set(
            Membership.objects.filter(
                organization=announcement.organization,
                is_active=True,
            ).values_list("user_id", flat=True)
        )

    if announcement.author_id is not None:
        recipient_ids.discard(announcement.author_id)
    return sorted(recipient_ids)


def dispatch_announcement_notifications(announcement: Announcement) -> list[Notification]:
    """Create inbox notifications for all targeted recipients of `announcement`."""
    recipient_ids = _get_announcement_recipient_ids(announcement)
    if not recipient_ids:
        return []

    type_map = {
        Announcement.Category.ANNOUNCEMENT: Notification.Type.ANNOUNCEMENT,
        Announcement.Category.SESSION_REMINDER: Notification.Type.SESSION_REMINDER,
        Announcement.Category.IMPORTANT_UPDATE: Notification.Type.ANNOUNCEMENT,
    }
    notif_type = type_map.get(announcement.category, Notification.Type.ANNOUNCEMENT)

    notifications = [
        Notification(
            organization=announcement.organization,
            recipient_id=user_id,
            announcement=announcement,
            notification_type=notif_type,
            title=announcement.title,
            message=announcement.body,
            metadata={
                "category": announcement.category,
                "cohort_id": announcement.cohort_id,
                "group_id": announcement.group_id,
            },
        )
        for user_id in recipient_ids
    ]
    return Notification.objects.bulk_create(notifications)


def send_session_reminders(
    session: Session, *, custom_message: str = ""
) -> list[Notification]:
    """Send session reminder notifications to enrolled learners for `session`."""
    recipient_ids = session_recipient_ids(session)
    if not recipient_ids:
        return []

    when = f"{session.session_date}"
    if session.start_time:
        when = f"{when} at {session.start_time.strftime('%H:%M')}"

    title = f"Reminder: {session.title}"
    message = custom_message.strip() or (
        f"Upcoming session '{session.title}' for {session.cohort.name} on {when} "
        f"({session.duration_minutes} mins)."
    )

    return _create_session_notifications(session, recipient_ids, title, message)


def session_recipient_ids(session: Session) -> list[int]:
    qs = Enrollment.objects.filter(
        organization=session.organization,
        cohort=session.cohort,
    ).exclude(status=Enrollment.Status.DROPPED)
    group_ids = set(session.target_groups.values_list("id", flat=True))
    if session.group_id:
        group_ids.add(session.group_id)
    if group_ids:
        qs = qs.filter(group_id__in=group_ids)

    return sorted(set(qs.values_list("learner_id", flat=True)))


def _create_session_notifications(session: Session, recipient_ids: list[int], title: str, message: str):
    notifications = [
        Notification(
            organization=session.organization,
            recipient_id=user_id,
            session=session,
            notification_type=Notification.Type.SESSION_REMINDER,
            title=title,
            message=message,
            metadata={
                "cohort_id": session.cohort_id,
                "session_id": session.id,
                "session_date": str(session.session_date),
            },
        )
        for user_id in recipient_ids
    ]
    return Notification.objects.bulk_create(notifications)


def dispatch_session_published(session: Session) -> list[Notification]:
    """Notify targeted learners when a trainer publishes a session."""
    recipients = session_recipient_ids(session)
    if not recipients:
        return []
    message = f"{session.title} is scheduled for {session.session_date}."
    return _create_session_notifications(session, recipients, f"New session: {session.title}", message)
