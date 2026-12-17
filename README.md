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

Use **Try now** and choose a role. Open a sample dashboard for a preconfigured workspace, or create a demo caregiver account to try patient setup and pairing. Demo accounts, photos, schedules and records live in the current tab's memory and reset on reload. To test an invitation, enter its code or open its link in the same tab. Use sample details.

## Frontend

- `src/landing`, `src/layouts`, `src/screens` and `src/components` contain the landing page, role navigation and workflows.
- `src/domain` holds dose and label rules and Cold Wave thresholds. `src/state` holds shared application state.
- `src/i18n` holds Hindi and Marathi dictionaries. `src/styles` holds the shared design system.
- `src/services/mock.js` provides demo journeys. Demo label checks verify explicit samples. Actual photos get **Not sure**, and mock extraction always requires review.
- `src/services/api.js` defines the Fetch adapter. Set `VITE_DATA_MODE=api` to opt in and `VITE_API_BASE_URL` to override `/api/v1`.

The backend still needs session and consent enforcement, durable schedules and records, invitation redemption, photo storage, label recognition, weather data and alert delivery. Foreground reminders and speech depend on browser support and permission. Test installation with the production preview or an HTTPS deployment.
