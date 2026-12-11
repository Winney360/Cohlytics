# Cohlytics

Cohlytics is a multi-tenant cohort management and learning intelligence platform. It helps learning organizations manage programs and cohorts, deliver sessions, track attendance and progress, and identify learners who may need support.

Organizations can use Cohlytics alongside an existing LMS for analytics, or use its lightweight learning management workflows. The current MVP includes explainable, rules-based learner risk scoring.

## Product workflows

- An organization admin registers an account and organization, then completes a separate setup wizard to describe their LMS usage, organization size, and plan selection.
- Admins manage programs and cohorts and invite trainers.
- Trainers work within assigned programs and cohorts, create groups, invite learners, schedule and publish sessions, and manage attendance.
- Learners accept invitations, view their group and sessions, check in during the configured attendance window, and review their progress.
- Attendance, participation, and milestones feed progress summaries and analytics. Risk insights include reasons and suggested actions, and trainers can track interventions.

The main learning data flow is:

```text
Organization → Program → Cohort → Group → Enrollment
                                      ↓
                       Session → Attendance → Progress
                                                   ↓
                                  Analytics → Risk → Intervention
```

## Repository layout

```text
backend/     Django REST API, domain apps, and migrations
frontend/    React and Vite web application
docs/        Implementation notes and readiness status
```

## Requirements

- Python 3.10 or later (use a version supported by the installed Django release)
- Node.js and npm
- PostgreSQL for normal development and deployment

## Run locally

### 1. Configure the API

Create a PostgreSQL database and user, then configure the backend environment:

```sh
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
```

Update `backend/.env` with your PostgreSQL credentials. The sample email backend writes invitation email to the Django console, which is useful locally. For real delivery, configure an SMTP backend and credentials.

Apply migrations and start Django:

```sh
python manage.py migrate
python manage.py runserver
```

The API is available at `http://127.0.0.1:8000/api/v1/`. Interactive API documentation is at `http://127.0.0.1:8000/api/docs/` and the health endpoint is `http://127.0.0.1:8000/api/v1/health/`.

### 2. Start the web application

In another terminal:

```sh
cd frontend
npm install
npm run dev
```

Vite serves the app at `http://localhost:5173` and proxies API requests to the local Django server. To use a different API address, set `VITE_API_BASE_URL` in a frontend `.env.local` file.

### 3. Create a workspace

Open the frontend and choose **Get started**. Public registration creates an organization admin and organization. The admin then completes the organization setup wizard and selects a plan. Trainers and learners join through invitations; they do not register publicly.

## Run checks

Backend tests use the in-memory SQLite test settings and do not require a running PostgreSQL server:

```sh
cd backend
source .venv/bin/activate
pytest --ds=config.test_settings
python manage.py check
```

Frontend checks:

```sh
cd frontend
npm run lint
npm run build
```

## Current MVP scope

Implemented areas include organization isolation and role permissions, invitations, program and cohort management, trainer-led groups and learner enrollment, sessions, attendance windows, progress aggregation, cohort and group analytics, risk explanations, and intervention records.

The subscription selection currently records a trial plan; payment checkout and recurring billing are not connected. Risk scoring is rules-based and is not a calibrated predictive model. Durable background workers and external notification delivery are also not configured. Review [the implementation status](docs/IMPLEMENTATION_STATUS.md) for current limitations and deployment considerations.

## Deployment notes

Do not use the sample environment values in production. Configure a unique `SECRET_KEY`, `DEBUG=False`, production `ALLOWED_HOSTS`, trusted CORS origins, secure PostgreSQL credentials, HTTPS settings, and a real email provider. Production operations also need database backups, monitoring, and a schedule for risk evaluation, for example `python manage.py evaluate_learner_risk`.
