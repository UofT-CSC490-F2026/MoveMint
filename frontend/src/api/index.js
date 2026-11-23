// The one place screens get data from. Each function is either mocked (the backend has no
// endpoint yet) or real (calls /api). Swap a function to real when its endpoint exists.
import { MOCK_CODES } from "../mocks/accounts.js";
import { loadMockAccounts, saveMockAccounts, subFromMockToken } from "../mocks/accountStore.js";
import { MOCK_UNWELL_ANSWER, TODAY_STATES } from "../mocks/today.js";
import { getAccessToken } from "../auth/tokens.js";

const USE_MOCKS = import.meta.env.VITE_USE_MOCKS !== "false";
const MOCK_DELAY_MS = 300;

/** An /api error: status, the backend's code (e.g. "expired", "invalid_code") and its plain message. */
export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

// The auth layer listens for "your sign-in has ended" from any call (401).
let onSignedOut = () => {};
export function setSignedOutHandler(handler) {
  onSignedOut = handler;
}

async function request(path, { method = "GET", body } = {}) {
  const token = await getAccessToken();
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body === undefined ? undefined : typeof body === "string" ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network", "We couldn't reach MoveMint. Check that your internet is on, then try again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new ApiError(response.status, data.code ?? null, data.error ?? `Request failed (${response.status})`);
    if (response.status === 401) onSignedOut(error);
    throw error;
  }
  return data;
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

/**
 * Today's plan for the signed-in patient: { date, patient: { firstName }, plan: [{ id, exerciseId, target,
 * minutes, status: "done" | "next" | "later", result? }] }. Real: GET /api/today (the patient's own day).
 */
export async function getToday() {
  if (!USE_MOCKS) return request("/api/today");
  await wait(MOCK_DELAY_MS);
  const requested = new URLSearchParams(window.location.search).get("state");
  if (requested === "error") throw new Error("Mock network error");
  if (TODAY_STATES[requested]) writeStore(structuredClone(TODAY_STATES[requested]));
  return structuredClone(readStore());
}

/**
 * Save one finished exercise (tap-to-count or camera) and mark its stop done. Send planItemId (from
 * getToday) when known, else planIndex. Resolves to today's updated plan. Real: POST /api/results.
 * Camera sessions also upload landmarks with uploadSession().
 */
export async function saveExerciseResult(result) {
  if (!USE_MOCKS) return request("/api/results", { method: "POST", body: result });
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

/**
 * Record that the patient stopped because they felt unwell. Real: POST /api/alerts/unwell, which always
 * saves it. Resolves to { alertSent, careTeam: { clinicianFirstName } | null, emergencyContact | null }.
 * alertSent is false for now: the report is saved for the care team, but nobody is notified yet.
 */
export async function reportUnwell(report) {
  if (!USE_MOCKS) return request("/api/alerts/unwell", { method: "POST", body: report });
  await wait(MOCK_DELAY_MS);
  const data = structuredClone(readStore());
  data.unwellReports = [...(data.unwellReports ?? []), { ...report, reportedAt: new Date().toISOString() }];
  writeStore(data);
  return structuredClone(MOCK_UNWELL_ANSWER);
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
  return request("/api/sessions", { method: "POST", body: JSON.stringify(payload) });
}

// ------------------------------------------------------------------------------------------ accounts

async function mockSignedInProfile() {
  await wait(MOCK_DELAY_MS);
  const sub = subFromMockToken(await getAccessToken());
  if (!sub) throw new ApiError(401, "signed_out", "Please sign in.");
  return { sub, data: loadMockAccounts() };
}

/** The signed-in person: { id, role: "patient" | "clinician", first_name }. Real: GET /api/me. */
export async function getMe() {
  if (!USE_MOCKS) return request("/api/me");
  const { sub, data } = await mockSignedInProfile();
  const profile = data.profiles[sub];
  if (!profile) {
    throw new ApiError(403, "not_registered", "Your account isn't set up yet. Enter the code from your care team.");
  }
  return profile;
}

const CODE_ERRORS = {
  invalid_code: "That code didn't work. Check it with your care team.",
  code_used: "This code has already been used. Ask your care team for a new one.",
  code_expired: "This code has expired. Ask your care team for a new one.",
};

/** Finish a new patient's sign-up with their care team's code. Real: POST /api/patients. */
export async function signUpPatient({ referralCode, firstName }) {
  const body = { referral_code: referralCode, first_name: firstName };
  if (!USE_MOCKS) return request("/api/patients", { method: "POST", body });
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) throw new ApiError(409, "already_registered", "This account is already set up.");
  const status = MOCK_CODES[referralCode.replace(/[\s-]/g, "").toUpperCase()] ?? "invalid_code";
  if (status !== "ok") throw new ApiError(400, status, CODE_ERRORS[status]);
  const profile = { id: crypto.randomUUID(), role: "patient", first_name: firstName.trim() };
  data.profiles[sub] = profile;
  saveMockAccounts(data);
  return profile;
}
