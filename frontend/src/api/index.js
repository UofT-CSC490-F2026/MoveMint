// The one place screens get data from. Each function is either mocked (the backend has no
// endpoint yet) or real (calls /api). Swap a function to real when its endpoint exists.
import { MOCK_CODES, MOCK_INVITES } from "@/mocks/accounts.js";
import { loadMockAccounts, saveMockAccounts, subFromMockToken } from "@/mocks/accountStore.js";
import { BASELINE_REPS, BIRTH_YEARS, CAMERA_EXERCISES, MOCK_ALL_DONE_TODAY, MOCK_CODES_FOR_CLINICIAN, MOCK_PATIENTS, MOCK_REMINDERS, mockExerciseTrends, mockPatientDetail,
  mockStartingBaselines } from "@/mocks/clinician.js";
import { LEE_ID, MOCK_CLINIC, mockTeam } from "@/mocks/clinic.js";
import { mockProgress } from "@/mocks/progress.js";
import { MOCK_UNWELL_ANSWER, TODAY_STATES } from "@/mocks/today.js";
import { getAccessToken, getIdToken, signedInEmail } from "@/auth/tokens.js";
import { withDefaults } from "@/lib/prescription.js";
import { readFeedbackStream } from "@/lib/feedbackStream.js";
import { createCoachingTransport } from "@/lib/coachingTransport.js";
import { getExercise } from "@/data/exercises.js";
import { USE_MOCKS } from "@/config.js";

const coachingTransport = createCoachingTransport();

const MOCK_DELAY_MS = 300;

/**
 * An /api error: status, the backend's code (e.g. "expired", "invalid_code") and its plain message.
 * details: any other fields the backend sent to help fix the request, e.g. { patientIds } (ids only).
 */
export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

// The auth layer listens for "your sign-in has ended" from any call (401).
let onSignedOut = () => {};
export function setSignedOutHandler(handler) {
  onSignedOut = handler;
}

const isBytes = (body) => body instanceof Uint8Array || body instanceof ArrayBuffer || body instanceof Blob;

/**
 * Every call to /api goes through here: the sign-in token, the body, and one way of reporting problems.
 * Resolves to the Response when it's ok (JSON, a stream or a file). Otherwise throws an ApiError: status 0
 * "network" when MoveMint can't be reached, or the backend's status, code and message. A cancel (signal)
 * is passed on as the AbortError it is. A 401 ends the sign-in, unless signOutOn401 is false.
 */
async function rawRequest(path, { method = "GET", body, headers = {}, signal, signOutOn401 = true,
  fallbackMessage = null } = {}) {
  const token = await getAccessToken();
  signal?.throwIfAborted();
  let response;
  try {
    response = await fetch(path, {
      signal,
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...headers,
      },
      body: body === undefined ? undefined : typeof body === "string" || isBytes(body) ? body : JSON.stringify(body),
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error; // cancelled by the caller, not a network problem
    throw new ApiError(0, "network", "We couldn't reach MoveMint. Check that your internet is on, then try again.");
  }
  if (!response.ok) {
    const { error: message, code, ...details } = await response.json().catch(() => ({}));
    const error = new ApiError(response.status, code ?? null,
      message ?? fallbackMessage ?? `Request failed (${response.status})`, details);
    if (response.status === 401 && signOutOn401) onSignedOut(error);
    throw error;
  }
  return response;
}

/** A JSON call to /api: the answer's body ({} when it has none). See rawRequest for errors. */
async function request(path, options) {
  const response = await rawRequest(path, options);
  return response.json().catch(() => ({}));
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
    if (item.status === "done" || item.status === "locked") return item;
    if (nextGiven) return { ...item, status: "later" };
    nextGiven = true;
    return { ...item, status: "next" };
  });
}

/**
 * Today's plan for the signed-in patient: { date, patient: { firstName }, plan: [{ id, exerciseId, target,
 * sets, side, position, load, restSeconds, daysOfWeek, minutes, status: "done" | "next" | "later" | "locked",
 * result? }] }: only the exercises scheduled that day, each with its prescription (lib/prescription.js). Real: GET /api/today (the patient's
 * own day). "locked": their care team hasn't introduced it in clinic yet, so it can't be done at home
 * (saving it is refused with code "needs_baseline"). ?state=someLocked or newPatient previews it; ?state=withSets
 * previews sets and a chosen side; ?state=planChanged an exercise on another day and "Your plan has changed".
 */
