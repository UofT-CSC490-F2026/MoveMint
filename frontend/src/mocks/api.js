// Mock mode (the default without VITE_USE_MOCKS=false): the same exports as api/http.js, answered in the
// browser from the fake data in this folder, so every screen can be tried without a backend. Never in a
// production build (api/index.js). What each call does is described in api/http.js.
import { ApiError, reportSignedOut } from "@/api/core.js";
import { MOCK_CODES, MOCK_INVITES } from "@/mocks/accounts.js";
import { loadMockAccounts, saveMockAccounts, subFromMockToken } from "@/mocks/accountStore.js";
import {
  BASELINE_REPS,
  BIRTH_YEARS,
  CAMERA_EXERCISES,
  MOCK_ALL_DONE_TODAY,
  MOCK_CODES_FOR_CLINICIAN,
  MOCK_PATIENTS,
  MOCK_REMINDERS,
  mockExerciseTrends,
  mockPatientDetail,
  mockStartingBaselines,
} from "@/mocks/clinician.js";
import { LEE_ID, MOCK_CLINIC, mockTeam } from "@/mocks/clinic.js";
import { mockProgress } from "@/mocks/progress.js";
import { MOCK_UNWELL_ANSWER, TODAY_STATES } from "@/mocks/today.js";
import { getAccessToken, signedInEmail } from "@/auth/tokens.js";
import { withDefaults } from "@/lib/prescription.js";
import { getItem, setItem } from "@/lib/storage.js";

const MOCK_DELAY_MS = 300;

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * One piece of the fake backend's data, kept in this tab (sessionStorage, through lib/storage.js): a reload
 * keeps changes, a new tab starts fresh. read() gives fallback() only when nothing is saved, so a saved
 * null ("no contact", "no year of birth") stays null. Storage that's blocked just means nothing is kept.
 */
function mockStore(name, fallback) {
  const key = { name: `movemint.mock.${name}`, area: "session", personal: false };
  return {
    read() {
      const saved = getItem(key);
      if (saved === null) return fallback();
      try {
        return JSON.parse(saved);
      } catch {
        return fallback();
      }
    },
    write: (value) => setItem(key, JSON.stringify(value)),
  };
}

// Mock store for today's plan. It lives in sessionStorage, so finishing an exercise shows on Today and
// survives a reload, but a new browser tab starts fresh. ?state=<name> on Today resets it to a preset.
const todayStore = mockStore("today", () => structuredClone(TODAY_STATES.inProgress));

let memory = null;

function readStore() {
  memory ??= todayStore.read();
  return memory;
}

