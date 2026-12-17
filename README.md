# Medicine Assistant

A mobile-first React PWA for the WeMakeDevs × AWS Winter Hackathon.

## Run locally

```sh
npm ci
npm run dev
npm test
npm run build
npm run preview
```

Use **Try now** and choose a role. Mock mode is the default. Open a sample dashboard for a preconfigured workspace, or create a demo caregiver account to try patient setup and pairing. Demo accounts, photos, schedules and records live in the current tab's memory and reset on reload. To test a demo invitation, enter its code or open its link in the same tab. Use sample details.

## Run with FastAPI

Configure `backend/.env` using the backend environment template. Set `DATABASE_URL` and a strong `JWT_SECRET_KEY` of at least 32 bytes. In PowerShell, from the repository root run:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

In a second PowerShell terminal at the repository root run:

```powershell
npm.cmd ci
$env:VITE_DATA_MODE = 'api'
npm.cmd run dev
```

Vite proxies the same-origin `/api/v1` path to `http://127.0.0.1:8000`. Set `VITE_API_PROXY_TARGET` if FastAPI listens on another address. Open invitations in a signed-out browser session. The caregiver can copy the link and pairing code at creation, or replace the invitation to get new credentials.

For production, build with `VITE_DATA_MODE=api` and route `/api/v1` from the frontend's HTTPS origin to FastAPI. Configure FastAPI with `APP_ENV=production` and the frontend's public origin as `FRONTEND_URL`.

## Frontend

- `src/landing`, `src/layouts`, `src/screens` and `src/components` contain the landing page, role navigation and workflows.
- `src/domain` holds dose and label rules and Cold Wave thresholds. `src/state` holds shared application state.
- `src/i18n` holds Hindi and Marathi dictionaries. `src/styles` holds the shared design system.
- `src/services/mock.js` provides demo journeys. Demo label checks verify explicit samples. Actual photos get **Not sure**, and mock extraction always requires review.
- `src/services/api.js` connects cookie-backed sessions, workspace loading and caregiver onboarding to FastAPI. The adapter reads the CSRF cookie for protected writes.

Medicine management, scanner, reminder preferences and alert delivery remain demo workflows. Independent-account linking and invitation-only account recovery still require backend support. Foreground reminders and speech depend on browser support and permission. Test installation with the production preview or an HTTPS deployment.