export async function getToday({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/today", { signal });
  await wait(MOCK_DELAY_MS);
  const requested = new URLSearchParams(window.location.search).get("state");
  if (requested === "error") throw new Error("Mock network error");
  if (TODAY_STATES[requested]) writeStore(structuredClone(TODAY_STATES[requested]));
  return todayView(readStore());
}

const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

/** Indexes (in the stored plan) of the items scheduled today: no days chosen, or today among them. */
function scheduledToday(plan) {
  const today = WEEKDAYS[(new Date().getDay() + 6) % 7];
  return plan.map((item, index) => (!item.daysOfWeek?.length || item.daysOfWeek.includes(today) ? index : -1))
    .filter((index) => index >= 0);
}

/** Like GET /api/today: only today's exercises, the first not done "next". */
function todayView(data) {
  const plan = scheduledToday(data.plan).map((index) => data.plan[index]);
  return structuredClone({ planChange: null, ...data, plan: restatus(plan) });
}

/**
 * Save one finished exercise (tap-to-count or camera) and mark its stop done. Send planItemId (from
 * getToday) when known, else planIndex. Resolves to today's updated plan. Real: POST /api/results.
 * sets: [{ set, sides: [{ side, reps, seconds }] }] set by set, and sides: each side's total over the sets.
 * Camera sessions also upload landmarks with uploadSession(), and their result carries recordingId (the
 * recording's session_id), sessionId once the upload has gone through, and liveSummary: { version,
 * recordingId, calibrationMs, liveReps, reps: [{ rep, atMs, durationMs }], feedback: [{ atMs, text, tone }] }.
 */
export async function saveExerciseResult(result) {
  if (!USE_MOCKS) return request("/api/results", { method: "POST", body: result });
  await wait(MOCK_DELAY_MS);
  const data = structuredClone(readStore());
  // planIndex is the place in today's list (as getToday showed it), not in the whole plan.
  const item = data.plan[scheduledToday(data.plan)[result.planIndex]];
  if (item?.status === "locked") {
    throw new ApiError(403, "needs_baseline", "Your care team will show you this exercise first.");
  }
  if (item && item.exerciseId === result.exerciseId) {
    item.status = "done";
    item.result = result;
  }
  writeStore(data);
  return todayView(data);
}

/**
 * Record that the patient stopped because they felt unwell. Real: POST /api/alerts/unwell, which always
 * saves it. Resolves to { alertSent, careTeam: { clinicianFirstName } | null, emergencyContact | null }.
 * alertSent is false for now: the report is saved for the care team, but nobody is notified yet.
 */
export async function reportFall(report) {
  if (!USE_MOCKS) return request("/api/alerts/fall", { method: "POST", body: report, signal: AbortSignal.timeout(15000) });
  await wait(MOCK_DELAY_MS);
  const data = structuredClone(readStore());
  data.unwellReports = data.unwellReports ?? [];
  if (!data.unwellReports.some((r) => r.eventId === report.eventId)) {
    data.unwellReports.push({ ...report, kind: "suspected_fall", reportedAt: new Date().toISOString() });
    writeStore(data);
  }
  // Demo mode never claims a real notification was delivered.
  return { alerts: [{ to: "clinician", status: "not_sent" }], emergencyContact: readMockContact(), alertSent: false };
}

export async function reportUnwell(report) {
  if (!USE_MOCKS) return request("/api/alerts/unwell", { method: "POST", body: report });
  await wait(MOCK_DELAY_MS);
  const data = structuredClone(readStore());
  data.unwellReports = [...(data.unwellReports ?? []), { ...report, reportedAt: new Date().toISOString() }];
  writeStore(data);
  // Like the backend with NOTIFY_MODE=aws and NOTIFY_SMS=off: the clinician is emailed; the contact is emailed
  // if agreed to.
  const emergencyContact = readMockContact();
  const sentAt = new Date().toISOString();
  const alerts = [{ to: "clinician", channel: "email", status: "sent", sentAt, error: null }];
  if (emergencyContact?.notifyWhenUnwell) {
    alerts.push(emergencyContact.email
      ? { to: "emergency_contact", channel: "email", status: "sent", sentAt, error: null }
      : { to: "emergency_contact", channel: "email", status: "skipped", sentAt: null,
        error: "The emergency contact has no email address." });
  }
  return { ...structuredClone(MOCK_UNWELL_ANSWER), alertSent: true, alerts, emergencyContact };
}

/**
 * A recording as a request body: gzipped JSON when the browser can compress (about 5 MB a minute
 * shrinks several times, under Lambda's 6 MB request limit), else plain JSON. The backend unpacks
 * Content-Encoding: gzip on the session uploads.
 */
export async function recordingBody(payload) {
  const json = JSON.stringify(payload);
  if (typeof CompressionStream !== "function") return { body: json, headers: {} };
  try {
    const stream = new Response(json).body.pipeThrough(new CompressionStream("gzip"));
    const body = new Uint8Array(await new Response(stream).arrayBuffer());
    return { body, headers: { "Content-Encoding": "gzip" } };
  } catch {
    return { body: json, headers: {} };
  }
}

/**
 * Upload one recorded session (payload_version "1", built by pose.js), gzipped (recordingBody).
 * Real endpoint: POST /api/sessions on the FastAPI backend (backend/). Needs a signed-in patient;
 * the server sets participant_id from the account, whatever the payload says.
 */
export async function uploadSession(payload) {
  if (USE_MOCKS) {
    await wait(MOCK_DELAY_MS);
    return { session_id: payload.session_id, reps: [], calibration: { calibration_status: "ok" } };
  }
  return request("/api/sessions", { method: "POST", ...(await recordingBody(payload)) });
}

export async function prepareCoaching(exerciseId) {
  if (USE_MOCKS) return;
  return request("/api/coaching/prepare", { method: "POST",
    body: JSON.stringify({ exercise_id: exerciseId, camera_view: getExercise(exerciseId)?.camera?.view ?? "front" }) });
}

export async function streamCoaching(payload, { signal, onEvent }) {
  if (USE_MOCKS) return; // mock screens never send poses or invent clinical feedback
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const recording = await recordingBody(coachingTransport.payload(payload));
    let response;
    try {
      response = await rawRequest("/api/coaching", { method: "POST", signal, ...recording,
        fallbackMessage: "Coaching is unavailable." });
    } catch (error) {
      // The server forgot this session's earlier frames (a restart): send them all again, once.
      if (attempt === 0 && error instanceof ApiError && error.status === 409 && error.code === "coaching_context_expired") {
        coachingTransport.reset(payload.session_id);
        continue;
      }
      throw error;
    }
    await readFeedbackStream(response, (event) => {
      coachingTransport.acknowledge(payload, event);
      onEvent(event);
    });
    return;
  }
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

/** Patients: the zone their days follow. Clinicians: the zone their alert emails use. Real: GET /api/me/timezone. */
export async function getTimeZone() {
  if (!USE_MOCKS) return (await request("/api/me/timezone")).timezone;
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

/** The patient's emergency contact { name, phone, relationship, email, notifyWhenUnwell } or null. Real: GET /api/me/emergency-contact. */
export async function getEmergencyContact({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/me/emergency-contact", { signal });
  await wait(MOCK_DELAY_MS);
  return readMockContact();
}

/**
 * Save { name, phone, relationship?, email?, notifyWhenUnwell? }. notifyWhenUnwell: the patient agrees their
 * contact is told (by email; by text only when texts are on) when they say they feel unwell. Resolves to the
 * saved contact. Real: PUT /api/me/emergency-contact. ApiError invalid_email, or contact_email_needed when
 * they agree but the contact has no email (and texts are off).
 */
export async function saveEmergencyContact(contact) {
  if (!USE_MOCKS) return request("/api/me/emergency-contact", { method: "PUT", body: contact });
  await wait(MOCK_DELAY_MS);
  const saved = { name: contact.name.trim(), phone: contact.phone.trim(), relationship: contact.relationship?.trim() || null,
    email: contact.email?.trim() || null,
    notifyWhenUnwell: contact.notifyWhenUnwell ?? readMockContact()?.notifyWhenUnwell ?? false };
  if (saved.notifyWhenUnwell && !saved.email) {
    throw new ApiError(422, "contact_email_needed", `Add an email address for ${saved.name} so we can tell them, or turn this off.`);
  }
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
export async function getProgress(days = 28, { signal } = {}) {
  if (!USE_MOCKS) return request(`/api/me/progress?days=${days}`, { signal });
  await wait(MOCK_DELAY_MS);
  return mockProgress(days);
}

// ------------------------------------------------------------------------------------------ accounts

async function mockSignedInProfile() {
  await wait(MOCK_DELAY_MS);
  const sub = subFromMockToken(await getAccessToken());
  if (!sub) {
    const error = new ApiError(401, "signed_out", "Please sign in.");
    onSignedOut(error); // as request() does, so mock and real sign-outs behave the same
    throw error;
  }
  return { sub, data: loadMockAccounts() };
}

/** Change the name MoveMint calls them (patients and clinicians). Resolves like getMe(). Real: PUT /api/me/name. */
export async function setMyName(firstName) {
  if (!USE_MOCKS) return request("/api/me/name", { method: "PUT", body: { firstName } });
  const { sub, data } = await mockSignedInProfile();
  data.profiles[sub] = { ...data.profiles[sub], first_name: firstName.trim().replace(/\s+/g, " ") };
  saveMockAccounts(data);
  return data.profiles[sub];
}

/** The signed-in person: { id, role: "patient" | "clinician", first_name, smsEnabled }. Real: GET /api/me. */
export async function getMe() {
  if (!USE_MOCKS) return request("/api/me");
  const { sub, data } = await mockSignedInProfile();
  const profile = data.profiles[sub];
  if (!profile) {
    throw new ApiError(403, "not_registered", "Your account isn't set up yet. Enter the code from your care team.");
  }
  return { ...profile, smsEnabled: false }; // like a deploy with NOTIFY_SMS=off
}

const CODE_ERRORS = {
  invalid_code: "That code didn't work. Check it with your care team.",
  code_used: "This code has already been used. Ask your care team for a new one.",
  code_expired: "This code has expired. Ask your care team for a new one.",
};

const maskEmail = (email) => `${email.slice(0, 1)}•••@${email.split("@")[1]}`;

/** Mock: what the invite behind a code says, or null when the code isn't an invite. */
function mockInvite(code) {
  const key = code.replace(/[\s-]/g, "").toUpperCase();
  if (MOCK_INVITES[key]) return { status: "active", ...MOCK_INVITES[key] };
  const made = readClinic().codes.find((c) => c.code === key && c.invite);
  if (!made) return null;
  return { status: made.status === "redeemed" ? "used" : made.status, firstName: made.invite.first_name,
    email: made.invite.email, clinician: "Lee" };
}

/** Mock: the same checks as the backend's redeemable_code, for an invite. */
function mockCheckInvite(code) {
  const invite = mockInvite(code);
  if (!invite) return;
  if (invite.status === "used") throw new ApiError(400, "code_used", CODE_ERRORS.code_used);
  if (invite.status === "expired") throw new ApiError(400, "code_expired", CODE_ERRORS.code_expired);
  if (invite.email && invite.email !== signedInEmail()) {
    throw new ApiError(403, "invite_wrong_email",
      `This invitation was sent to ${maskEmail(invite.email)}. Use that email, or ask your care team for a new one.`);
  }
}

/** The ID token goes along only when there is one (Cognito): the backend checks an invite's email with it. */
async function idTokenHeader() {
  const idToken = await getIdToken();
  return idToken ? { "X-Id-Token": idToken } : {};
}

/**
 * What an emailed invite says, before signing in: { status: "active" | "used" | "expired", firstName,
 * clinician } (names only while active). ApiError invalid_code when there's no such code. Opening the
 * invite never uses it up. Real: POST /api/invites/lookup (a POST, so the code isn't in any address).
 */
export async function lookupInvite(code) {
  if (!USE_MOCKS) {
    const data = await request("/api/invites/lookup", { method: "POST", body: { code } });
    return { status: data.status, firstName: data.first_name, clinician: data.clinician };
  }
  await wait(MOCK_DELAY_MS);
  const invite = mockInvite(code);
  if (invite) {
    const active = invite.status === "active";
    return { status: invite.status, firstName: active ? invite.firstName : null, clinician: active ? invite.clinician : null };
  }
  const status = { ok: "active", code_used: "used", code_expired: "expired" }[MOCK_CODES[code.toUpperCase()]];
  if (!status) throw new ApiError(404, "invalid_code", CODE_ERRORS.invalid_code);
  return { status, firstName: null, clinician: null };
}

/**
 * A patient who already has an account joins the clinician behind this code (back after being discharged,
 * or moving to another clinician). birthYear only if they never gave it (ApiError birth_year_needed).
 * Resolves like getMe(). Real: POST /api/me/referral-code.
 */
export async function redeemReferralCode({ referralCode, birthYear }) {
  const body = { referral_code: referralCode, ...(birthYear ? { birth_year: birthYear } : {}) };
  if (!USE_MOCKS) return request("/api/me/referral-code", { method: "POST", body, headers: await idTokenHeader() });
  const { sub, data } = await mockSignedInProfile();
  if (!mockInvite(referralCode) && MOCK_CODES[referralCode] !== "ok") {
    throw new ApiError(400, MOCK_CODES[referralCode] ?? "invalid_code", CODE_ERRORS[MOCK_CODES[referralCode] ?? "invalid_code"]);
  }
  mockCheckInvite(referralCode);
  if (!birthYear && readMockBirthYear() === null) throw new ApiError(400, "birth_year_needed", "Type the year you were born.");
  if (birthYear && readMockBirthYear() === null) writeMockBirthYear(birthYear);
  return data.profiles[sub];
}

/**
 * Finish a new patient's sign-up with their care team's code, first name and year of birth (only the year:
 * clinicians see the age to within a year). Sends this browser's time zone so "today"
 * is their day; if the server doesn't know that zone, it signs up without it (Toronto) rather than fail.
 * Real: POST /api/patients.
 */
export async function signUpPatient({ referralCode, firstName, birthYear }) {
  const body = { referral_code: referralCode, first_name: firstName, birth_year: birthYear };
  if (!USE_MOCKS) {
    const headers = await idTokenHeader();
    const timezone = browserTimeZone();
    if (!timezone) return request("/api/patients", { method: "POST", body, headers });
    try {
      return await request("/api/patients", { method: "POST", body: { ...body, timezone }, headers });
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) return request("/api/patients", { method: "POST", body, headers });
      throw error;
    }
  }
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) throw new ApiError(409, "already_registered", "This account is already set up.");
  if (mockInvite(referralCode)) mockCheckInvite(referralCode);
  else {
    const status = MOCK_CODES[referralCode.replace(/[\s-]/g, "").toUpperCase()] ?? "invalid_code";
    if (status !== "ok") throw new ApiError(400, status, CODE_ERRORS[status]);
  }
  const age = new Date().getFullYear() - birthYear;
  if (!(age >= 18 && age <= 120)) {
    throw new ApiError(400, "invalid_birth_year", age < 18 ? "MoveMint is for adults. Check the year, or ask your care team."
      : "Check the year you were born. It looks like 1948.");
  }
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
  return { codes: structuredClone(MOCK_CODES_FOR_CLINICIAN), plans: {}, acks: {}, notes: {}, history: {}, baselines: {},
    baselineSessions: {} };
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

// Mock baselines: each patient's starting ones (mocks/clinician.js) plus any approved in this tab.
function mockCurrentBaselines(clinic, patientId) {
  return { ...mockStartingBaselines(patientId), ...(clinic.baselines?.[patientId] ?? {}) };
}

function mockOverview(clinic, detail) {
  const current = mockCurrentBaselines(clinic, detail.patient.id);
  const ids = [...new Set([...detail.plan.current, ...detail.plan.upcoming].map((i) => i.exerciseId))];
  const all = [...ids, ...Object.keys(current).filter((id) => !ids.includes(id)).sort()];
  return all.map((exerciseId) => ({ exerciseId, camera: CAMERA_EXERCISES.includes(exerciseId),
    status: current[exerciseId] ? "approved" : "needed", baseline: current[exerciseId] ?? null }));
}

/** Same as the backend: "needs_baseline" right after "unwell" when today's plan has an exercise not introduced. */
function withBaselineReason(detail, clinic) {
  const current = mockCurrentBaselines(clinic, detail.patient.id);
  const locked = new Set(detail.plan.current.map((i) => i.exerciseId).filter((id) => !current[id])).size;
  const others = detail.reasons.filter((r) => r !== "needs_baseline");
  const at = others[0] === "unwell" ? 1 : 0;
  detail.reasons = locked ? [...others.slice(0, at), "needs_baseline", ...others.slice(at)] : others;
  detail.exercisesNeedingBaseline = locked;
  detail.baselines = mockOverview(clinic, detail);
  return detail;
}

// Last week's adherence in mock mode, for the trend arrows (Ruth and Walter have no week to compare).
const MOCK_LAST_WEEK = { Margaret: 0.62, Harold: 0.71, Priya: 0.38, Joan: 1 };
function mockTrend(now, before) {
  if (now === null || now === undefined || before === null || before === undefined) return null;
  return now - before >= 0.1 ? "up" : now - before <= -0.1 ? "down" : "steady";
}

/**
 * Own patients, most urgent first: { asOf, windowDays, patients: [...] }. Each has previous7Days and a
 * trend ("up" / "down" / "steady" / null), and status (active / paused / discharged). Real: GET /api/patients.
 */
export async function listPatients({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/patients", { signal });
  await wait(MOCK_DELAY_MS);
  const clinic = readClinic();
  const patients = structuredClone(MOCK_PATIENTS)
    .filter((p) => !(clinic.transferred ?? []).includes(p.id))
    .map((p) => {
      const detail = withBaselineReason(withAcks(mockPatientDetail(p.id), clinic.acks), clinic);
      const status = clinic.statuses?.[p.id]?.status ?? "active";
      const previous = MOCK_LAST_WEEK[p.firstName] ?? null;
      const birthYear = clinic.birthYears?.[p.id] ?? BIRTH_YEARS[p.firstName] ?? null;
      return { ...p, birthYear, age: birthYear ? new Date().getFullYear() - birthYear : null,
        unacknowledgedUnwell: detail.unacknowledgedUnwell, status,
        reasons: status === "active" ? detail.reasons : detail.unacknowledgedUnwell ? ["unwell"] : [],
        exercisesNeedingBaseline: detail.exercisesNeedingBaseline,
        previous7Days: previous === null ? { planned: 0, done: 0, adherence: null } : { planned: 21, done: Math.round(previous * 21), adherence: previous },
        trend: mockTrend(p.last7Days.adherence, previous),
        myAccess: mockMyAccess(clinic, p.id), mainClinicianId: mockCareTeam(clinic, p.id).find((m) => m.isMain)?.clinicianId ?? null };
    });
  return { asOf: new Date().toISOString(), windowDays: 7, patients };
}

// Bulk reminders. Skip reasons, in the order they're listed: the ones a clinician might act on first.
const SKIP_ORDER = ["no_reminder", "paused", "discharged", "nothing_today", "reminded_today", "not_found"];
const localDay = () => new Date().toLocaleDateString("en-CA");

function mockAssess(clinic, patientIds) {
  const today = localDay();
  return [...new Set(patientIds)].map((id) => {
    const p = MOCK_PATIENTS.find((row) => row.id === id && !(clinic.transferred ?? []).includes(row.id));
    if (!p) return { id, firstName: null, reason: "not_found" };
    const status = clinic.statuses?.[id]?.status ?? "active";
    const channel = MOCK_REMINDERS[p.firstName];
    const base = { id, firstName: p.firstName };
    if (status !== "active") return { ...base, reason: status };
    if (!channel) return { ...base, reason: "no_reminder" };
    if (clinic.reminded?.[id] === today) return { ...base, reason: "reminded_today" };
    if (MOCK_ALL_DONE_TODAY.includes(p.firstName) || !p.last7Days.planned) return { ...base, reason: "nothing_today" };
    return { ...base, channel, exercises: 3, minutes: 7 };
  });
}

const skippedOnly = (entries) => entries.filter((e) => e.reason)
  .sort((a, b) => SKIP_ORDER.indexOf(a.reason) - SKIP_ORDER.indexOf(b.reason) || (a.firstName ?? "").localeCompare(b.firstName ?? ""));

/**
 * Who would get a reminder now, and who won't and why. Sends nothing. Resolves to
 * { asOf, notifyMode, willSend: [{ id, firstName, channel, exercises, minutes }], skipped: [{ id, firstName, reason }] };
 * reason is no_reminder | paused | discharged | nothing_today | reminded_today | not_found.
 * Real: POST /api/reminders/bulk/preview.
 */
export async function previewBulkReminders(patientIds) {
  if (!USE_MOCKS) return request("/api/reminders/bulk/preview", { method: "POST", body: { patientIds } });
  await wait(MOCK_DELAY_MS);
  const entries = mockAssess(readClinic(), patientIds);
  return { asOf: new Date().toISOString(), notifyMode: "mock", willSend: entries.filter((e) => !e.reason), skipped: skippedOnly(entries) };
}

/**
 * Send each chosen patient their daily reminder now (everyone is checked again first). Resolves to
 * { asOf, notifyMode, results: [{ id, firstName, channel, outcome: sent | failed | not_sent }], skipped, counts }.
 * Real: POST /api/reminders/bulk.
 */
export async function sendBulkReminders(patientIds) {
  if (!USE_MOCKS) return request("/api/reminders/bulk", { method: "POST", body: { patientIds } });
  await wait(MOCK_DELAY_MS);
  const clinic = readClinic();
  const entries = mockAssess(clinic, patientIds);
  const results = entries.filter((e) => !e.reason).map(({ id, firstName, channel }) => ({ id, firstName, channel, outcome: "sent" }));
  clinic.reminded = { ...(clinic.reminded ?? {}), ...Object.fromEntries(results.map((r) => [r.id, localDay()])) };
  writeClinic(clinic);
  const skipped = skippedOnly(entries);
  return { asOf: new Date().toISOString(), notifyMode: "mock", results, skipped,
    counts: { sent: results.length, failed: 0, not_sent: 0, skipped: skipped.length } };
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

/**
 * Each exercise over time, week by week (Monday first, oldest first, this week last; every week listed):
 * { from, to, timezone, weeks, exercises: [{ exerciseId, unit: "reps" | "seconds", perSide, weeks: [{ weekStart,
 * sessions, sets, total, perSet, bestSet, sides: { left, right } | null, loadKg }] }] }. A week with nothing
 * saved has sessions 0 and null values. Real: GET /api/patients/{id}/exercise-trends?weeks=N.
 */
export async function getExerciseTrends(id, weeks = 12, { signal } = {}) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(id)}/exercise-trends?weeks=${weeks}`, { signal });
  await wait(MOCK_DELAY_MS);
  const trends = mockExerciseTrends(id, weeks);
  if (!trends) throw new ApiError(404, "not_found", "No such patient.");
  return trends;
}

/** One patient: plan, progress, recent results, unwell reports. Real: GET /api/patients/{id}?days=N. */
export async function getPatientDetail(id, days = 28, { signal } = {}) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(id)}?days=${days}`, { signal });
  await wait(MOCK_DELAY_MS);
  const detail = mockPatientDetail(id, days);
  const clinic = readClinic();
  if (!detail || (clinic.transferred ?? []).includes(id)) throw new ApiError(404, "not_found", "No such patient.");
  withAcks(detail, clinic.acks);
  detail.asOf = new Date().toISOString();
  const status = clinic.statuses?.[id] ?? { status: "active", statusChangedAt: null, statusReason: null };
  detail.patient = { ...detail.patient, ...status };
  detail.notes = [...(clinic.notes?.[id] ?? []), ...detail.notes];
  detail.planHistory = [...(clinic.history?.[id] ?? []), ...detail.planHistory];
  const saved = clinic.plans[id];
  if (saved && saved.startDate <= detail.plan.today) detail.plan.current = saved.items;
  else if (saved) detail.plan.upcoming = saved.items;
  withBaselineReason(detail, clinic);
  if (status.status !== "active") detail.reasons = detail.unacknowledgedUnwell ? ["unwell"] : [];
  detail.myAccess = mockMyAccess(clinic, id);
  const main = mockCareTeam(clinic, id).find((m) => m.isMain);
  detail.mainClinician = main ? { id: main.clinicianId, firstName: main.firstName } : null;
  return detail;
}

// ----------------------------------------------------------------------------------------- baselines

const patientPath = (id) => `/api/patients/${encodeURIComponent(id)}`;

/**
 * Each exercise in the patient's plan (then any others), approved or needed:
 * { neededReps: 3, cameraExercises, exercises: [{ exerciseId, camera, status, baseline }] }.
 * Real: GET /api/patients/{id}/baselines.
 */
export async function getBaselines(patientId) {
  if (!USE_MOCKS) return request(`${patientPath(patientId)}/baselines`);
  await wait(MOCK_DELAY_MS);
  const detail = await getPatientDetail(patientId);
  return { neededReps: BASELINE_REPS, cameraExercises: CAMERA_EXERCISES, exercises: detail.baselines };
}

/**
 * Upload a session recorded in clinic as a candidate baseline (same payload as uploadSession). Resolves to
 * the processing summary plus baselineCheck { usableReps, needed, ok }. It isn't the baseline until
 * approveBaseline(). Real: POST /api/patients/{id}/baseline-sessions.
 */
export async function uploadBaselineSession(patientId, payload) {
  if (!USE_MOCKS) {
    return request(`${patientPath(patientId)}/baseline-sessions`, { method: "POST", ...(await recordingBody(payload)) });
  }
  await wait(MOCK_DELAY_MS * 3);
  if (!MOCK_PATIENTS.some((p) => p.id === patientId)) throw new ApiError(404, "not_found", "No such patient.");
  // The mock trusts the live count; the real pipeline judges each rep itself.
  const usable = payload.client?.live_rep_estimate ?? 0;
  const reps = Array.from({ length: usable }, (_, i) => ({ rep_index: i, rep_duration_ms: 2600 + 150 * i,
    knee_rom_deg: 84 - 2 * i, trunk_lean_max_deg: 28 + i, is_usable: true, exclusion_reason: null }));
  const clinic = readClinic();
  clinic.baselineSessions ??= {};
  clinic.baselineSessions[payload.session_id] = { patientId, exerciseId: payload.exercise_id, usableReps: usable };
  writeClinic(clinic);
  return { session_id: payload.session_id, calibration: { calibration_status: "ok" }, reps,
    baselineCheck: { usableReps: usable, needed: BASELINE_REPS, ok: usable >= BASELINE_REPS } };
}

/**
 * Approve a baseline, replacing the current one for that exercise. Camera exercises: { exerciseId, sessionId,
 * note? } (a recording from uploadBaselineSession with enough usable reps); others: { exerciseId, note? }
 * (done together in clinic). Resolves to the baseline. Real: POST /api/patients/{id}/baselines.
 */
export async function approveBaseline(patientId, body) {
  if (!USE_MOCKS) return request(`${patientPath(patientId)}/baselines`, { method: "POST", body });
  await wait(MOCK_DELAY_MS);
  const clinic = readClinic();
  const camera = CAMERA_EXERCISES.includes(body.exerciseId);
  let usableReps = null;
  if (camera) {
    const session = clinic.baselineSessions?.[body.sessionId];
    if (!body.sessionId) throw new ApiError(400, "needs_recording", "Record this exercise with the camera first.");
    if (!session || session.patientId !== patientId || session.exerciseId !== body.exerciseId) {
      throw new ApiError(400, "unknown_session", "That recording wasn't found for this patient and exercise.");
    }
    if (session.usableReps < BASELINE_REPS) {
      throw new ApiError(400, "not_enough_reps",
        `The camera saw ${session.usableReps} clear reps; ${BASELINE_REPS} are needed. Try again.`);
    }
    usableReps = session.usableReps;
  }
  const baseline = { id: Date.now(), exerciseId: body.exerciseId, method: camera ? "camera" : "in_person",
    sessionId: camera ? body.sessionId : null, usableReps, note: body.note?.trim() || null,
    approvedAt: new Date().toISOString(), approvedBy: MOCK_CLINICIAN, replacedAt: null };
  clinic.baselines ??= {};
  clinic.baselines[patientId] = { ...(clinic.baselines[patientId] ?? {}), [body.exerciseId]: baseline };
  writeClinic(clinic);
  return baseline;
}

/**
 * Set the plan from startDate on: { items: [{ exerciseId, target: { reps } | { seconds }, minutes, sets?, side?,
 * position?, load?, restSeconds?, daysOfWeek? }], startDate? }. Each item comes back with every field.
 * Real: PUT /api/patients/{id}/plan.
 */
export async function savePlan(id, plan) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(id)}/plan`, { method: "PUT", body: plan });
  await wait(MOCK_DELAY_MS);
  const startDate = plan.startDate ?? new Date().toISOString().slice(0, 10);
  // Like the backend: every prescription field (defaults filled in), "order" = its place in the plan.
  const items = plan.items.map((item, order) => ({ id: order + 100, ...withDefaults(item),
    daysOfWeek: item.daysOfWeek?.length === 7 ? null : item.daysOfWeek ?? null, order, startDate, endDate: null }));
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
export async function listReferralCodes({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/referral-codes", { signal });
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

/**
 * Email a new code to a patient: { firstName, email, daysValid }. Resolves to the code like
 * listReferralCodes() rows, with invite { first_name, email, delivery: "sent" | "logged" | "not_sent" |
 * "failed", sent_at, sends }. ApiError invalid_email, invites_not_configured. Real: POST /api/invites.
 */
export async function createInvite({ firstName, email, daysValid = 14 }) {
  if (!USE_MOCKS) {
    return request("/api/invites", { method: "POST", body: { first_name: firstName, email, days_valid: daysValid } });
  }
  await wait(MOCK_DELAY_MS);
  const clean = email.trim().toLowerCase();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(clean)) {
    throw new ApiError(422, "invalid_email", "That doesn't look like an email address. Check it and try again.");
  }
  const entry = await createReferralCode(daysValid);
  entry.invite = { first_name: firstName.trim().replace(/\s+/g, " "), email: clean, delivery: "sent",
    sent_at: new Date().toISOString(), sends: 1 };
  const data = readClinic();
  data.codes = data.codes.map((c) => (c.code === entry.code ? entry : c));
  writeClinic(data);
  return entry;
}

/** Email the same invite again (5 sends at most: ApiError too_many_sends). Real: POST /api/invites/{code}/resend. */
export async function resendInvite(code) {
  if (!USE_MOCKS) return request(`/api/invites/${encodeURIComponent(code)}/resend`, { method: "POST" });
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  const entry = data.codes.find((c) => c.code === code && c.invite);
  if (!entry) throw new ApiError(404, "not_found", "No such invitation.");
  if (entry.status !== "active") throw new ApiError(409, "code_expired", "This invitation has run out. Send a new one.");
  if (entry.invite.sends >= 5) {
    throw new ApiError(429, "too_many_sends", "This invitation has been sent 5 times. Check the address, or cancel it and send a new one.");
  }
  entry.invite = { ...entry.invite, sends: entry.invite.sends + 1, sent_at: new Date().toISOString(), delivery: "sent" };
  writeClinic(data);
  return entry;
}

/** Stop an unused code from working (for an invite: cancel it, and forget the address). Real: POST /api/referral-codes/{code}/expire. */
export async function expireReferralCode(code) {
  if (!USE_MOCKS) return request(`/api/referral-codes/${encodeURIComponent(code)}/expire`, { method: "POST" });
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  const entry = data.codes.find((c) => c.code === code);
  if (!entry) throw new ApiError(404, "not_found", "No such code.");
  if (entry.status === "redeemed") throw new ApiError(409, "code_used", "This code was already used, so it can't be expired.");
  if (entry.status === "active") entry.expires_at = new Date().toISOString();
  entry.status = "expired";
  if (entry.invite) entry.invite = { ...entry.invite, email: null };
  writeClinic(data);
  return entry;
}

// ------------------------------------------------------------------------------------- access history

const minutesAgo = (minutes) => new Date(Date.now() - minutes * 60000).toISOString();
const LEE = { id: MOCK_CLINICIAN.id, role: "clinician", firstName: "Lee" };
const MARGARET = { id: "00000000-0000-4000-8000-000000000001", role: "patient", firstName: "Margaret" };
function mockAudit() {
  return [
    { id: 4, at: minutesAgo(120), action: "patient.viewed", what: "Opened the patient's page", actor: LEE, detail: { days: 28 } },
    { id: 3, at: minutesAgo(60 * 24), action: "plan.changed", what: "Changed the plan", actor: LEE, detail: { exercises: 3 } },
    { id: 2, at: minutesAgo(60 * 24 + 5), action: "note.added", what: "Added a note", actor: LEE, detail: { noteId: 1 } },
    { id: 1, at: minutesAgo(60 * 72), action: "contact.changed", what: "Changed the emergency contact", actor: MARGARET,
      detail: { notifyWhenUnwell: false, email: null } },
  ];
}

/**
 * Who viewed or changed one patient's data, newest first: [{ id, at, action, what, actor: { id, role,
 * firstName }, detail }]. Reading it is itself recorded. Real: GET /api/patients/{id}/audit.
 */
export async function getPatientAudit(patientId, { signal } = {}) {
  if (!USE_MOCKS) return request(`/api/patients/${encodeURIComponent(patientId)}/audit`, { signal });
  await wait(MOCK_DELAY_MS);
  return [{ id: 5, at: new Date().toISOString(), action: "audit.viewed", what: "Looked at the access history", actor: LEE,
    detail: null }, ...mockAudit()];
}

/** Who looked at or changed the signed-in patient's information. Real: GET /api/me/audit. */
export async function getMyAudit({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/me/audit", { signal });
  await wait(MOCK_DELAY_MS);
  return mockAudit();
}

// --------------------------------------------------------------------------------------- daily reminder

const REMINDER_KEY = "movemint.mock.reminder";
const REMINDER_OFF = { enabled: false, time: null, channel: null, destination: null };

/** { enabled, time: "09:00", channel: "email" | "sms", destination }. Real: GET /api/me/reminder. */
export async function getReminder() {
  if (!USE_MOCKS) return request("/api/me/reminder");
  await wait(MOCK_DELAY_MS);
  try {
    return JSON.parse(sessionStorage.getItem(REMINDER_KEY)) ?? { ...REMINDER_OFF };
  } catch {
    return { ...REMINDER_OFF };
  }
}

/**
 * Save the reminder ({ enabled: false } turns it off). Resolves to the saved reminder. Real: PUT /api/me/reminder.
 * ApiError sms_disabled for a text reminder while texts are off (GET /api/me smsEnabled).
 */
export async function saveReminder(reminder) {
  if (!USE_MOCKS) return request("/api/me/reminder", { method: "PUT", body: reminder });
  await wait(MOCK_DELAY_MS);
  if (reminder.enabled && reminder.channel === "sms") { // the mock is a deploy with NOTIFY_SMS=off
    throw new ApiError(422, "sms_disabled", "Reminders can't be sent by text. Choose email instead.");
  }
  const digits = (reminder.destination ?? "").replace(/\D/g, "");
  const saved = reminder.enabled
    ? { ...reminder, destination: reminder.channel === "sms" && digits.length === 10 ? `+1${digits}` : reminder.destination }
    : { ...REMINDER_OFF };
  try {
    sessionStorage.setItem(REMINDER_KEY, JSON.stringify(saved));
  } catch {
    // keep going
  }
  return saved;
}

// --------------------------------------------------------------------------------------------- lifecycle

/** Pause, resume or discharge one of the clinician's patients. Resolves to { status, statusChangedAt, statusReason }. */
export async function setPatientStatus(patientId, action, reason) {
  if (!USE_MOCKS) {
    return request(`/api/patients/${encodeURIComponent(patientId)}/${action}`, {
      method: "POST",
      body: action === "resume" ? {} : { reason: reason?.trim() || null },
    });
  }
  await wait(MOCK_DELAY_MS);
  const status = { pause: "paused", resume: "active", discharge: "discharged" }[action];
  const saved = { status, statusChangedAt: new Date().toISOString(), statusReason: status === "active" ? null : reason?.trim() || null };
  const data = readClinic();
  data.statuses = { ...(data.statuses ?? {}), [patientId]: saved };
  writeClinic(data);
  return saved;
}

/** The other clinicians in the clinic, to move a patient to: [{ id, firstName }]. Real: GET /api/clinicians. */
export async function listClinicians() {
  if (!USE_MOCKS) return request("/api/clinicians");
  await wait(MOCK_DELAY_MS);
  return readTeam().members.filter((m) => m.id !== LEE_ID).map(({ id, firstName }) => ({ id, firstName }))
    .sort((a, b) => a.firstName.localeCompare(b.firstName));
}

/** Move a patient to another clinician; the current one loses access. Real: POST /api/patients/{id}/transfer. */
export async function transferPatient(patientId, clinicianId) {
  if (!USE_MOCKS) {
    return request(`/api/patients/${encodeURIComponent(patientId)}/transfer`, { method: "POST", body: { clinicianId } });
  }
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  data.transferred = [...(data.transferred ?? []), patientId];
  writeClinic(data);
  return { patientId, clinician: (await listClinicians()).find((c) => c.id === clinicianId) };
}

/** Everything MoveMint holds about the signed-in patient, as one object. Real: GET /api/me/export. */
export async function exportMyData() {
  if (!USE_MOCKS) return request("/api/me/export");
  await wait(MOCK_DELAY_MS);
  return { exportedAt: new Date().toISOString(), account: { firstName: "Margaret", status: "active" },
    emergencyContact: readMockContact(), plan: structuredClone(readStore().plan), accessHistory: mockAudit() };
}

/** Delete the signed-in patient's account and data (the access log is kept). Real: DELETE /api/me. */
export async function deleteMyAccount() {
  if (!USE_MOCKS) return request("/api/me", { method: "DELETE", body: { confirm: "DELETE" } });
  await wait(MOCK_DELAY_MS);
  return { deleted: true };
}

// ---------------------------------------------------------------------------------------------- display

/** Save display choices to the account: { textSize?, contrast?, captions? } (null = not chosen). Real: PUT /api/me/display. */
export async function saveDisplaySettings(settings) {
  if (!USE_MOCKS) return request("/api/me/display", { method: "PUT", body: settings });
  return settings;
}

// ------------------------------------------------------------------------------------- clinician alerts

const ALERT_EMAIL_KEY = "movemint.mock.alertEmail";

function readMockAlertEmail() {
  try {
    const saved = sessionStorage.getItem(ALERT_EMAIL_KEY);
    if (saved !== null) return JSON.parse(saved);
  } catch {
    // fall through to the default
  }
  return "lee@clinic.example";
}

/** Where the signed-in clinician's unwell alerts go: { email } (null: none, so alerts aren't emailed). Real: GET /api/me/alert-email. */
export async function getAlertEmail() {
  if (!USE_MOCKS) return request("/api/me/alert-email");
  await wait(MOCK_DELAY_MS);
  return { email: readMockAlertEmail() };
}

/** Change it. Resolves to { email } as saved. Real: PUT /api/me/alert-email (checked and audit-logged there). */
export async function setAlertEmail(email) {
  if (!USE_MOCKS) return request("/api/me/alert-email", { method: "PUT", body: { email } });
  await wait(MOCK_DELAY_MS);
  const saved = email.trim().toLowerCase();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(saved)) throw new ApiError(422, "invalid_email", "That doesn't look like an email address.");
  try {
    sessionStorage.setItem(ALERT_EMAIL_KEY, JSON.stringify(saved));
  } catch {
    // memory only
  }
  return { email: saved };
}

// ------------------------------------------------------------------------------------------ year of birth

const BIRTH_YEAR_KEY = "movemint.mock.birthYear";
const BIRTH_YEAR_PROBLEM = (year) => {
  const age = new Date().getFullYear() - year;
  if (age < 18) return "MoveMint is for adults. Check the year, or ask your care team.";
  if (age > 120) return "Check the year you were born. It looks like 1948.";
  return null;
};
const yearView = (birthYear) => ({ birthYear, age: birthYear ? new Date().getFullYear() - birthYear : null });

function readMockBirthYear() {
  try {
    const saved = sessionStorage.getItem(BIRTH_YEAR_KEY);
    if (saved !== null) return JSON.parse(saved);
  } catch {
    // fall through
  }
  return 1948; // Margaret gave hers at sign-up; ?state=noBirthYear on Today previews one who didn't
}

/** The signed-in patient's { birthYear, age } (both null if not given). Real: GET /api/me/birth-year. */
export async function getMyBirthYear() {
  if (!USE_MOCKS) return request("/api/me/birth-year");
  await wait(MOCK_DELAY_MS);
  if (new URLSearchParams(window.location.search).get("state") === "noBirthYear") writeMockBirthYear(null);
  return yearView(readMockBirthYear());
}

function writeMockBirthYear(year) {
  try {
    sessionStorage.setItem(BIRTH_YEAR_KEY, JSON.stringify(year));
  } catch {
    // memory only
  }
}

/** Add or change it. Resolves to { birthYear, age }; ApiError invalid_birth_year with a plain message. Real: PUT /api/me/birth-year. */
export async function setMyBirthYear(birthYear) {
  if (!USE_MOCKS) return request("/api/me/birth-year", { method: "PUT", body: { birthYear } });
  await wait(MOCK_DELAY_MS);
  const problem = BIRTH_YEAR_PROBLEM(birthYear);
  if (problem) throw new ApiError(400, "invalid_birth_year", problem);
  writeMockBirthYear(birthYear);
  return yearView(birthYear);
}

/** A clinician adds or fixes a patient's year of birth. Resolves to { birthYear, age }. Real: PUT /api/patients/{id}/birth-year. */
export async function setPatientBirthYear(patientId, birthYear) {
  if (!USE_MOCKS) return request(`${patientPath(patientId)}/birth-year`, { method: "PUT", body: { birthYear } });
  await wait(MOCK_DELAY_MS);
  const problem = BIRTH_YEAR_PROBLEM(birthYear);
  if (problem) throw new ApiError(400, "invalid_birth_year", problem);
  const clinic = readClinic();
  clinic.birthYears = { ...(clinic.birthYears ?? {}), [patientId]: birthYear };
  writeClinic(clinic);
  return yearView(birthYear);
}

/**
 * The coaching voice: `text` spoken by the backend's natural voice (Amazon Polly), as an MP3 Blob.
 * Throws an ApiError when it can't (code "speech_off" when the backend has it turned off); the caller
 * then uses the browser's own voice (lib/speech.js). Mock mode has no server voice.
 */
export async function getSpeechAudio(text, { signal } = {}) {
  if (USE_MOCKS) throw new ApiError(503, "speech_off", "No coaching voice in mock mode.");
  // Not signed out on a 401: a missed clip falls back to the browser voice, and the next real call signs them out.
  const response = await rawRequest("/api/speech", { method: "POST", body: { text }, signal, signOutOn401: false });
  return response.blob();
}

// ------------------------------------------------------------------------------- clinic and care teams
//
// Mock mode: one demo clinic (mocks/clinic.js). Lee is its head and every mock patient's main clinician.
// Someone who accepts an invitation gets a profile with clinicRole, the role they were invited as.

const MOCK_TEAM_KEY = "movemint.mock.team";

function readTeam() {
  try {
    const saved = sessionStorage.getItem(MOCK_TEAM_KEY);
    if (saved) return JSON.parse(saved);
  } catch {
    // fall through
  }
  return mockTeam();
}

function writeTeam(data) {
  try {
    sessionStorage.setItem(MOCK_TEAM_KEY, JSON.stringify(data));
  } catch {
    // memory only
  }
}

function mockCareTeam(clinic, patientId) {
  return clinic.careTeams?.[patientId] ?? [{ clinicianId: LEE_ID, firstName: "Lee", access: "full", isMain: true,
    addedAt: null }];
}

/** What Lee (the mock clinician) may do for a patient, as the backend's myAccess. */
function mockMyAccess(clinic, patientId) {
  return mockCareTeam(clinic, patientId).find((m) => m.clinicianId === LEE_ID)?.access ?? "head";
}

async function mockClinician() {
  const { sub, data } = await mockSignedInProfile();
  const profile = data.profiles[sub];
  if (!profile || profile.role !== "clinician") throw new ApiError(403, "wrong_role", "Only clinicians can do this.");
  if (profile.clinicRemoved) throw new ApiError(403, "no_clinic", "You're no longer part of a clinic.");
  return { ...profile, clinicRole: profile.clinicRole ?? "head" };
}

async function mockHead() {
  const me = await mockClinician();
  if (me.clinicRole !== "head") throw new ApiError(403, "not_head", "Only a head of the clinic can do this.");
  return me;
}

const NOT_FOUND = () => new ApiError(404, "not_found", "No such clinician in this clinic.");

/** The clinic and the signed-in clinician's role in it: { id, name, myRole }. ApiError no_clinic when they have
 * none (removed). Real: GET /api/clinic. */
export async function getMyClinic() {
  if (!USE_MOCKS) return request("/api/clinic");
  const me = await mockClinician();
  return { ...MOCK_CLINIC, myRole: me.clinicRole };
}

/** Heads: everyone in the clinic, heads first: [{ id, firstName, role, joinedAt, mainPatients, totalPatients }].
 * Real: GET /api/clinic/members. */
export async function listClinicMembers({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/clinic/members", { signal });
  await mockHead();
  const clinic = readClinic();
  const teams = MOCK_PATIENTS.filter((p) => !(clinic.transferred ?? []).includes(p.id)).map((p) => mockCareTeam(clinic, p.id));
  return readTeam().members.map((m) => {
    const mine = teams.flatMap((t) => t.filter((x) => x.clinicianId === m.id));
    return { ...m, mainPatients: mine.filter((x) => x.isMain).length, totalPatients: mine.length };
  }).sort((a, b) => (a.role === "head" ? 0 : 1) - (b.role === "head" ? 0 : 1) || a.firstName.localeCompare(b.firstName));
}

/** Heads: make someone a head or a clinician. ApiError last_head. Real: PATCH /api/clinic/members/{id}. */
export async function changeMemberRole(userId, role) {
  if (!USE_MOCKS) return request(`/api/clinic/members/${encodeURIComponent(userId)}`, { method: "PATCH", body: { role } });
  await mockHead();
  const team = readTeam();
  const member = team.members.find((m) => m.id === userId);
  if (!member) throw NOT_FOUND();
  if (member.role === "head" && role !== "head" && team.members.filter((m) => m.role === "head").length === 1) {
    throw new ApiError(409, "last_head", "A clinic needs at least one head. Make someone else a head first.");
  }
  member.role = role;
  writeTeam(team);
  return { id: userId, role };
}

/**
 * Heads: take someone out of the clinic. reassign: { patientId: newMainClinicianId } for every patient they're
 * main clinician for (ApiError reassign_needed with details.patientIds otherwise). Their unused codes expire
 * and the invitations they sent are cancelled. Real: POST /api/clinic/members/{id}/remove.
 */
export async function removeClinicMember(userId, reassign = {}) {
  if (!USE_MOCKS) {
    return request(`/api/clinic/members/${encodeURIComponent(userId)}/remove`, { method: "POST", body: { reassign } });
  }
  await mockHead();
  const team = readTeam();
  const member = team.members.find((m) => m.id === userId);
  if (!member) throw NOT_FOUND();
  if (member.role === "head" && team.members.filter((m) => m.role === "head").length === 1) {
    throw new ApiError(409, "last_head", "A clinic needs at least one head. Make someone else a head first.");
  }
  const clinic = readClinic();
  const theirs = MOCK_PATIENTS.filter((p) => mockCareTeam(clinic, p.id).some((m) => m.clinicianId === userId && m.isMain))
    .map((p) => p.id);
  const missing = theirs.filter((id) => !reassign[id]);
  if (missing.length) {
    throw new ApiError(400, "reassign_needed", "Choose a new main clinician for each of their patients.",
      { patientIds: missing });
  }
  clinic.careTeams = clinic.careTeams ?? {};
  for (const p of MOCK_PATIENTS) {
    const current = mockCareTeam(clinic, p.id);
    if (!current.some((m) => m.clinicianId === userId)) continue;
    let next = current.filter((m) => m.clinicianId !== userId);
    const newMain = reassign[p.id];
    if (newMain) {
      const person = team.members.find((m) => m.id === newMain);
      next = [{ clinicianId: newMain, firstName: person.firstName, access: "full", isMain: true, addedAt: new Date().toISOString() },
        ...next.filter((m) => m.clinicianId !== newMain)];
    }
    clinic.careTeams[p.id] = next;
  }
  writeClinic(clinic);
  const invitesCancelled = team.invites.filter((i) => i.invitedBy?.id === userId && i.status === "open").length;
  team.invites = team.invites.map((i) => (i.invitedBy?.id === userId && i.status === "open" ? { ...i, status: "cancelled" } : i))
    .filter((i) => i.status !== "cancelled");
  team.members = team.members.filter((m) => m.id !== userId);
  writeTeam(team);
  return { id: userId, removedAt: new Date().toISOString(), patientsReassigned: theirs.length, codesExpired: 0, invitesCancelled };
}

const maskInvite = (invite) => ({ ...invite, email: invite.email ? maskEmail(invite.email) : null });

/** Heads: invitations not yet accepted or cancelled, newest first. Real: GET /api/clinic/invites. */
export async function listClinicianInvites({ signal } = {}) {
  if (!USE_MOCKS) return request("/api/clinic/invites", { signal });
  await mockHead();
  return readTeam().invites.filter((i) => i.status === "open" || i.status === "expired").map(maskInvite);
}

/** Heads: invite someone by email ({ firstName, email, role: "clinician" | "head" }). ApiError invalid_email,
 * invite_open, patient_invite_open or already_member. Real: POST /api/clinic/invites. */
export async function inviteClinician({ firstName, email, role = "clinician" }) {
  if (!USE_MOCKS) return request("/api/clinic/invites", { method: "POST", body: { firstName, email, role } });
  const me = await mockHead();
  const address = email.trim().toLowerCase();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address)) {
    throw new ApiError(422, "invalid_email", "That doesn't look like an email address. Check it and try again.");
  }
  const team = readTeam();
  if (team.invites.some((i) => i.email === address && i.status === "open")) {
    throw new ApiError(409, "invite_open", "This address already has an open invitation.");
  }
  const now = new Date();
  const invite = { id: crypto.randomUUID(), firstName: firstName.trim(), role, status: "open", email: address,
    invitedBy: { id: me.id, firstName: me.first_name }, createdAt: now.toISOString(),
    expiresAt: new Date(now.getTime() + 7 * 864e5).toISOString(), sentAt: now.toISOString(), sends: 1, delivery: "sent" };
  team.invites = [invite, ...team.invites];
  writeTeam(team);
  return maskInvite(invite);
}

/** Heads: email it again (at most 5 sends). Real: POST /api/clinic/invites/{id}/resend. */
export async function resendClinicianInvite(id) {
  if (!USE_MOCKS) return request(`/api/clinic/invites/${encodeURIComponent(id)}/resend`, { method: "POST" });
  await mockHead();
  const team = readTeam();
  const invite = team.invites.find((i) => i.id === id);
  if (!invite) throw new ApiError(404, "not_found", "No such invitation.");
  if (invite.sends >= 5) {
    throw new ApiError(429, "too_many_sends", "This invitation has been sent 5 times. Check the address, or cancel it and send a new one.");
  }
  Object.assign(invite, { sends: invite.sends + 1, sentAt: new Date().toISOString(), delivery: "sent" });
  writeTeam(team);
  return maskInvite(invite);
}

/** Heads: cancel an invitation; its address is forgotten. Real: DELETE /api/clinic/invites/{id}. */
export async function cancelClinicianInvite(id) {
  if (!USE_MOCKS) return request(`/api/clinic/invites/${encodeURIComponent(id)}`, { method: "DELETE" });
  await mockHead();
  const team = readTeam();
  const invite = team.invites.find((i) => i.id === id);
  if (!invite) throw new ApiError(404, "not_found", "No such invitation.");
  team.invites = team.invites.filter((i) => i.id !== id);
  writeTeam(team);
  return { ...invite, status: "cancelled", email: null };
}

/**
 * Someone signed in without a MoveMint account: the clinician invitation for their verified email, or null.
 * { id, clinicName, invitedByFirstName (null when MoveMint sent it), role, firstName, status: "open" | "expired",
 * expiresAt }. Real: GET /api/me/clinician-invite (with the ID token, for the email).
 */
export async function getMyClinicianInvite() {
  if (!USE_MOCKS) return request("/api/me/clinician-invite", { headers: await idTokenHeader() });
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) return null;
  const invite = readTeam().invites.find((i) => i.email && i.email === signedInEmail());
  if (!invite) return null;
  return { id: invite.id, clinicName: MOCK_CLINIC.name, invitedByFirstName: invite.invitedBy?.firstName ?? null,
    role: invite.role, firstName: invite.firstName, status: new Date(invite.expiresAt) <= new Date() ? "expired" : invite.status,
    expiresAt: invite.expiresAt };
}

/** Accept it: become a clinician in that clinic. Resolves like getMe(). ApiError no_invite, invite_expired or
 * use_work_email. Real: POST /api/me/clinician-invite/accept. */
export async function acceptClinicianInvite() {
  if (!USE_MOCKS) return request("/api/me/clinician-invite/accept", { method: "POST", headers: await idTokenHeader() });
  const { sub, data } = await mockSignedInProfile();
  const team = readTeam();
  const invite = team.invites.find((i) => i.email && i.email === signedInEmail());
  if (!invite) throw new ApiError(404, "no_invite", "There's no invitation for this email address.");
  if (data.profiles[sub]) {
    throw new ApiError(409, "use_work_email", "This email address already has a MoveMint account. Use your work email to join the clinic.");
  }
  const profile = { id: crypto.randomUUID(), role: "clinician", first_name: invite.firstName, clinicRole: invite.role };
  data.profiles[sub] = profile;
  saveMockAccounts(data);
  team.invites = team.invites.filter((i) => i.id !== invite.id);
  team.members = [...team.members, { id: profile.id, firstName: invite.firstName, role: invite.role, joinedAt: new Date().toISOString() }];
  writeTeam(team);
  return profile;
}

/** The patient's care team, main clinician first: [{ clinicianId, firstName, access, isMain, addedAt }].
 * Real: GET /api/patients/{id}/care-team. */
export async function getCareTeam(patientId) {
  if (!USE_MOCKS) return request(`${patientPath(patientId)}/care-team`);
  await mockClinician();
  return mockCareTeam(readClinic(), patientId);
}

/**
 * Heads: the whole care team, [{ clinicianId, access: "full" | "view", isMain }], exactly one main clinician with
 * full access. Resolves like getCareTeam. Real: PUT /api/patients/{id}/care-team.
 */
export async function setCareTeam(patientId, members) {
  if (!USE_MOCKS) return request(`${patientPath(patientId)}/care-team`, { method: "PUT", body: members });
  await mockHead();
  const mains = members.filter((m) => m.isMain);
  if (mains.length !== 1) throw new ApiError(400, "one_main_needed", "Choose exactly one main clinician.");
  if (mains[0].access !== "full") throw new ApiError(400, "main_needs_full_access", "The main clinician needs full access.");
  const names = Object.fromEntries(readTeam().members.map((m) => [m.id, m.firstName]));
  const clinic = readClinic();
  const before = Object.fromEntries(mockCareTeam(clinic, patientId).map((m) => [m.clinicianId, m.addedAt]));
  const next = members.map((m) => ({ clinicianId: m.clinicianId, firstName: names[m.clinicianId], access: m.access,
    isMain: Boolean(m.isMain), addedAt: before[m.clinicianId] ?? new Date().toISOString() }))
    .sort((a, b) => Number(b.isMain) - Number(a.isMain) || a.firstName.localeCompare(b.firstName));
  clinic.careTeams = { ...(clinic.careTeams ?? {}), [patientId]: next };
  writeClinic(clinic);
  return next;
}

/** Heads: add themselves with full access, so they can change the patient's care. Real: POST .../care-team/me. */
export async function joinCareTeam(patientId) {
  if (!USE_MOCKS) return request(`${patientPath(patientId)}/care-team/me`, { method: "POST" });
  const me = await mockHead();
  const clinic = readClinic();
  const current = mockCareTeam(clinic, patientId).filter((m) => m.clinicianId !== me.id);
  const next = [...current, { clinicianId: me.id, firstName: me.first_name, access: "full", isMain: false,
    addedAt: new Date().toISOString() }];
  clinic.careTeams = { ...(clinic.careTeams ?? {}), [patientId]: next };
  writeClinic(clinic);
  return next;
}

/** Patients: who looks after them, by first name, main clinician first: [{ firstName, isMain }].
 * Real: GET /api/me/care-team. */
export async function getMyCareTeam() {
  if (!USE_MOCKS) return request("/api/me/care-team");
  await mockSignedInProfile();
  return [{ firstName: "Lee", isMain: true }];
}
