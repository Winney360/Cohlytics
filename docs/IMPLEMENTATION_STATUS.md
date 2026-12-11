# Cohlytics MVP implementation status

## Architecture now in place

The platform uses Django REST Framework with JWT authentication, organization memberships, tenant-scoped querysets, and a React/Vite/Bootstrap frontend. The learning data path is Organization → Program → Cohort → Group → Enrollment → Session → Attendance and milestones → persisted learner progress → cohort analytics and explainable risk predictions → trainer interventions.

The organization registration flow captures type, LMS usage, and estimated scale, then recommends a Core, Analytics, or Learning Platform plan. The recommendation is stored as a trial subscription. Plan prices shown in onboarding are estimates only.

## Implemented workflows

- Organization owners can create a workspace through onboarding. Existing non-admin members cannot create organizations. Admins manage programs, cohorts, trainer assignments, organization settings, and subscription metadata.
- Admins invite trainers to programs/cohorts. Trainers create groups in assigned cohorts, receive generated unique group codes, and invite learners into their assigned groups. Invitations are single-use and expire after seven days; acceptance creates a password and role membership (and creates learner enrollment for the invited group).
- Trainers cannot read the organization-wide member directory. They see learners through assigned enrollments, and group analytics only returns the selected assigned group.
- Trainers create draft sessions for assigned learning areas, configure meeting details and attendance windows, publish sessions, and open or close attendance.
- Session publication creates notifications for the learners targeted by the cohort or group.
- Learners can view assigned sessions, check in only while the attendance window is open, and open the session meeting link.
- Progress summaries combine attendance, participation, and milestone completion into a persisted overall progress score. Attendance, enrollment, and milestone changes refresh the stored summaries.
- Cohort and group analytics and risk APIs are plan-gated. Risk scores include indicators and suggested actions; a trainer can create and update intervention records for learners in their assigned scope.
- Admins cannot create groups, enroll learners, or create/manage sessions and attendance. Trainers own groups, learner enrollment, sessions, and attendance. Learners only see their own enrollment, progress, and targeted sessions.

## Remaining product limitations

- Subscription checkout, recurring billing, plan changes, invoices, and payment webhooks are not integrated. The subscription screen is informational and cannot charge or upgrade an organization.
- Password reset and invitation revocation/resend controls are not implemented. Invitation email uses the console backend by default; production must configure SMTP or another delivery backend.
- The risk engine is a transparent rules-based score, not a trained predictive model. It needs institution-specific outcome data and validation before its probabilities should be treated as calibrated likelihoods.
- The product has Programs but no separate Course model yet; programs currently serve as the learning offering linked to cohorts.
- Notifications are in-app records; email, SMS, push delivery, and scheduled session reminders need an operational worker/provider.
- Risk evaluation can run on demand or as a Django management command. Deployments should schedule `python manage.py evaluate_learner_risk` (for example, hourly or daily); there is no Celery/queue worker yet.
- Profile/settings, detailed attendance history, report exports, and full CRUD editing screens remain incomplete.

## Operations and verification

Apply database changes with `python manage.py migrate`. Run the React app with `npm run dev` in `frontend/` and the API with `python manage.py runserver` in `backend/`.

`config.test_settings` runs the API suite on an in-memory SQLite database for local verification. Production and normal development continue to use PostgreSQL. Production deployments must set a unique `SECRET_KEY`, `DEBUG=False`, allowed hosts, trusted origins, secure database credentials, SMTP settings, `FRONTEND_URL`, and HTTPS settings.

## MVP readiness

The core tenant model, role boundaries, invitation onboarding, trainer-led group and learner setup, session/attendance workflow, progress aggregation, group/cohort analytics, and intervention records are implemented. The system is not production-ready as a paid SaaS until billing, password recovery, durable background delivery/evaluation, operational monitoring/backups, and full workflow regression coverage are completed.
