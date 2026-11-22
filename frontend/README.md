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
| `getToday()` | no endpoint (no users or plans yet) | `src/mocks/today.js` |
| `uploadSession(payload)` | `POST /api/sessions` (`backend/`) | mock unless `VITE_USE_MOCKS=false` |

To use the real backend, copy `.env.example` to `.env.local`, set `VITE_USE_MOCKS=false`, and start
the API from the repo root with `uvicorn backend.app.main:app --reload --port 8000` (see
`../backend/README.md`). Vite proxies `/api` to it; set `API_PROXY_TARGET` to point somewhere else.
Uploads need a signed-in patient. Until the sign-in screens exist, run the backend with `AUTH_MODE=dev`
and put a dev token in `.env.local` as `VITE_DEV_TOKEN` (`python -m backend.app.dev_auth token dev-margaret`).

## Structure

```
src/
  api/          the only place screens get data from (mock or real)
  mocks/        fictional demo data
  data/         exercise registry: add an exercise here, not in screens
  lib/pose.js   MediaPipe capture + payload_version "1" contract, copied from a2/demo/frontend
  components/   AppShell (header + nav), RouteLine, Pictogram, Icons, Button
  pages/        Today (built), Session / Progress / Help (placeholders)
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