function writeStore(data) {
  memory = data; // also kept in memory, for when storage is blocked
  todayStore.write(data);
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

export async function getToday() {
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
  return plan
    .map((item, index) => (!item.daysOfWeek?.length || item.daysOfWeek.includes(today) ? index : -1))
    .filter((index) => index >= 0);
}

/** Like GET /api/today: only today's exercises, the first not done "next". */
function todayView(data) {
  const plan = scheduledToday(data.plan).map((index) => data.plan[index]);
  return structuredClone({ planChange: null, ...data, plan: restatus(plan) });
}

export async function saveExerciseResult(result) {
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

/** Mock: whether the signed-in patient has a free account (no care team, so no clinician is told). */
async function mockIsFree() {
  const sub = subFromMockToken(await getAccessToken());
  return loadMockAccounts().profiles[sub]?.tier === "free";
}

export async function reportFall(report) {
  await wait(MOCK_DELAY_MS);
  const free = await mockIsFree();
  const data = structuredClone(readStore());
  data.unwellReports = data.unwellReports ?? [];
  if (!data.unwellReports.some((r) => r.eventId === report.eventId)) {
    data.unwellReports.push({ ...report, kind: "suspected_fall", reportedAt: new Date().toISOString() });
    writeStore(data);
  }
  // Demo mode never claims a real notification was delivered.
  const alerts = free ? [] : [{ to: "clinician", status: "not_sent" }];
  return { alerts, emergencyContact: readMockContact(), alertSent: false };
}

export async function reportUnwell(report) {
  await wait(MOCK_DELAY_MS);
  const free = await mockIsFree();
  const data = structuredClone(readStore());
  data.unwellReports = [...(data.unwellReports ?? []), { ...report, reportedAt: new Date().toISOString() }];
  writeStore(data);
  // Like the backend with NOTIFY_MODE=aws and NOTIFY_SMS=off: the clinician is emailed; the contact is emailed
  // if agreed to.
  const emergencyContact = readMockContact();
  const sentAt = new Date().toISOString();
  // A free account has no care team: only the emergency contact can be told.
  const alerts = free ? [] : [{ to: "clinician", channel: "email", status: "sent", sentAt, error: null }];
  if (emergencyContact?.notifyWhenUnwell) {
    alerts.push(
      emergencyContact.email
        ? { to: "emergency_contact", channel: "email", status: "sent", sentAt, error: null }
        : {
            to: "emergency_contact",
            channel: "email",
            status: "skipped",
            sentAt: null,
            error: "The emergency contact has no email address.",
          },
    );
  }
  const answer = structuredClone(MOCK_UNWELL_ANSWER);
  if (free) answer.careTeam = null;
  return { ...answer, alertSent: alerts.length > 0, alerts, emergencyContact };
}

export async function uploadSession(payload) {
  await wait(MOCK_DELAY_MS);
  return { session_id: payload.session_id, reps: [], calibration: { calibration_status: "ok" } };
}

export async function prepareCoaching() {}

// Mock screens never send poses or invent clinical feedback.
export async function streamCoaching() {}

const timeZoneStore = mockStore("timezone", () => "America/Toronto");

export async function getTimeZone() {
  await wait(MOCK_DELAY_MS);
  return timeZoneStore.read();
}

export async function setTimeZone(timezone) {
  await wait(MOCK_DELAY_MS);
  timeZoneStore.write(timezone);
  return timezone;
}

// --------------------------------------------------------------------------------- emergency contact

const contactStore = mockStore("contact", () => structuredClone(MOCK_UNWELL_ANSWER.emergencyContact));

const readMockContact = () => contactStore.read();

const writeMockContact = (contact) => contactStore.write(contact);

export async function getEmergencyContact() {
  await wait(MOCK_DELAY_MS);
  return readMockContact();
}

export async function saveEmergencyContact(contact) {
  await wait(MOCK_DELAY_MS);
  const saved = {
    name: contact.name.trim(),
    phone: contact.phone.trim(),
    relationship: contact.relationship?.trim() || null,
    email: contact.email?.trim() || null,
    notifyWhenUnwell: contact.notifyWhenUnwell ?? readMockContact()?.notifyWhenUnwell ?? false,
  };
  if (saved.notifyWhenUnwell && !saved.email) {
    throw new ApiError(
      422,
      "contact_email_needed",
      `Add an email address for ${saved.name} so we can tell them, or turn this off.`,
    );
  }
  writeMockContact(saved);
  return saved;
}

export async function removeEmergencyContact() {
  await wait(MOCK_DELAY_MS);
  writeMockContact(null);
  return null;
}

// ---------------------------------------------------------------------------------------------- progress

export async function getProgress(days = 28) {
  await wait(MOCK_DELAY_MS);
  return mockProgress(days);
}

// ------------------------------------------------------------------------------------------ accounts

async function mockSignedInProfile() {
  await wait(MOCK_DELAY_MS);
  const sub = subFromMockToken(await getAccessToken());
  if (!sub) {
    const error = new ApiError(401, "signed_out", "Please sign in.");
    reportSignedOut(error); // as the real API does, so mock and real sign-outs behave the same
    throw error;
  }
  return { sub, data: loadMockAccounts() };
}

export async function setMyName(firstName) {
  const { sub, data } = await mockSignedInProfile();
  data.profiles[sub] = { ...data.profiles[sub], first_name: firstName.trim().replace(/\s+/g, " ") };
  saveMockAccounts(data);
  return data.profiles[sub];
}

export async function getMe() {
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
  return {
    status: made.status === "redeemed" ? "used" : made.status,
    firstName: made.invite.first_name,
    email: made.invite.email,
    clinician: "Lee",
  };
}

/** Mock: the same checks as the backend's redeemable_code, for an invite. */
function mockCheckInvite(code) {
  const invite = mockInvite(code);
  if (!invite) return;
  if (invite.status === "used") throw new ApiError(400, "code_used", CODE_ERRORS.code_used);
  if (invite.status === "expired") throw new ApiError(400, "code_expired", CODE_ERRORS.code_expired);
  if (invite.email && invite.email !== signedInEmail()) {
    throw new ApiError(
      403,
      "invite_wrong_email",
      `This invitation was sent to ${maskEmail(invite.email)}. Use that email, or ask your care team for a new one.`,
    );
  }
}

export async function lookupInvite(code) {
  await wait(MOCK_DELAY_MS);
  const invite = mockInvite(code);
  if (invite) {
    const active = invite.status === "active";
    return {
      status: invite.status,
      firstName: active ? invite.firstName : null,
      clinician: active ? invite.clinician : null,
    };
  }
  const status = { ok: "active", code_used: "used", code_expired: "expired" }[MOCK_CODES[code.toUpperCase()]];
  if (!status) throw new ApiError(404, "invalid_code", CODE_ERRORS.invalid_code);
  return { status, firstName: null, clinician: null };
}

// eslint-disable-next-line no-unused-vars -- shareHistory only changes what the (mock) clinician sees
export async function redeemReferralCode({ referralCode, birthYear, shareHistory }) {
  const { sub, data } = await mockSignedInProfile();
  if (!mockInvite(referralCode) && MOCK_CODES[referralCode] !== "ok") {
    throw new ApiError(
      400,
      MOCK_CODES[referralCode] ?? "invalid_code",
      CODE_ERRORS[MOCK_CODES[referralCode] ?? "invalid_code"],
    );
  }
  mockCheckInvite(referralCode);
  if (!birthYear && readMockBirthYear() === null)
    throw new ApiError(400, "birth_year_needed", "Type the year you were born.");
  if (birthYear && readMockBirthYear() === null) writeMockBirthYear(birthYear);
  data.profiles[sub] = { ...data.profiles[sub], tier: "care_team" }; // a free account joins a care team
  saveMockAccounts(data);
  return data.profiles[sub];
}

export async function signUpPatient({ referralCode, firstName, birthYear }) {
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) throw new ApiError(409, "already_registered", "This account is already set up.");
  if (mockInvite(referralCode)) mockCheckInvite(referralCode);
  else {
    const status = MOCK_CODES[referralCode.replace(/[\s-]/g, "").toUpperCase()] ?? "invalid_code";
    if (status !== "ok") throw new ApiError(400, status, CODE_ERRORS[status]);
  }
  const age = new Date().getFullYear() - birthYear;
  if (!(age >= 18 && age <= 120)) {
    throw new ApiError(
      400,
      "invalid_birth_year",
      age < 18
        ? "MoveMint is for adults. Check the year, or ask your care team."
        : "Check the year you were born. It looks like 1948.",
    );
  }
  const profile = {
    id: crypto.randomUUID(),
    role: "patient",
    first_name: firstName.trim(),
    tier: "care_team",
    trainingConsent: false,
  };
  data.profiles[sub] = profile;
  saveMockAccounts(data);
  return profile;
}

/** Mock: like the backend's self_guided.py, a cautious starter plan from the self-check. */
function mockStarterPlan(selfCheck) {
  const supported = selfCheck.fallenLastYear || selfCheck.usesWalkingAid || !selfCheck.standsWithoutHands;
  const reps = supported ? 5 : 8;
  return [
    { exerciseId: "arm_abduction", position: supported ? "seated" : "standing" },
    { exerciseId: "side_leg_raise", position: "standing_with_support" },
    ...(supported ? [] : [{ exerciseId: "sit_to_stand", position: null }]), // unaided only, like the backend
  ].map((item) => ({ ...withDefaults({ ...item, target: { reps }, minutes: 2 }), status: "later" }));
}

export async function signUpFree({ firstName, birthYear, selfCheck, trainingConsent }) {
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) throw new ApiError(409, "already_registered", "This account is already set up.");
  if (selfCheck.redFlags)
    throw new ApiError(422, "see_doctor_first", "Please check with your doctor before exercising with MoveMint.");
  const profile = {
    id: crypto.randomUUID(),
    role: "patient",
    first_name: firstName.trim(),
    tier: "free",
    trainingConsent: Boolean(trainingConsent),
  };
  data.profiles[sub] = profile;
  saveMockAccounts(data);
  writeMockBirthYear(birthYear);
  // This tab now belongs to the new person: their starter plan replaces the demo one.
  writeStore({ patient: { firstName: profile.first_name }, plan: mockStarterPlan(selfCheck), unwellReports: [] });
  return profile;
}

