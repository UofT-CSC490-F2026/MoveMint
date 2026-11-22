// The one place screens get data from. Each function is either mocked (the backend has no
// endpoint yet) or real (calls /api). Swap a function to real when its endpoint exists.
import { TODAY_STATES } from "../mocks/today.js";

const USE_MOCKS = import.meta.env.VITE_USE_MOCKS !== "false";
const MOCK_DELAY_MS = 300;

// The signed-in user's Cognito access token. The sign-in screens (not built yet) will store it under
// this key; until then, VITE_DEV_TOKEN in .env.local stands in (python -m backend.app.dev_auth token dev-margaret).
const TOKEN_KEY = "movemint.accessToken";

function authHeaders() {
  let token = null;
  try {
    token = sessionStorage.getItem(TOKEN_KEY);
  } catch {
    // storage unavailable
  }
  token ??= import.meta.env.VITE_DEV_TOKEN || null;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Mock store for today's plan. It lives in sessionStorage, so finishing an exercise shows on Today and
// survives a reload, but a new browser tab starts fresh. ?state=<name> on Today resets it to a preset.
const STORE_KEY = "movemint.mock.today";
let memory = null;

function readStore() {
  if (memory) return memory;
  try {
    const saved = sessionStorage.getItem(STORE_KEY);
    if (saved) memory = JSON.parse(saved);
  } catch {
    // storage unavailable: keep it in memory only
  }
  memory ??= structuredClone(TODAY_STATES.inProgress);
  return memory;
}

function writeStore(data) {
  memory = data;
  try {
    sessionStorage.setItem(STORE_KEY, JSON.stringify(data));
  } catch {
    // storage unavailable: keep it in memory only
  }
}

/** The first stop not done is "next"; the rest are "later". */
function restatus(plan) {
  let nextGiven = false;
  return plan.map((item) => {
    if (item.status === "done") return item;
    if (nextGiven) return { ...item, status: "later" };
    nextGiven = true;
    return { ...item, status: "next" };
  });
}

/** Today's plan for the signed-in patient. Mocked: no plans endpoint exists yet. */
export async function getToday() {
  await wait(MOCK_DELAY_MS);
  const requested = new URLSearchParams(window.location.search).get("state");
  if (requested === "error") throw new Error("Mock network error");
  if (TODAY_STATES[requested]) writeStore(structuredClone(TODAY_STATES[requested]));
  return structuredClone(readStore());
}

/**
 * Save one finished exercise (tap-to-count or camera) and mark its stop done.
 * Mocked: there is no plans or adherence endpoint yet. Camera sessions also upload landmarks
 * with uploadSession().
 */
export async function saveExerciseResult(result) {
  await wait(MOCK_DELAY_MS);
  const data = structuredClone(readStore());
  const item = data.plan[result.planIndex];
  if (item && item.exerciseId === result.exerciseId) {
    item.status = "done";
    item.result = result;
  }
  data.plan = restatus(data.plan);
  writeStore(data);
  return structuredClone(data);
}

/** Tell the care team the patient stopped because they felt unwell. Mocked: no alerts endpoint yet. */
export async function reportUnwell(report) {
  await wait(MOCK_DELAY_MS);
  const data = structuredClone(readStore());
  data.unwellReports = [...(data.unwellReports ?? []), { ...report, reportedAt: new Date().toISOString() }];
  writeStore(data);
}

/**
 * Upload one recorded session (payload_version "1", built by pose.js).
 * Real endpoint: POST /api/sessions on the FastAPI backend (backend/). Needs a signed-in patient;
 * the server sets participant_id from the account, whatever the payload says.
 */
export async function uploadSession(payload) {
  if (USE_MOCKS) {
    await wait(MOCK_DELAY_MS);
    return { session_id: payload.session_id, reps: [], calibration: { calibration_status: "ok" } };
  }
  const response = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error ?? `Upload failed (${response.status})`);
  return body;
}
