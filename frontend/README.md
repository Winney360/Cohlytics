# Cohlytics frontend

The Cohlytics web application is built with React, Vite, React Router, Bootstrap, and Axios. It provides a public product landing page, organization sign in, cohort and session management, and learner engagement and risk dashboards for the MVP.

## Run locally

Install dependencies and start the Vite development server:

```sh
pnpm install
pnpm dev
```

By default, Vite proxies `/api` requests to `http://127.0.0.1:8000`. Start the Django API separately. To point the frontend at a different API base URL, create a `.env.local` file:

```env
VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1
```

## Main screens

- **Landing page** — product overview and links to sign in or create a workspace.
- **Overview** — organization level program, cohort, enrollment, attendance, and risk summary.
- **Programs & cohorts** — create programs and cohorts and review their status and dates.
- **Sessions** — schedule learning sessions and review the session list.
- **Analytics & risk** — inspect cohort engagement and learner risk indicators, and run a risk evaluation.

Users sign in with an account provided by the Django API. Registration can also create the first organization when an organization name is supplied.

## Production build

```sh
pnpm build
```