export async function setTrainingConsent(trainingConsent) {
  const { sub, data } = await mockSignedInProfile();
  data.profiles[sub] = { ...data.profiles[sub], trainingConsent };
  saveMockAccounts(data);
  return data.profiles[sub];
}

// ----------------------------------------------------------------------------------------- clinician

const CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";

const clinicStore = mockStore("clinic", () => ({
  codes: structuredClone(MOCK_CODES_FOR_CLINICIAN),
  plans: {},
  acks: {},
  notes: {},
  history: {},
  baselines: {},
  baselineSessions: {},
}));

const readClinic = () => clinicStore.read();

const writeClinic = (data) => clinicStore.write(data);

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
  const all = [
    ...ids,
    ...Object.keys(current)
      .filter((id) => !ids.includes(id))
      .sort(),
  ];
  return all.map((exerciseId) => ({
    exerciseId,
    camera: CAMERA_EXERCISES.includes(exerciseId),
    status: current[exerciseId] ? "approved" : "needed",
    baseline: current[exerciseId] ?? null,
  }));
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

export async function listPatients() {
  await wait(MOCK_DELAY_MS);
  const clinic = readClinic();
  const patients = structuredClone(MOCK_PATIENTS)
    .filter((p) => !(clinic.transferred ?? []).includes(p.id))
    .map((p) => {
      const detail = withBaselineReason(withAcks(mockPatientDetail(p.id), clinic.acks), clinic);
      const status = clinic.statuses?.[p.id]?.status ?? "active";
      const previous = MOCK_LAST_WEEK[p.firstName] ?? null;
      const birthYear = clinic.birthYears?.[p.id] ?? BIRTH_YEARS[p.firstName] ?? null;
      return {
        ...p,
        birthYear,
        age: birthYear ? new Date().getFullYear() - birthYear : null,
        unacknowledgedUnwell: detail.unacknowledgedUnwell,
        status,
        reasons: status === "active" ? detail.reasons : detail.unacknowledgedUnwell ? ["unwell"] : [],
        exercisesNeedingBaseline: detail.exercisesNeedingBaseline,
        previous7Days:
          previous === null
            ? { planned: 0, done: 0, adherence: null }
            : { planned: 21, done: Math.round(previous * 21), adherence: previous },
        trend: mockTrend(p.last7Days.adherence, previous),
        myAccess: mockMyAccess(clinic, p.id),
        mainClinicianId: mockCareTeam(clinic, p.id).find((m) => m.isMain)?.clinicianId ?? null,
      };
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

const skippedOnly = (entries) =>
  entries
    .filter((e) => e.reason)
    .sort(
      (a, b) =>
        SKIP_ORDER.indexOf(a.reason) - SKIP_ORDER.indexOf(b.reason) ||
        (a.firstName ?? "").localeCompare(b.firstName ?? ""),
    );

export async function previewBulkReminders(patientIds) {
  await wait(MOCK_DELAY_MS);
  const entries = mockAssess(readClinic(), patientIds);
  return {
    asOf: new Date().toISOString(),
    notifyMode: "mock",
    willSend: entries.filter((e) => !e.reason),
    skipped: skippedOnly(entries),
  };
}

export async function sendBulkReminders(patientIds) {
  await wait(MOCK_DELAY_MS);
  const clinic = readClinic();
  const entries = mockAssess(clinic, patientIds);
  const results = entries
    .filter((e) => !e.reason)
    .map(({ id, firstName, channel }) => ({ id, firstName, channel, outcome: "sent" }));
  clinic.reminded = { ...(clinic.reminded ?? {}), ...Object.fromEntries(results.map((r) => [r.id, localDay()])) };
  writeClinic(clinic);
  const skipped = skippedOnly(entries);
  return {
    asOf: new Date().toISOString(),
    notifyMode: "mock",
    results,
    skipped,
    counts: { sent: results.length, failed: 0, not_sent: 0, skipped: skipped.length },
  };
}

export async function acknowledgeUnwellReport(patientId, reportId) {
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

export async function getExerciseTrends(id, weeks = 12) {
  await wait(MOCK_DELAY_MS);
  const trends = mockExerciseTrends(id, weeks);
  if (!trends) throw new ApiError(404, "not_found", "No such patient.");
  return trends;
}

export async function getPatientDetail(id, days = 28) {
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

export async function getBaselines(patientId) {
  await wait(MOCK_DELAY_MS);
  const detail = await getPatientDetail(patientId);
  return { neededReps: BASELINE_REPS, cameraExercises: CAMERA_EXERCISES, exercises: detail.baselines };
}

export async function uploadBaselineSession(patientId, payload) {
  await wait(MOCK_DELAY_MS * 3);
  if (!MOCK_PATIENTS.some((p) => p.id === patientId)) throw new ApiError(404, "not_found", "No such patient.");
  // The mock trusts the live count; the real pipeline judges each rep itself.
  const usable = payload.client?.live_rep_estimate ?? 0;
  const reps = Array.from({ length: usable }, (_, i) => ({
    rep_index: i,
    rep_duration_ms: 2600 + 150 * i,
    knee_rom_deg: 84 - 2 * i,
    trunk_lean_max_deg: 28 + i,
    is_usable: true,
    exclusion_reason: null,
  }));
  const clinic = readClinic();
  clinic.baselineSessions ??= {};
  clinic.baselineSessions[payload.session_id] = { patientId, exerciseId: payload.exercise_id, usableReps: usable };
  writeClinic(clinic);
  return {
    session_id: payload.session_id,
    calibration: { calibration_status: "ok" },
    reps,
    baselineCheck: { usableReps: usable, needed: BASELINE_REPS, ok: usable >= BASELINE_REPS },
  };
}

export async function approveBaseline(patientId, body) {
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
      throw new ApiError(
        400,
        "not_enough_reps",
        `The camera saw ${session.usableReps} clear reps; ${BASELINE_REPS} are needed. Try again.`,
      );
    }
    usableReps = session.usableReps;
  }
  const baseline = {
    id: Date.now(),
    exerciseId: body.exerciseId,
    method: camera ? "camera" : "in_person",
    sessionId: camera ? body.sessionId : null,
    usableReps,
    note: body.note?.trim() || null,
    approvedAt: new Date().toISOString(),
    approvedBy: MOCK_CLINICIAN,
    replacedAt: null,
  };
  clinic.baselines ??= {};
  clinic.baselines[patientId] = { ...(clinic.baselines[patientId] ?? {}), [body.exerciseId]: baseline };
  writeClinic(clinic);
  return baseline;
}

export async function savePlan(id, plan) {
  await wait(MOCK_DELAY_MS);
  const startDate = plan.startDate ?? new Date().toISOString().slice(0, 10);
  // Like the backend: every prescription field (defaults filled in), "order" = its place in the plan.
  const items = plan.items.map((item, order) => ({
    id: order + 100,
    ...withDefaults(item),
    daysOfWeek: item.daysOfWeek?.length === 7 ? null : (item.daysOfWeek ?? null),
    order,
    startDate,
    endDate: null,
  }));
  const data = readClinic();
  data.plans[id] = { startDate, items };
  data.history ??= {};
  data.history[id] = [
    { id: Date.now(), startDate, items: plan.items, createdAt: new Date().toISOString(), author: MOCK_CLINICIAN },
    ...(data.history[id] ?? []),
  ];
  writeClinic(data);
  return { startDate, items };
}

export async function addNote(patientId, body) {
  await wait(MOCK_DELAY_MS);
  const note = { id: Date.now(), body: body.trim(), createdAt: new Date().toISOString(), author: MOCK_CLINICIAN };
  const data = readClinic();
  data.notes ??= {};
  data.notes[patientId] = [note, ...(data.notes[patientId] ?? [])];
  writeClinic(data);
  return note;
}

export async function listReferralCodes() {
  await wait(MOCK_DELAY_MS);
  return readClinic().codes;
}

export async function createReferralCode(daysValid = 14) {
  await wait(MOCK_DELAY_MS);
  const code = Array.from(
    crypto.getRandomValues(new Uint32Array(8)),
    (n) => CODE_ALPHABET[n % CODE_ALPHABET.length],
  ).join("");
  const now = new Date();
  const entry = {
    code,
    status: "active",
    created_at: now.toISOString(),
    expires_at: new Date(now.getTime() + daysValid * 864e5).toISOString(),
    redeemed_at: null,
    patient: null,
  };
  const data = readClinic();
  data.codes = [entry, ...data.codes];
  writeClinic(data);
  return entry;
}

export async function createInvite({ firstName, email, daysValid = 14 }) {
  await wait(MOCK_DELAY_MS);
  const clean = email.trim().toLowerCase();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(clean)) {
    throw new ApiError(422, "invalid_email", "That doesn't look like an email address. Check it and try again.");
  }
  const entry = await createReferralCode(daysValid);
  entry.invite = {
    first_name: firstName.trim().replace(/\s+/g, " "),
    email: clean,
    delivery: "sent",
    sent_at: new Date().toISOString(),
    sends: 1,
  };
  const data = readClinic();
  data.codes = data.codes.map((c) => (c.code === entry.code ? entry : c));
  writeClinic(data);
  return entry;
}

export async function resendInvite(code) {
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  const entry = data.codes.find((c) => c.code === code && c.invite);
  if (!entry) throw new ApiError(404, "not_found", "No such invitation.");
  if (entry.status !== "active")
    throw new ApiError(409, "code_expired", "This invitation has run out. Send a new one.");
  if (entry.invite.sends >= 5) {
    throw new ApiError(
      429,
      "too_many_sends",
      "This invitation has been sent 5 times. Check the address, or cancel it and send a new one.",
    );
  }
  entry.invite = {
    ...entry.invite,
    sends: entry.invite.sends + 1,
    sent_at: new Date().toISOString(),
    delivery: "sent",
  };
  writeClinic(data);
  return entry;
}

export async function expireReferralCode(code) {
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  const entry = data.codes.find((c) => c.code === code);
  if (!entry) throw new ApiError(404, "not_found", "No such code.");
  if (entry.status === "redeemed")
    throw new ApiError(409, "code_used", "This code was already used, so it can't be expired.");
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
    {
      id: 4,
      at: minutesAgo(120),
      action: "patient.viewed",
      what: "Opened the patient's page",
      actor: LEE,
      detail: { days: 28 },
    },
    {
      id: 3,
      at: minutesAgo(60 * 24),
      action: "plan.changed",
      what: "Changed the plan",
      actor: LEE,
      detail: { exercises: 3 },
    },
    {
      id: 2,
      at: minutesAgo(60 * 24 + 5),
      action: "note.added",
      what: "Added a note",
      actor: LEE,
      detail: { noteId: 1 },
    },
    {
      id: 1,
      at: minutesAgo(60 * 72),
      action: "contact.changed",
      what: "Changed the emergency contact",
      actor: MARGARET,
      detail: { notifyWhenUnwell: false, email: null },
    },
  ];
}

export async function getPatientAudit() {
  await wait(MOCK_DELAY_MS);
  return [
    {
      id: 5,
      at: new Date().toISOString(),
      action: "audit.viewed",
      what: "Looked at the access history",
      actor: LEE,
      detail: null,
    },
    ...mockAudit(),
  ];
}

export async function getMyAudit() {
  await wait(MOCK_DELAY_MS);
  return mockAudit();
}

// --------------------------------------------------------------------------------------- daily reminder

const REMINDER_OFF = { enabled: false, time: null, channel: null, destination: null };
const reminderStore = mockStore("reminder", () => ({ ...REMINDER_OFF }));

export async function getReminder() {
  await wait(MOCK_DELAY_MS);
  return reminderStore.read() ?? { ...REMINDER_OFF };
}

export async function saveReminder(reminder) {
  await wait(MOCK_DELAY_MS);
  if (reminder.enabled && reminder.channel === "sms") {
    // the mock is a deploy with NOTIFY_SMS=off
    throw new ApiError(422, "sms_disabled", "Reminders can't be sent by text. Choose email instead.");
  }
  const digits = (reminder.destination ?? "").replace(/\D/g, "");
  const saved = reminder.enabled
    ? {
        ...reminder,
        destination: reminder.channel === "sms" && digits.length === 10 ? `+1${digits}` : reminder.destination,
      }
    : { ...REMINDER_OFF };
  reminderStore.write(saved);
  return saved;
}

// --------------------------------------------------------------------------------------------- lifecycle

export async function setPatientStatus(patientId, action, reason) {
  await wait(MOCK_DELAY_MS);
  const status = { pause: "paused", resume: "active", discharge: "discharged" }[action];
  const saved = {
    status,
    statusChangedAt: new Date().toISOString(),
    statusReason: status === "active" ? null : reason?.trim() || null,
  };
  const data = readClinic();
  data.statuses = { ...(data.statuses ?? {}), [patientId]: saved };
  writeClinic(data);
  return saved;
}

export async function listClinicians() {
  await wait(MOCK_DELAY_MS);
  return readTeam()
    .members.filter((m) => m.id !== LEE_ID)
    .map(({ id, firstName }) => ({ id, firstName }))
    .sort((a, b) => a.firstName.localeCompare(b.firstName));
}

export async function transferPatient(patientId, clinicianId) {
  await wait(MOCK_DELAY_MS);
  const data = readClinic();
  data.transferred = [...(data.transferred ?? []), patientId];
  writeClinic(data);
  return { patientId, clinician: (await listClinicians()).find((c) => c.id === clinicianId) };
}

export async function exportMyData() {
  await wait(MOCK_DELAY_MS);
  return {
    exportedAt: new Date().toISOString(),
    account: { firstName: "Margaret", status: "active" },
    emergencyContact: readMockContact(),
    plan: structuredClone(readStore().plan),
    accessHistory: mockAudit(),
  };
}

export async function deleteMyAccount() {
  await wait(MOCK_DELAY_MS);
  return { deleted: true };
}

// ---------------------------------------------------------------------------------------------- display

export async function saveDisplaySettings(settings) {
  return settings;
}

// ------------------------------------------------------------------------------------- clinician alerts

const alertEmailStore = mockStore("alertEmail", () => "lee@clinic.example");

const readMockAlertEmail = () => alertEmailStore.read();

export async function getAlertEmail() {
  await wait(MOCK_DELAY_MS);
  return { email: readMockAlertEmail() };
}

export async function setAlertEmail(email) {
  await wait(MOCK_DELAY_MS);
  const saved = email.trim().toLowerCase();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(saved))
    throw new ApiError(422, "invalid_email", "That doesn't look like an email address.");
  alertEmailStore.write(saved);
  return { email: saved };
}

