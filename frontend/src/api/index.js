// The one place screens get data from. Each function is either mocked (the backend has no
// endpoint yet) or real (calls /api). Swap a function to real when its endpoint exists.
import { MOCK_CODES } from "../mocks/accounts.js";
import { loadMockAccounts, saveMockAccounts, subFromMockToken } from "../mocks/accountStore.js";
import { MOCK_CODES_FOR_CLINICIAN, MOCK_PATIENTS, mockPatientDetail } from "../mocks/clinician.js";
import { mockProgress } from "../mocks/progress.js";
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
  return { ...structuredClone(MOCK_UNWELL_ANSWER), emergencyContact: readMockContact() };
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

// -------------------------------------------------------------------------------------------- time zone

/** This browser's IANA zone (e.g. "America/Vancouver"), or null if it can't tell. */
export function browserTimeZone() {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return typeof zone === "string" && zone.includes("/") ? zone : null;
  } catch {
    return null;
  }
}

const TZ_KEY = "movemint.mock.timezone";

function readMockTimeZone() {
  try {
    return sessionStorage.getItem(TZ_KEY) ?? "America/Toronto";
  } catch {
    return "America/Toronto";
  }
}

/** The zone the patient's days follow. Real: from GET /api/today. */
export async function getTimeZone() {
  if (!USE_MOCKS) return (await request("/api/today")).timezone;
  await wait(MOCK_DELAY_MS);
  return readMockTimeZone();
}

/** Change it. Resolves to the saved zone. Real: PUT /api/me/timezone. */
export async function setTimeZone(timezone) {
  if (!USE_MOCKS) return (await request("/api/me/timezone", { method: "PUT", body: { timezone } })).timezone;
  await wait(MOCK_DELAY_MS);
  try {
    sessionStorage.setItem(TZ_KEY, timezone);
  } catch {
    // memory only
  }
  return timezone;
}

// --------------------------------------------------------------------------------- emergency contact

const CONTACT_KEY = "movemint.mock.contact";

function readMockContact() {
  try {
    const saved = sessionStorage.getItem(CONTACT_KEY);
    if (saved !== null) return JSON.parse(saved);
  } catch {
    // fall through to the default
  }
  return structuredClone(MOCK_UNWELL_ANSWER.emergencyContact);
}

function writeMockContact(contact) {
  try {
    sessionStorage.setItem(CONTACT_KEY, JSON.stringify(contact));
  } catch {
    // memory only for this call
  }
}

/** The patient's emergency contact { name, phone, relationship } or null. Real: GET /api/me/emergency-contact. */
export async function getEmergencyContact() {
  if (!USE_MOCKS) return request("/api/me/emergency-contact");
  await wait(MOCK_DELAY_MS);
  return readMockContact();
}

/** Save { name, phone, relationship? }. Resolves to the saved contact. Real: PUT /api/me/emergency-contact. */
export async function saveEmergencyContact(contact) {
  if (!USE_MOCKS) return request("/api/me/emergency-contact", { method: "PUT", body: contact });
  await wait(MOCK_DELAY_MS);
  const saved = { name: contact.name.trim(), phone: contact.phone.trim(), relationship: contact.relationship?.trim() || null };
  writeMockContact(saved);
  return saved;
}

/** Remove the emergency contact. Real: DELETE /api/me/emergency-contact. */
export async function removeEmergencyContact() {
  if (!USE_MOCKS) return request("/api/me/emergency-contact", { method: "DELETE" });
  await wait(MOCK_DELAY_MS);
  writeMockContact(null);
  return null;
}

// ---------------------------------------------------------------------------------------------- progress

/**
 * Planned vs done for each of the last `days` days (oldest first), totals, and a summary per exercise.
 * Real: GET /api/me/progress?days=N.
 */
