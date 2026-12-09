// The real API: every call to the FastAPI backend under /api (backend/app). The mock version with the same
// exports is mocks/api.js; api/index.js picks one. JSDoc here describes each call for both.
import { ApiError, browserTimeZone, reportSignedOut } from "@/api/core.js";
import { getAccessToken, getIdToken } from "@/auth/tokens.js";
import { readFeedbackStream } from "@/lib/session/feedbackStream.js";
import { createCoachingTransport } from "@/lib/session/coachingTransport.js";
import { getExercise } from "@/data/exercises.js";
import { OFFLINE } from "@/copy/common.js";
import { DEMO_SELF_BASELINE } from "@/config.js";

const coachingTransport = createCoachingTransport();

const isBytes = (body) => body instanceof Uint8Array || body instanceof ArrayBuffer || body instanceof Blob;

/**
 * Every call to /api goes through here: the sign-in token, the body, and one way of reporting problems.
 * Resolves to the Response when it's ok (JSON, a stream or a file). Otherwise throws an ApiError: status 0
 * "network" when MoveMint can't be reached, or the backend's status, code and message. A cancel (signal)
 * is passed on as the AbortError it is. A 401 ends the sign-in, unless signOutOn401 is false.
 */
async function rawRequest(
  path,
  { method = "GET", body, headers = {}, signal, signOutOn401 = true, fallbackMessage = null } = {},
) {
  const token = await getAccessToken();
  signal?.throwIfAborted();
  let response;
  try {
    response = await fetch(path, {
      signal,
      method,
      headers: {
        ...(DEMO_SELF_BASELINE ? { "X-Demo-Self-Baseline": "true" } : {}),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...headers,
      },
      body: body === undefined ? undefined : typeof body === "string" || isBytes(body) ? body : JSON.stringify(body),
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error; // cancelled by the caller, not a network problem
    throw new ApiError(0, "network", OFFLINE);
  }
  if (!response.ok) {
    const { error: message, code, ...details } = await response.json().catch(() => ({}));
    const error = new ApiError(
      response.status,
      code ?? null,
      message ?? fallbackMessage ?? `Request failed (${response.status})`,
      details,
    );
    if (response.status === 401 && signOutOn401) reportSignedOut(error);
    throw error;
  }
  return response;
}

/** A JSON call to /api: the answer's body ({} when it has none). See rawRequest for errors. */
async function request(path, options) {
  const response = await rawRequest(path, options);
  return response.json().catch(() => ({}));
}

/** /api/patients/<id>, with the id made safe for a URL. */
const patientPath = (id) => `/api/patients/${encodeURIComponent(id)}`;

/**
 * Today's plan for the signed-in patient: { date, patient: { firstName }, plan: [{ id, exerciseId, target,
 * sets, side, position, load, restSeconds, daysOfWeek, minutes, status: "done" | "next" | "later" | "locked",
 * result? }] }: only the exercises scheduled that day, each with its prescription (lib/prescription.js). Real: GET /api/today (the patient's
 * own day). "locked": their care team hasn't introduced it in clinic yet, so it can't be done at home
 * (saving it is refused with code "needs_baseline"). ?state=someLocked or newPatient previews it; ?state=withSets
 * previews sets and a chosen side; ?state=planChanged an exercise on another day and "Your plan has changed".
 */
export async function getToday({ signal } = {}) {
  const today = await request("/api/today", { signal });
  if (DEMO_SELF_BASELINE) {
    let next = false;
    today.plan = today.plan.map((item) => {
      if (item.status === "done") return item;
      if (item.status === "locked" && !getExercise(item.exerciseId)?.camera) return item;
      const status = next ? "later" : "next";
      next = true;
      return { ...item, status };
    });
  }
  return today;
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
  return request("/api/results", { method: "POST", body: result });
}

/**
 * Record that the patient stopped because they felt unwell. Real: POST /api/alerts/unwell, which always
 * saves it. Resolves to { alertSent, careTeam: { clinicianFirstName } | null, emergencyContact | null }.
 * alertSent is false for now: the report is saved for the care team, but nobody is notified yet.
 */
export async function reportFall(report) {
  return request("/api/alerts/fall", { method: "POST", body: report, signal: AbortSignal.timeout(15000) });
}

export async function reportUnwell(report) {
  return request("/api/alerts/unwell", { method: "POST", body: report });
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
  if (DEMO_SELF_BASELINE) payload = { ...payload, demo_self_baseline: true };
  return request("/api/sessions", { method: "POST", ...(await recordingBody(payload)) });
}

export async function prepareCoaching(exerciseId) {
  return request("/api/coaching/prepare", {
    method: "POST",
    body: JSON.stringify({ exercise_id: exerciseId, camera_view: getExercise(exerciseId)?.camera?.view ?? "front" }),
  });
}

export async function streamCoaching(payload, { signal, onEvent }) {
  if (DEMO_SELF_BASELINE) payload = { ...payload, demo_self_baseline: true };
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const recording = await recordingBody(coachingTransport.payload(payload));
    let response;
    try {
      response = await rawRequest("/api/coaching", {
        method: "POST",
        signal,
        ...recording,
        fallbackMessage: "Coaching is unavailable.",
      });
    } catch (error) {
      // The server forgot this session's earlier frames (a restart): send them all again, once.
      if (
        attempt === 0 &&
        error instanceof ApiError &&
        error.status === 409 &&
        error.code === "coaching_context_expired"
      ) {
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

/** Patients: the zone their days follow. Clinicians: the zone their alert emails use. Real: GET /api/me/timezone. */
export async function getTimeZone() {
  return (await request("/api/me/timezone")).timezone;
}

/** Change it. Resolves to the saved zone. Real: PUT /api/me/timezone. */
export async function setTimeZone(timezone) {
  return (await request("/api/me/timezone", { method: "PUT", body: { timezone } })).timezone;
}

// --------------------------------------------------------------------------------- emergency contact

/** The patient's emergency contact { name, phone, relationship, email, notifyWhenUnwell } or null. Real: GET /api/me/emergency-contact. */
export async function getEmergencyContact({ signal } = {}) {
  return request("/api/me/emergency-contact", { signal });
}

/**
 * Save { name, phone, relationship?, email?, notifyWhenUnwell? }. notifyWhenUnwell: the patient agrees their
 * contact is told (by email; by text only when texts are on) when they say they feel unwell. Resolves to the
 * saved contact. Real: PUT /api/me/emergency-contact. ApiError invalid_email, or contact_email_needed when
 * they agree but the contact has no email (and texts are off).
 */
export async function saveEmergencyContact(contact) {
  return request("/api/me/emergency-contact", { method: "PUT", body: contact });
}

/** Remove the emergency contact. Real: DELETE /api/me/emergency-contact. */
export async function removeEmergencyContact() {
  return request("/api/me/emergency-contact", { method: "DELETE" });
}

// ---------------------------------------------------------------------------------------------- progress

/**
 * Planned vs done for each of the last `days` days (oldest first), totals, and a summary per exercise.
 * Real: GET /api/me/progress?days=N.
 */
export async function getProgress(days = 28, { signal } = {}) {
  return request(`/api/me/progress?days=${days}`, { signal });
}

// ------------------------------------------------------------------------------------------ accounts

/** Change the name MoveMint calls them (patients and clinicians). Resolves like getMe(). Real: PUT /api/me/name. */
export async function setMyName(firstName) {
  return request("/api/me/name", { method: "PUT", body: { firstName } });
}

/**
 * The signed-in person: { id, role: "patient" | "clinician", first_name, smsEnabled }, and for patients
 * tier ("free" | "care_team") and trainingConsent. Real: GET /api/me.
 */
export async function getMe() {
  return request("/api/me");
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
  const data = await request("/api/invites/lookup", { method: "POST", body: { code } });
  return { status: data.status, firstName: data.first_name, clinician: data.clinician };
}

/**
 * A patient who already has an account joins the clinician behind this code (back after being discharged,
 * or moving to another clinician). birthYear only if they never gave it (ApiError birth_year_needed).
 * Resolves like getMe(). Real: POST /api/me/referral-code.
 */
export async function redeemReferralCode({ referralCode, birthYear, shareHistory = true }) {
  // shareHistory: free accounts only; false ("Start fresh") shows the care team their history from now on.
  const body = {
    referral_code: referralCode,
    share_history: shareHistory,
    ...(birthYear ? { birth_year: birthYear } : {}),
  };
  return request("/api/me/referral-code", { method: "POST", body, headers: await idTokenHeader() });
}

/**
 * Finish a new patient's sign-up with their care team's code, first name and year of birth (only the year:
 * clinicians see the age to within a year). Sends this browser's time zone so "today"
 * is their day; if the server doesn't know that zone, it signs up without it (Toronto) rather than fail.
 * Real: POST /api/patients.
 */
export async function signUpPatient({ referralCode, firstName, birthYear }) {
  const body = { referral_code: referralCode, first_name: firstName, birth_year: birthYear };
  return postWithTimeZone("/api/patients", body, await idTokenHeader());
}

/**
 * A free account: no code and no care team. selfCheck: { redFlags, fallenLastYear, usesWalkingAid,
 * standsWithoutHands } (booleans), which choose their starter plan; trainingConsent: whether their recordings
 * may improve MoveMint. Resolves like getMe(). ApiError see_doctor_first for a red flag (the app never
 * sends one), too_many_signups. Real: POST /api/patients/self.
 */
export async function signUpFree({ firstName, birthYear, selfCheck, trainingConsent }) {
  const body = {
    first_name: firstName,
    birth_year: birthYear,
    self_check: {
      red_flags: selfCheck.redFlags,
      fallen_last_year: selfCheck.fallenLastYear,
      uses_walking_aid: selfCheck.usesWalkingAid,
      stands_without_hands: selfCheck.standsWithoutHands,
    },
    training_consent: trainingConsent,
  };
  return postWithTimeZone("/api/patients/self", body);
}

/** Free accounts: whether their recordings may improve MoveMint. Resolves like getMe(). Real: PUT /api/me/training-consent. */
export async function setTrainingConsent(trainingConsent) {
  return request("/api/me/training-consent", { method: "PUT", body: { trainingConsent } });
}

/**
 * A sign-up POST with this browser's time zone, so "today" is their day; if the server doesn't know that zone
 * (422), it signs up without it (Toronto) rather than fail.
 */
async function postWithTimeZone(path, body, headers = {}) {
  const timezone = browserTimeZone();
  if (!timezone) return request(path, { method: "POST", body, headers });
  try {
    return await request(path, { method: "POST", body: { ...body, timezone }, headers });
  } catch (error) {
    if (error instanceof ApiError && error.status === 422 && error.code !== "see_doctor_first")
      return request(path, { method: "POST", body, headers });
    throw error;
  }
}

// ----------------------------------------------------------------------------------------- clinician

/**
 * Own patients, most urgent first: { asOf, windowDays, patients: [...] }. Each has previous7Days and a
 * trend ("up" / "down" / "steady" / null), and status (active / paused / discharged). Real: GET /api/patients.
 */
export async function listPatients({ signal } = {}) {
  return request("/api/patients", { signal });
}

/**
 * Who would get a reminder now, and who won't and why. Sends nothing. Resolves to
 * { asOf, notifyMode, willSend: [{ id, firstName, channel, exercises, minutes }], skipped: [{ id, firstName, reason }] };
 * reason is no_reminder | paused | discharged | nothing_today | reminded_today | not_found.
 * Real: POST /api/reminders/bulk/preview.
 */
export async function previewBulkReminders(patientIds) {
  return request("/api/reminders/bulk/preview", { method: "POST", body: { patientIds } });
}

/**
 * Send each chosen patient their daily reminder now (everyone is checked again first). Resolves to
 * { asOf, notifyMode, results: [{ id, firstName, channel, outcome: sent | failed | not_sent }], skipped, counts }.
 * Real: POST /api/reminders/bulk.
 */
export async function sendBulkReminders(patientIds) {
  return request("/api/reminders/bulk", { method: "POST", body: { patientIds } });
}

/**
 * Mark one unwell report as seen. Resolves to { report, unacknowledgedUnwell }; repeating it keeps the first
 * acknowledgement. Real: POST /api/patients/{id}/unwell-reports/{reportId}/acknowledge.
 */
export async function acknowledgeUnwellReport(patientId, reportId) {
  const path = `${patientPath(patientId)}/unwell-reports/${encodeURIComponent(reportId)}/acknowledge`;
  return request(path, { method: "POST" });
}

/**
 * Each exercise over time, week by week (Monday first, oldest first, this week last; every week listed):
 * { from, to, timezone, weeks, exercises: [{ exerciseId, unit: "reps" | "seconds", perSide, weeks: [{ weekStart,
 * sessions, sets, total, perSet, bestSet, sides: { left, right } | null, loadKg }] }] }. A week with nothing
 * saved has sessions 0 and null values. Real: GET /api/patients/{id}/exercise-trends?weeks=N.
 */
export async function getExerciseTrends(id, weeks = 12, { signal } = {}) {
  return request(`${patientPath(id)}/exercise-trends?weeks=${weeks}`, { signal });
}

/** One patient: plan, progress, recent results, unwell reports. Real: GET /api/patients/{id}?days=N. */
export async function getPatientDetail(id, days = 28, { signal } = {}) {
  return request(`${patientPath(id)}?days=${days}`, { signal });
}

// ----------------------------------------------------------------------------------------- baselines

/**
 * Each exercise in the patient's plan (then any others), approved or needed:
 * { neededReps: 3, cameraExercises, exercises: [{ exerciseId, camera, status, baseline }] }.
 * Real: GET /api/patients/{id}/baselines.
 */
export async function getBaselines(patientId) {
  return request(`${patientPath(patientId)}/baselines`);
}

/**
 * Upload a session recorded in clinic as a candidate baseline (same payload as uploadSession). Resolves to
 * the processing summary plus baselineCheck { usableReps, needed, ok }. It isn't the baseline until
 * approveBaseline(). Real: POST /api/patients/{id}/baseline-sessions.
 */
export async function uploadBaselineSession(patientId, payload) {
  return request(`${patientPath(patientId)}/baseline-sessions`, { method: "POST", ...(await recordingBody(payload)) });
}

/**
 * Approve a baseline, replacing the current one for that exercise. Camera exercises: { exerciseId, sessionId,
 * note? } (a recording from uploadBaselineSession with enough usable reps); others: { exerciseId, note? }
 * (done together in clinic). Resolves to the baseline. Real: POST /api/patients/{id}/baselines.
 */
export async function approveBaseline(patientId, body) {
  return request(`${patientPath(patientId)}/baselines`, { method: "POST", body });
}

/**
 * Set the plan from startDate on: { items: [{ exerciseId, target: { reps } | { seconds }, minutes, sets?, side?,
 * position?, load?, restSeconds?, daysOfWeek? }], startDate? }. Each item comes back with every field.
 * Real: PUT /api/patients/{id}/plan.
 */
export async function savePlan(id, plan) {
  return request(`${patientPath(id)}/plan`, { method: "PUT", body: plan });
}

/**
 * Add a note on a patient (1–2000 characters). Notes can't be edited or deleted. Resolves to the note
 * { id, body, createdAt, author }. Real: POST /api/patients/{id}/notes.
 */
export async function addNote(patientId, body) {
  return request(`${patientPath(patientId)}/notes`, { method: "POST", body: { body } });
}

/** The clinician's referral codes, newest first. Real: GET /api/referral-codes. */
export async function listReferralCodes({ signal } = {}) {
  return request("/api/referral-codes", { signal });
}

/** A new code that works for daysValid days (1–90). Real: POST /api/referral-codes. */
export async function createReferralCode(daysValid = 14) {
  return request("/api/referral-codes", { method: "POST", body: { days_valid: daysValid } });
}

/**
 * Email a new code to a patient: { firstName, email, daysValid }. Resolves to the code like
 * listReferralCodes() rows, with invite { first_name, email, delivery: "sent" | "logged" | "not_sent" |
 * "failed", sent_at, sends }. ApiError invalid_email, invites_not_configured. Real: POST /api/invites.
 */
export async function createInvite({ firstName, email, daysValid = 14 }) {
  return request("/api/invites", { method: "POST", body: { first_name: firstName, email, days_valid: daysValid } });
}

/** Email the same invite again (5 sends at most: ApiError too_many_sends). Real: POST /api/invites/{code}/resend. */
export async function resendInvite(code) {
  return request(`/api/invites/${encodeURIComponent(code)}/resend`, { method: "POST" });
}

/** Stop an unused code from working (for an invite: cancel it, and forget the address). Real: POST /api/referral-codes/{code}/expire. */
export async function expireReferralCode(code) {
  return request(`/api/referral-codes/${encodeURIComponent(code)}/expire`, { method: "POST" });
}

// ------------------------------------------------------------------------------------- access history

/**
 * Who viewed or changed one patient's data, newest first: [{ id, at, action, what, actor: { id, role,
 * firstName }, detail }]. Reading it is itself recorded. Real: GET /api/patients/{id}/audit.
 */
export async function getPatientAudit(patientId, { signal } = {}) {
  return request(`${patientPath(patientId)}/audit`, { signal });
}

/** Who looked at or changed the signed-in patient's information. Real: GET /api/me/audit. */
export async function getMyAudit({ signal } = {}) {
  return request("/api/me/audit", { signal });
}

// --------------------------------------------------------------------------------------- daily reminder

/** { enabled, time: "09:00", channel: "email" | "sms", destination }. Real: GET /api/me/reminder. */
export async function getReminder() {
  return request("/api/me/reminder");
}

/**
 * Save the reminder ({ enabled: false } turns it off). Resolves to the saved reminder. Real: PUT /api/me/reminder.
 * ApiError sms_disabled for a text reminder while texts are off (GET /api/me smsEnabled).
 */
export async function saveReminder(reminder) {
  return request("/api/me/reminder", { method: "PUT", body: reminder });
}

// --------------------------------------------------------------------------------------------- lifecycle

/** Pause, resume or discharge one of the clinician's patients. Resolves to { status, statusChangedAt, statusReason }. */
export async function setPatientStatus(patientId, action, reason) {
  return request(`${patientPath(patientId)}/${action}`, {
    method: "POST",
    body: action === "resume" ? {} : { reason: reason?.trim() || null },
  });
}

/** The other clinicians in the clinic, to move a patient to: [{ id, firstName }]. Real: GET /api/clinicians. */
export async function listClinicians() {
  return request("/api/clinicians");
}

/** Move a patient to another clinician; the current one loses access. Real: POST /api/patients/{id}/transfer. */
export async function transferPatient(patientId, clinicianId) {
  return request(`${patientPath(patientId)}/transfer`, { method: "POST", body: { clinicianId } });
}

/** Everything MoveMint holds about the signed-in patient, as one object. Real: GET /api/me/export. */
export async function exportMyData() {
  return request("/api/me/export");
}

/** Delete the signed-in patient's account and data (the access log is kept). Real: DELETE /api/me. */
export async function deleteMyAccount() {
  return request("/api/me", { method: "DELETE", body: { confirm: "DELETE" } });
}

// ---------------------------------------------------------------------------------------------- display

/** Save display choices to the account: { textSize?, contrast?, captions? } (null = not chosen). Real: PUT /api/me/display. */
export async function saveDisplaySettings(settings) {
  return request("/api/me/display", { method: "PUT", body: settings });
}

// ------------------------------------------------------------------------------------- clinician alerts

/** Where the signed-in clinician's unwell alerts go: { email } (null: none, so alerts aren't emailed). Real: GET /api/me/alert-email. */
export async function getAlertEmail() {
  return request("/api/me/alert-email");
}

/** Change it. Resolves to { email } as saved. Real: PUT /api/me/alert-email (checked and audit-logged there). */
export async function setAlertEmail(email) {
  return request("/api/me/alert-email", { method: "PUT", body: { email } });
}

// ------------------------------------------------------------------------------------------ year of birth

/** The signed-in patient's { birthYear, age } (both null if not given). Real: GET /api/me/birth-year. */
export async function getMyBirthYear() {
  return request("/api/me/birth-year");
}

/** Add or change it. Resolves to { birthYear, age }; ApiError invalid_birth_year with a plain message. Real: PUT /api/me/birth-year. */
export async function setMyBirthYear(birthYear) {
  return request("/api/me/birth-year", { method: "PUT", body: { birthYear } });
}

/** A clinician adds or fixes a patient's year of birth. Resolves to { birthYear, age }. Real: PUT /api/patients/{id}/birth-year. */
export async function setPatientBirthYear(patientId, birthYear) {
  return request(`${patientPath(patientId)}/birth-year`, { method: "PUT", body: { birthYear } });
}

/**
 * The coaching voice: `text` spoken by the backend's natural voice (Amazon Polly), as an MP3 Blob.
 * Throws an ApiError when it can't (code "speech_off" when the backend has it turned off); the caller
 * then uses the browser's own voice (lib/speech/speech.js). Mock mode has no server voice.
 */
export async function getSpeechAudio(text, { signal } = {}) {
  // Not signed out on a 401: a missed clip falls back to the browser voice, and the next real call signs them out.
  const response = await rawRequest("/api/speech", { method: "POST", body: { text }, signal, signOutOn401: false });
  return response.blob();
}

// ------------------------------------------------------------------------------- clinic and care teams
//
// Mock mode: one demo clinic (mocks/clinic.js). Lee is its head and every mock patient's main clinician.
// Someone who accepts an invitation gets a profile with clinicRole, the role they were invited as.

/** The clinic and the signed-in clinician's role in it: { id, name, myRole }. ApiError no_clinic when they have
 * none (removed). Real: GET /api/clinic. */
export async function getMyClinic() {
  return request("/api/clinic");
}

/** Heads: everyone in the clinic, heads first: [{ id, firstName, role, joinedAt, mainPatients, totalPatients }].
 * Real: GET /api/clinic/members. */
export async function listClinicMembers({ signal } = {}) {
  return request("/api/clinic/members", { signal });
}

/** Heads: make someone a head or a clinician. ApiError last_head. Real: PATCH /api/clinic/members/{id}. */
export async function changeMemberRole(userId, role) {
  return request(`/api/clinic/members/${encodeURIComponent(userId)}`, { method: "PATCH", body: { role } });
}

/**
 * Heads: take someone out of the clinic. reassign: { patientId: newMainClinicianId } for every patient they're
 * main clinician for (ApiError reassign_needed with details.patientIds otherwise). Their unused codes expire
 * and the invitations they sent are cancelled. Real: POST /api/clinic/members/{id}/remove.
 */
export async function removeClinicMember(userId, reassign = {}) {
  return request(`/api/clinic/members/${encodeURIComponent(userId)}/remove`, { method: "POST", body: { reassign } });
}

/** Heads: invitations not yet accepted or cancelled, newest first. Real: GET /api/clinic/invites. */
export async function listClinicianInvites({ signal } = {}) {
  return request("/api/clinic/invites", { signal });
}

/** Heads: invite someone by email ({ firstName, email, role: "clinician" | "head" }). ApiError invalid_email,
 * invite_open, patient_invite_open or already_member. Real: POST /api/clinic/invites. */
export async function inviteClinician({ firstName, email, role = "clinician" }) {
  return request("/api/clinic/invites", { method: "POST", body: { firstName, email, role } });
}

/** Heads: email it again (at most 5 sends). Real: POST /api/clinic/invites/{id}/resend. */
export async function resendClinicianInvite(id) {
  return request(`/api/clinic/invites/${encodeURIComponent(id)}/resend`, { method: "POST" });
}

/** Heads: cancel an invitation; its address is forgotten. Real: DELETE /api/clinic/invites/{id}. */
export async function cancelClinicianInvite(id) {
  return request(`/api/clinic/invites/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/**
 * Someone signed in without a MoveMint account: the clinician invitation for their verified email, or null.
 * { id, clinicName, invitedByFirstName (null when MoveMint sent it), role, firstName, status: "open" | "expired",
 * expiresAt }. Real: GET /api/me/clinician-invite (with the ID token, for the email).
 */
export async function getMyClinicianInvite() {
  return request("/api/me/clinician-invite", { headers: await idTokenHeader() });
}

/** Accept it: become a clinician in that clinic. Resolves like getMe(). ApiError no_invite, invite_expired or
 * use_work_email. Real: POST /api/me/clinician-invite/accept. */
export async function acceptClinicianInvite() {
  return request("/api/me/clinician-invite/accept", { method: "POST", headers: await idTokenHeader() });
}

/** The patient's care team, main clinician first: [{ clinicianId, firstName, access, isMain, addedAt }].
 * Real: GET /api/patients/{id}/care-team. */
export async function getCareTeam(patientId) {
  return request(`${patientPath(patientId)}/care-team`);
}

/**
 * Heads: the whole care team, [{ clinicianId, access: "full" | "view", isMain }], exactly one main clinician with
 * full access. Resolves like getCareTeam. Real: PUT /api/patients/{id}/care-team.
 */
export async function setCareTeam(patientId, members) {
  return request(`${patientPath(patientId)}/care-team`, { method: "PUT", body: members });
}

/** Heads: add themselves with full access, so they can change the patient's care. Real: POST .../care-team/me. */
export async function joinCareTeam(patientId) {
  return request(`${patientPath(patientId)}/care-team/me`, { method: "POST" });
}

/** Patients: who looks after them, by first name, main clinician first: [{ firstName, isMain }].
 * Real: GET /api/me/care-team. */
export async function getMyCareTeam() {
  return request("/api/me/care-team");
}