// ------------------------------------------------------------------------------------------ year of birth

// Margaret gave hers at sign-up; ?state=noBirthYear on Today previews one who didn't.
const birthYearStore = mockStore("birthYear", () => 1948);

const BIRTH_YEAR_PROBLEM = (year) => {
  const age = new Date().getFullYear() - year;
  if (age < 18) return "MoveMint is for adults. Check the year, or ask your care team.";
  if (age > 120) return "Check the year you were born. It looks like 1948.";
  return null;
};

const yearView = (birthYear) => ({ birthYear, age: birthYear ? new Date().getFullYear() - birthYear : null });

const readMockBirthYear = () => birthYearStore.read();

export async function getMyBirthYear() {
  await wait(MOCK_DELAY_MS);
  if (new URLSearchParams(window.location.search).get("state") === "noBirthYear") writeMockBirthYear(null);
  return yearView(readMockBirthYear());
}

const writeMockBirthYear = (year) => birthYearStore.write(year);

export async function setMyBirthYear(birthYear) {
  await wait(MOCK_DELAY_MS);
  const problem = BIRTH_YEAR_PROBLEM(birthYear);
  if (problem) throw new ApiError(400, "invalid_birth_year", problem);
  writeMockBirthYear(birthYear);
  return yearView(birthYear);
}

