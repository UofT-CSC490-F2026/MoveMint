# MoveMint frontend

The patient and clinician web app. React 18 + Vite, JSX, Tailwind CSS v4. Design context lives in
`../PRODUCT.md` and `../.impeccable/` (Impeccable design skill).

## Run it

```bash
cd frontend
npm install
npm run dev          # http://localhost:5174
```

Everything runs on mock data by default, so no backend is needed.

Try other Today screen states by adding `?state=` to the address:
`notStarted`, `inProgress` (default), `allDone`, `restDay`, `error`.

## Mock data vs. the real backend

All data goes through `src/api/index.js`. Each function is either mocked or calls `/api`:

| Function | Backend today | Source |
|---|---|---|
| `getToday()` | `GET /api/today` | mock unless `VITE_USE_MOCKS=false` |
| `saveExerciseResult()` | `POST /api/results` | mock unless `VITE_USE_MOCKS=false` |
| `reportUnwell()` | `POST /api/alerts/unwell` (saved, nobody notified yet) | mock unless `VITE_USE_MOCKS=false` |
| `getMe()` | `GET /api/me` | mock unless `VITE_USE_MOCKS=false` |
| `signUpPatient()` | `POST /api/patients` | mock unless `VITE_USE_MOCKS=false` |
| `uploadSession(payload)` | `POST /api/sessions` (`backend/`) | mock unless `VITE_USE_MOCKS=false` |

To use the real backend, copy `.env.example` to `.env.local`, set `VITE_USE_MOCKS=false`, and start
the API from the repo root with `uvicorn backend.app.main:app --reload --port 8000` (see
`../backend/README.md`). Vite proxies `/api` to it; set `API_PROXY_TARGET` to point somewhere else.
Uploads need a signed-in patient: see Sign-in below.

## Sign-in

Signed out, people see Welcome → Sign in, or "I have a code" → one question per screen: code, first
name, email, password, the 6-digit code from the email. Then the referral code is redeemed
(`POST /api/patients`) and they land on Today. Someone with an account but no code yet (backend
`not_registered`) only gets the code and name steps. Help is open to everyone; signing out is on Help.

After 15 minutes without use (`VITE_IDLE_MINUTES`) an "Are you still there?" dialog counts down 2 minutes,
then signs out. It never runs on `/session/...`, because people exercise away from the keyboard.

How sign-in works depends on the mode (`src/auth/providers.js`):

| Mode | When | Sign-in |
|---|---|---|
| mock | `VITE_USE_MOCKS` unset/true | Demo accounts: margaret@example.com (any password), lee@example.com (clinician); code `DEMO2026`; `USED2026` and `OLD20260` show the errors; any 6 digits for the email code |
| dev | `VITE_USE_MOCKS=false` + `VITE_DEV_TOKEN` | One token from `python -m backend.app.dev_auth token <sub>` (backend `AUTH_MODE=dev`) |
| cognito | `VITE_USE_MOCKS=false` + `VITE_COGNITO_REGION` + `VITE_COGNITO_CLIENT_ID` | The real user pool (not yet tried: the pool doesn't exist yet) |

Tokens are kept in sessionStorage (gone when the browser closes, never in the URL). Who the person is
always comes from `GET /api/me`; a clinician account sees a "dashboard not ready" page for now.

Not built yet: "Forgot password", and the clinician MFA step.

## Structure

```
src/
  api/          the only place screens get data from (mock or real)
  auth/         who is signed in (AuthContext), sign-in providers, tokens, idle timeout
  mocks/        fictional demo data
  data/         exercise registry: add an exercise here, not in screens
  lib/pose.js   MediaPipe capture + payload_version "1" contract, copied from a2/demo/frontend
  components/   AppShell (header + nav), RouteLine, Pictogram, Icons, Button
  pages/        Today, Session, Welcome / SignIn / Join (built), Progress / Help (placeholders)
  assets/fonts/ Atkinson Hyperlegible Next (OFL), self-hosted
```

## Adding an exercise

1. Add an entry to `src/data/exercises.js` (id, name, kind, perSide, tracking, instructions).
2. Add its pictogram to `FIGURES` in `src/components/Pictogram.jsx` (64-unit grid, round strokes).
3. Use its id in a plan (mock or real). The Today route line and Start button pick it up.

## Design rules (short version)

- Tokens are in `src/index.css` (`@theme`). Use them, not raw colours.
- Patient text is never below 20px (`text-body`); controls are at least 64px tall.
- One primary (mint) button per screen. Vermilion only for Stop / I feel unwell.
- Status is always written in words as well as shown by colour or shape.