export async function getProgress(days = 28) {
  if (!USE_MOCKS) return request(`/api/me/progress?days=${days}`);
  await wait(MOCK_DELAY_MS);
  return mockProgress(days);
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

/**
 * Finish a new patient's sign-up with their care team's code. Sends this browser's time zone so "today"
 * is their day; if the server doesn't know that zone, it signs up without it (Toronto) rather than fail.
 * Real: POST /api/patients.
 */
export async function signUpPatient({ referralCode, firstName }) {
  const body = { referral_code: referralCode, first_name: firstName };
  if (!USE_MOCKS) {
    const timezone = browserTimeZone();
    if (!timezone) return request("/api/patients", { method: "POST", body });
    try {
      return await request("/api/patients", { method: "POST", body: { ...body, timezone } });
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) return request("/api/patients", { method: "POST", body });
      throw error;
    }
  }
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) throw new ApiError(409, "already_registered", "This account is already set up.");
  const status = MOCK_CODES[referralCode.replace(/[\s-]/g, "").toUpperCase()] ?? "invalid_code";
  if (status !== "ok") throw new ApiError(400, status, CODE_ERRORS[status]);
  const profile = { id: crypto.randomUUID(), role: "patient", first_name: firstName.trim() };
  data.profiles[sub] = profile;
  saveMockAccounts(data);
  return profile;
}

// ----------------------------------------------------------------------------------------- clinician

const CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";
const MOCK_CLINIC_KEY = "movemint.mock.clinic";

function readClinic() {
  try {
    const saved = sessionStorage.getItem(MOCK_CLINIC_KEY);
    if (saved) return JSON.parse(saved);
  } catch {
    // fall through
  }
  return { codes: structuredClone(MOCK_CODES_FOR_CLINICIAN), plans: {}, acks: {}, notes: {}, history: {} };
}

function writeClinic(data) {
  try {
    sessionStorage.setItem(MOCK_CLINIC_KEY, JSON.stringify(data));
  } catch {
    // memory only
  }
}

// Mock acknowledgements: the fictional unwell reports, with any acknowledged in this tab marked.
const MOCK_CLINICIAN = { id: "00000000-0000-4000-8000-000000000002", firstName: "Lee" };

function withAcks(detail, acks) {
  detail.unwellReports = detail.unwellReports.map((r) => ({ ...r, ...(acks?.[`${detail.patient.id}:${r.id}`] ?? {}) }));
  detail.unacknowledgedUnwell = detail.unwellReports.filter((r) => !r.acknowledgedAt).length;
  if (!detail.unacknowledgedUnwell) detail.reasons = detail.reasons.filter((r) => r !== "unwell");
  return detail;
}

/** Own patients, most urgent first: { asOf, windowDays, patients: [...] }. Real: GET /api/patients. */
export async function listPatients() {
  if (!USE_MOCKS) return request("/api/patients");
  await wait(MOCK_DELAY_MS);
  const { acks } = readClinic();
  const patients = structuredClone(MOCK_PATIENTS).map((p) => {
    const { unacknowledgedUnwell, reasons } = withAcks(mockPatientDetail(p.id), acks);
    return { ...p, unacknowledgedUnwell, reasons };
  });
  return { asOf: new Date().toISOString(), windowDays: 7, patients };
}

/**
 * Mark one unwell report as seen. Resolves to { report, unacknowledgedUnwell }; repeating it keeps the first
 * acknowledgement. Real: POST /api/patients/{id}/unwell-reports/{reportId}/acknowledge.
 */
export async function acknowledgeUnwellReport(patientId, reportId) {
  const path = `/api/patients/${encodeURIComponent(patientId)}/unwell-reports/${encodeURIComponent(reportId)}/acknowledge`;
  if (!USE_MOCKS) return request(path, { method: "POST" });
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  const key = `${patientId}:${reportId}`;
  data.acks ??= {};
  data.acks[key] ??= { acknowledgedAt: new Date().toISOString(), acknowledgedBy: MOCK_CLINICIAN };
  writeClinic(data);
  const detail = withAcks(mockPatientDetail(patientId), data.acks);
  const report = detail.unwellReports.find((r) => String(r.id) === String(reportId));
  if (!report) throw new ApiError(404, "not_found", "No such report.");
  return { report, unacknowledgedUnwell: detail.unacknowledgedUnwell };
}