export async function setPatientBirthYear(patientId, birthYear) {
  await wait(MOCK_DELAY_MS);
  const problem = BIRTH_YEAR_PROBLEM(birthYear);
  if (problem) throw new ApiError(400, "invalid_birth_year", problem);
  const clinic = readClinic();
  clinic.birthYears = { ...(clinic.birthYears ?? {}), [patientId]: birthYear };
  writeClinic(clinic);
  return yearView(birthYear);
}

// No natural voice in mock mode: lib/speech/speech.js uses the browser's own.
export async function getSpeechAudio() {
  throw new ApiError(503, "speech_off", "No coaching voice in mock mode.");
}

// ------------------------------------------------------------------------------- clinic and care teams
//
// Mock mode: one demo clinic (mocks/clinic.js). Lee is its head and every mock patient's main clinician.
// Someone who accepts an invitation gets a profile with clinicRole, the role they were invited as.

const teamStore = mockStore("team", () => mockTeam());

const readTeam = () => teamStore.read();

const writeTeam = (data) => teamStore.write(data);

function mockCareTeam(clinic, patientId) {
  return (
    clinic.careTeams?.[patientId] ?? [
      { clinicianId: LEE_ID, firstName: "Lee", access: "full", isMain: true, addedAt: null },
    ]
  );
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

export async function getMyClinic() {
  const me = await mockClinician();
  return { ...MOCK_CLINIC, myRole: me.clinicRole };
}

export async function listClinicMembers() {
  await mockHead();
  const clinic = readClinic();
  const teams = MOCK_PATIENTS.filter((p) => !(clinic.transferred ?? []).includes(p.id)).map((p) =>
    mockCareTeam(clinic, p.id),
  );
  return readTeam()
    .members.map((m) => {
      const mine = teams.flatMap((t) => t.filter((x) => x.clinicianId === m.id));
      return { ...m, mainPatients: mine.filter((x) => x.isMain).length, totalPatients: mine.length };
    })
    .sort(
      (a, b) => (a.role === "head" ? 0 : 1) - (b.role === "head" ? 0 : 1) || a.firstName.localeCompare(b.firstName),
    );
}

export async function changeMemberRole(userId, role) {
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

export async function removeClinicMember(userId, reassign = {}) {
  await mockHead();
  const team = readTeam();
  const member = team.members.find((m) => m.id === userId);
  if (!member) throw NOT_FOUND();
  if (member.role === "head" && team.members.filter((m) => m.role === "head").length === 1) {
    throw new ApiError(409, "last_head", "A clinic needs at least one head. Make someone else a head first.");
  }
  const clinic = readClinic();
  const theirs = MOCK_PATIENTS.filter((p) =>
    mockCareTeam(clinic, p.id).some((m) => m.clinicianId === userId && m.isMain),
  ).map((p) => p.id);
  const missing = theirs.filter((id) => !reassign[id]);
  if (missing.length) {
    throw new ApiError(400, "reassign_needed", "Choose a new main clinician for each of their patients.", {
      patientIds: missing,
    });
  }
  clinic.careTeams = clinic.careTeams ?? {};
  for (const p of MOCK_PATIENTS) {
    const current = mockCareTeam(clinic, p.id);
    if (!current.some((m) => m.clinicianId === userId)) continue;
    let next = current.filter((m) => m.clinicianId !== userId);
    const newMain = reassign[p.id];
    if (newMain) {
      const person = team.members.find((m) => m.id === newMain);
      next = [
        {
          clinicianId: newMain,
          firstName: person.firstName,
          access: "full",
          isMain: true,
          addedAt: new Date().toISOString(),
        },
        ...next.filter((m) => m.clinicianId !== newMain),
      ];
    }
    clinic.careTeams[p.id] = next;
  }
  writeClinic(clinic);
  const invitesCancelled = team.invites.filter((i) => i.invitedBy?.id === userId && i.status === "open").length;
  team.invites = team.invites
    .map((i) => (i.invitedBy?.id === userId && i.status === "open" ? { ...i, status: "cancelled" } : i))
    .filter((i) => i.status !== "cancelled");
  team.members = team.members.filter((m) => m.id !== userId);
  writeTeam(team);
  return {
    id: userId,
    removedAt: new Date().toISOString(),
    patientsReassigned: theirs.length,
    codesExpired: 0,
    invitesCancelled,
  };
}

const maskInvite = (invite) => ({ ...invite, email: invite.email ? maskEmail(invite.email) : null });

export async function listClinicianInvites() {
  await mockHead();
  return readTeam()
    .invites.filter((i) => i.status === "open" || i.status === "expired")
    .map(maskInvite);
}

export async function inviteClinician({ firstName, email, role = "clinician" }) {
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
  const invite = {
    id: crypto.randomUUID(),
    firstName: firstName.trim(),
    role,
    status: "open",
    email: address,
    invitedBy: { id: me.id, firstName: me.first_name },
    createdAt: now.toISOString(),
    expiresAt: new Date(now.getTime() + 7 * 864e5).toISOString(),
    sentAt: now.toISOString(),
    sends: 1,
    delivery: "sent",
  };
  team.invites = [invite, ...team.invites];
  writeTeam(team);
  return maskInvite(invite);
}

export async function resendClinicianInvite(id) {
  await mockHead();
  const team = readTeam();
  const invite = team.invites.find((i) => i.id === id);
  if (!invite) throw new ApiError(404, "not_found", "No such invitation.");
  if (invite.sends >= 5) {
    throw new ApiError(
      429,
      "too_many_sends",
      "This invitation has been sent 5 times. Check the address, or cancel it and send a new one.",
    );
  }
  Object.assign(invite, { sends: invite.sends + 1, sentAt: new Date().toISOString(), delivery: "sent" });
  writeTeam(team);
  return maskInvite(invite);
}

export async function cancelClinicianInvite(id) {
  await mockHead();
  const team = readTeam();
  const invite = team.invites.find((i) => i.id === id);
  if (!invite) throw new ApiError(404, "not_found", "No such invitation.");
  team.invites = team.invites.filter((i) => i.id !== id);
  writeTeam(team);
  return { ...invite, status: "cancelled", email: null };
}

export async function getMyClinicianInvite() {
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]) return null;
  const invite = readTeam().invites.find((i) => i.email && i.email === signedInEmail());
  if (!invite) return null;
  return {
    id: invite.id,
    clinicName: MOCK_CLINIC.name,
    invitedByFirstName: invite.invitedBy?.firstName ?? null,
    role: invite.role,
    firstName: invite.firstName,
    status: new Date(invite.expiresAt) <= new Date() ? "expired" : invite.status,
    expiresAt: invite.expiresAt,
  };
}

