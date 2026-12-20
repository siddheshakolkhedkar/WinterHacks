<div align="center">
  <img src="public/icons/icon-192.png" width="96" alt="MediMitra app icon" />
  <h1>MediMitra</h1>
  <p><strong>Your medicine companion. Your family's peace of mind.</strong></p>
  <p>A multilingual, AI-assisted medication management PWA for patients and caregivers.</p>
  <p>
    <a href="https://winter-hacks.vercel.app/"><strong>Try MediMitra →</strong></a> ·
    <a href="#architecture">Architecture</a> ·
    <a href="#getting-started">Getting started</a>
  </p>
  <img alt="React" src="https://img.shields.io/badge/React-Frontend-087EA4?logo=react&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white" />
  <img alt="AWS" src="https://img.shields.io/badge/AWS-Cloud-FF9900" />
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-Database-4169E1?logo=postgresql&logoColor=white" />
  <img alt="PWA" src="https://img.shields.io/badge/PWA-Installable-5A0FC8" />
  <p>Built for the WeMakeDevs × AWS Winter Hackathon 2026.</p>
</div>

---

## The problem

Managing multiple medicines can be difficult for older adults, particularly when they live alone. Similar-looking packaging, complex schedules, language barriers and missed doses make everyday medication routines harder. During cold waves and foggy winter days, disrupted routines and difficulties travelling for refills can add to these challenges. Family caregivers may not be nearby to help.

**MediMitra brings medicine identification support, scheduling, adherence tracking and caregiver coordination into one accessible application.** It supports independent patients as well as patients linked to a caregiver.

## What MediMitra offers

| Feature | What it does |
| --- | --- |
| AI-assisted medicine registration | Extracts visible packaging details using Gemini for human review, or lets users enter medicine details manually. |
| Medicine label check | Compares an independently scanned label against the registered medicine identity and reports match, mismatch or uncertainty. |
| Medication management | Register medicines, configure schedules, edit or discontinue them, and track known stock levels. |
| Dose tracking | Confirm or skip individual doses, view a calendar and preserve historical records when schedules change. |
| Caregiver workspace | Invite and link patients, manage their medicines and schedules, and view adherence and alerts with authorized access. |
| Reminders and refill alerts | A scheduled backend workflow processes due doses, stock alerts and caregiver escalation, with Web Push support. |
| Cold Wave Care | A simulated winter-care mode adjusts reminder and escalation policies to support disrupted routines. |
| Multilingual UI | English, Hindi and Marathi interface options, with browser-local language preferences. |
| Installable PWA | Mobile-first interface with large controls, responsive layouts and browser-dependent speech and notification support. |

## How it works

1. A patient registers independently or accepts a caregiver invitation and creates permanent login credentials.
2. Medicines are added manually or from a packaging photo. AI-extracted details require human review.
3. The patient or authorized caregiver configures medication schedules.
4. The patient can check a package against the registered identity before separately confirming a dose.
5. Dose history, stock information and caregiver alerts help users coordinate their medication routine.

### Winter theme: Cold Wave Care

Cold Wave Care is a simulated winter-response feature rather than a live medical or weather prediction system. It demonstrates how reminders, refill awareness and caregiver escalation can adapt when cold weather disrupts everyday routines.

## Architecture

```mermaid
flowchart TD
    P[Patient] --> UI[React PWA on Vercel]
    C[Caregiver] --> UI
    UI -->|Same-origin HTTPS API| API[FastAPI on Render]
    API <-->|SQLAlchemy| DB[(Neon PostgreSQL)]
    API <-->|Private reference images| S3[Amazon S3]
    API <-->|Label extraction| AI[Gemini API]
    E[Amazon EventBridge Scheduler] -->|Scheduled invocation| L[AWS Lambda]
    L -->|Authenticated POST| API
    L --> CW[Amazon CloudWatch]
    API -->|VAPID-authenticated Web Push| PUSH[Browser push service]
    PUSH --> SW[PWA service worker]
    SW --> P
    SW --> C
```

### AWS integration

| AWS service | Role in MediMitra |
| --- | --- |
| Amazon S3 | Stores private medicine reference images; time-limited signed URLs provide controlled access. |
| Amazon EventBridge Scheduler | Configured to invoke the reminder worker periodically. |
| AWS Lambda | Sends authenticated requests to the backend reminder-processing endpoint. |
| Amazon CloudWatch | Captures Lambda execution logs and processing summaries. |
| AWS IAM | Provides scoped storage permissions and service execution roles. |

The reminder workflow is designed to process due doses, create or dispatch eligible alerts and avoid obsolete schedule reminders. Actual background delivery depends on scheduler activation, backend availability, valid push subscriptions and browser/device permissions.

## Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | React, Vite, Tailwind CSS, Lucide, PWA service worker |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy |
| Database | Neon PostgreSQL, Alembic |
| AI | Google Gemini vision-capable API and deterministic label comparison |
| Notifications | Web Push, VAPID, AWS Lambda and EventBridge |
| Storage and observability | Amazon S3, IAM, CloudWatch |
| Hosting | Vercel (frontend), Render (backend) |
| Authentication | Argon2 password hashing, revocable JWT cookie sessions, CSRF protection |

## Getting started

### 1. Quick demo (no backend required)

Use a current Node.js LTS version compatible with Vite and npm.

```bash
git clone https://github.com/siddheshakolkhedkar/WinterHacks.git
cd WinterHacks
npm ci
npm run dev
```

Open the local URL printed by Vite. Mock mode is the default. Select a role and explore a sample dashboard or caregiver setup with fictional information. Mock records live in the current tab's memory and reset on reload. Actual photos in mock mode do not provide a verified medicine match.

### 2. Run the full application

Prerequisites: Python 3.13 (development environment), Node.js/npm and a dedicated PostgreSQL development database. For optional cloud features, configure your own Gemini API credentials, AWS S3 access and VAPID keys.

From the repository root, in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` before continuing. Use a **development database**, not the hosted production database. Set `DATABASE_URL`, `JWT_SECRET_KEY` (a strong random key of at least 32 bytes), and `FRONTEND_URL=http://localhost:5173`. See the [environment template](backend/.env.example) for all integration settings.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

In a second terminal at the repository root:

```powershell
npm ci
$env:VITE_DATA_MODE = 'api'
npm run dev
```

Vite proxies `/api/v1` to `http://127.0.0.1:8000`. For a different local backend address, set `VITE_API_PROXY_TARGET` before starting Vite. Open invitations in a signed-out browser session.

### 3. Integration configuration

| Configuration | Environment variables |
| --- | --- |
| Database and authentication | `DATABASE_URL`, `JWT_SECRET_KEY` |
| Application | `APP_ENV`, `FRONTEND_URL`, `APP_TIMEZONE` |
| AI scanner | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| AWS storage | `AWS_REGION`, `S3_BUCKET_NAME`, AWS credentials |
| Web Push | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` |
| Scheduler | `SCHEDULER_SECRET` |

Keep secrets in backend environment variables. Never commit `.env`, private keys or credentials. The Lambda worker uses a `SCHEDULER_URL` pointing to the deployed `/api/v1/internal/reminders/run` endpoint and the matching `SCHEDULER_SECRET`. Keep scheduled execution disabled until the reminder workflow is tested with fictional accounts.

### 4. Tests and build

```bash
npm test
npm run build
```

Run backend tests from `backend/` using an isolated disposable PostgreSQL test database configured according to the test environment. Never point tests at production.

```bash
python -m pytest -q
```

For production, build with `VITE_DATA_MODE=api`, route `/api/v1` through the frontend HTTPS origin, and configure FastAPI with `APP_ENV=production` and the exact public `FRONTEND_URL`. The repository contains the Vercel rewrite configuration.

## Repository structure

```text
WinterHacks/
├── src/
│   ├── landing/        # Public landing page
│   ├── layouts/        # Role-specific navigation
│   ├── screens/        # Patient and caregiver workflows
│   ├── components/     # Shared UI components
│   ├── domain/         # Client-side domain rules
│   ├── services/       # API, mock, push and browser adapters
│   ├── state/          # Application state
│   ├── i18n/           # UI localization
│   └── styles/         # Responsive design system
├── public/             # App icons and push service worker
├── test/               # Frontend tests
├── backend/
│   ├── app/            # API, models and domain services
│   ├── alembic/        # Database migrations
│   ├── tests/          # Backend regression tests
│   └── .env.example    # Integration configuration template
├── vercel.json         # Production API routing
└── vite.config.js      # Vite and PWA configuration
```

## Safety, privacy and limitations

- MediMitra is a hackathon prototype, not a medical device, medical advice service or substitute for a pharmacist or clinician.
- The scanner compares visible packaging evidence; it does not guarantee medicine authenticity, suitability, or safe administration. Sparse or unreadable evidence may produce an uncertain result. Users confirm doses separately.
- Medicine photos are stored privately, and authenticated access is scoped to patients and authorized caregivers. Use fictional data when exploring the demo.
- Background notifications are best-effort. They depend on network connectivity, browser support, permissions and hosting availability; they are not suitable as the sole reminder for essential medication.
- Hindi and Marathi support focuses on the UI. Full server-side localization and device voice availability are limitations.
- Cold Wave Care uses simulated conditions. It is not a live weather warning service.

## Future scope

Verified account recovery, fuller localization of backend messages and notifications, improved accessible voice interactions, live weather integration, and stronger hosting reliability and clinical validation.

---

<div align="center">
  <strong>MediMitra — making everyday medication routines easier to manage, together.</strong>
  <br />
  <a href="https://winter-hacks.vercel.app/">Live application</a> · <a href="https://github.com/siddheshakolkhedkar/WinterHacks/issues">Report an issue</a>
</div>