/** One patient: plan, progress, recent results, unwell reports. Real: GET /api/patients/{id}?days=N. */
export async function getPatientDetail(id, days = 28) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(id)}?days=${days}`);
  await wait(MOCK_DELAY_MS);
  const detail = mockPatientDetail(id, days);
  if (!detail) throw new ApiError(404, "not_found", "No such patient.");
  const clinic = readClinic();
  withAcks(detail, clinic.acks);
  detail.notes = [...(clinic.notes?.[id] ?? []), ...detail.notes];
  detail.planHistory = [...(clinic.history?.[id] ?? []), ...detail.planHistory];
  const saved = clinic.plans[id];
  if (saved && saved.startDate <= detail.plan.today) detail.plan.current = saved.items;
  else if (saved) detail.plan.upcoming = saved.items;
  return detail;
}

/**
 * Set the plan from startDate on: { items: [{ exerciseId, target: { reps } | { seconds }, minutes }], startDate? }.
 * Real: PUT /api/patients/{id}/plan.
 */
export async function savePlan(id, plan) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(id)}/plan`, { method: "PUT", body: plan });
  await wait(MOCK_DELAY_MS);
  const startDate = plan.startDate ?? new Date().toISOString().slice(0, 10);
  const items = plan.items.map((item, position) => ({ id: position + 100, ...item, position, startDate, endDate: null }));
  const data = readClinic();
  data.plans[id] = { startDate, items };
  data.history ??= {};
  data.history[id] = [{ id: Date.now(), startDate, items: plan.items, createdAt: new Date().toISOString(), author: MOCK_CLINICIAN },
    ...(data.history[id] ?? [])];
  writeClinic(data);
  return { startDate, items };
}

/**
 * Add a note on a patient (1–2000 characters). Notes can't be edited or deleted. Resolves to the note
 * { id, body, createdAt, author }. Real: POST /api/patients/{id}/notes.
 */
export async function addNote(patientId, body) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(patientId)}/notes`, { method: "POST", body: { body } });
  await wait(MOCK_DELAY_MS);
  const note = { id: Date.now(), body: body.trim(), createdAt: new Date().toISOString(), author: MOCK_CLINICIAN };
  const data = readClinic();
  data.notes ??= {};
  data.notes[patientId] = [note, ...(data.notes[patientId] ?? [])];
  writeClinic(data);
  return note;
}

/** The clinician's referral codes, newest first. Real: GET /api/referral-codes. */
export async function listReferralCodes() {
  if (!USE_MOCKS) return request("/api/referral-codes");
  await wait(MOCK_DELAY_MS);
  return readClinic().codes;
}

/** A new code that works for daysValid days (1–90). Real: POST /api/referral-codes. */
export async function createReferralCode(daysValid = 14) {
  if (!USE_MOCKS) return request("/api/referral-codes", { method: "POST", body: { days_valid: daysValid } });
  await wait(MOCK_DELAY_MS);
  const code = Array.from(crypto.getRandomValues(new Uint32Array(8)), (n) => CODE_ALPHABET[n % CODE_ALPHABET.length]).join("");
  const now = new Date();
  const entry = { code, status: "active", created_at: now.toISOString(),
    expires_at: new Date(now.getTime() + daysValid * 864e5).toISOString(), redeemed_at: null, patient: null };
  const data = readClinic();
  data.codes = [entry, ...data.codes];
  writeClinic(data);
  return entry;
}

/** Stop an unused code from working. Real: POST /api/referral-codes/{code}/expire. */
export async function expireReferralCode(code) {
  if (!USE_MOCKS) return request(`/api/referral-codes/${encodeURIComponent(code)}/expire`, { method: "POST" });
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  const entry = data.codes.find((c) => c.code === code);
  if (!entry) throw new ApiError(404, "not_found", "No such code.");
  if (entry.status === "redeemed") throw new ApiError(409, "code_used", "This code was already used, so it can't be expired.");
  entry.status = "expired";
  entry.expires_at = new Date().toISOString();
  writeClinic(data);
  return entry;
}