export async function acceptClinicianInvite() {
  const { sub, data } = await mockSignedInProfile();
  const team = readTeam();
  const invite = team.invites.find((i) => i.email && i.email === signedInEmail());
  if (!invite) throw new ApiError(404, "no_invite", "There's no invitation for this email address.");
  if (data.profiles[sub]) {
    throw new ApiError(
      409,
      "use_work_email",
      "This email address already has a MoveMint account. Use your work email to join the clinic.",
    );
  }
  const profile = { id: crypto.randomUUID(), role: "clinician", first_name: invite.firstName, clinicRole: invite.role };
  data.profiles[sub] = profile;
  saveMockAccounts(data);
  team.invites = team.invites.filter((i) => i.id !== invite.id);
  team.members = [
    ...team.members,
    { id: profile.id, firstName: invite.firstName, role: invite.role, joinedAt: new Date().toISOString() },
  ];
  writeTeam(team);
  return profile;
}

export async function getCareTeam(patientId) {
  await mockClinician();
  return mockCareTeam(readClinic(), patientId);
}

export async function setCareTeam(patientId, members) {
  await mockHead();
  const mains = members.filter((m) => m.isMain);
  if (mains.length !== 1) throw new ApiError(400, "one_main_needed", "Choose exactly one main clinician.");
  if (mains[0].access !== "full")
    throw new ApiError(400, "main_needs_full_access", "The main clinician needs full access.");
  const names = Object.fromEntries(readTeam().members.map((m) => [m.id, m.firstName]));
  const clinic = readClinic();
  const before = Object.fromEntries(mockCareTeam(clinic, patientId).map((m) => [m.clinicianId, m.addedAt]));
  const next = members
    .map((m) => ({
      clinicianId: m.clinicianId,
      firstName: names[m.clinicianId],
      access: m.access,
      isMain: Boolean(m.isMain),
      addedAt: before[m.clinicianId] ?? new Date().toISOString(),
    }))
    .sort((a, b) => Number(b.isMain) - Number(a.isMain) || a.firstName.localeCompare(b.firstName));
  clinic.careTeams = { ...(clinic.careTeams ?? {}), [patientId]: next };
  writeClinic(clinic);
  return next;
}

export async function joinCareTeam(patientId) {
  const me = await mockHead();
  const clinic = readClinic();
  const current = mockCareTeam(clinic, patientId).filter((m) => m.clinicianId !== me.id);
  const next = [
    ...current,
    { clinicianId: me.id, firstName: me.first_name, access: "full", isMain: false, addedAt: new Date().toISOString() },
  ];
  clinic.careTeams = { ...(clinic.careTeams ?? {}), [patientId]: next };
  writeClinic(clinic);
  return next;
}

export async function getMyCareTeam() {
  const { sub, data } = await mockSignedInProfile();
  if (data.profiles[sub]?.tier === "free") return [];
  return [{ firstName: "Lee", isMain: true }];
}
