// @ts-check
/**
 * The rules of joining (pages/Join.jsx), as plain functions so they can be tested without rendering
 * (test/joinFlow.test.js). The current step lives in the address (?step=), so the browser's Back button
 * works; these decide which step that really is, what comes next, what's wrong with an answer, and where an
 * error from the server belongs.
 */
import { ApiError } from "@/api/index.js";
import { AuthFailure } from "@/auth/providers.js";

/** New patients: code → first name → year of birth → email → the code from the email. */
export const NEW_ACCOUNT_STEPS = ["code", "name", "born", "email", "verify"];
/** Someone signed in without a care team yet (not_registered): only what the care team's code needs. */
export const CODE_ONLY_STEPS = ["code", "name", "born"];
/**
 * A free account, no code (/join?flow=free): the self-check first, so someone who should see their doctor
 * stops before any account is made, then who they are, whether their recordings may improve MoveMint, and
 * the email. Signed in without an account yet (needsCode), the email steps are skipped.
 */
export const FREE_ACCOUNT_STEPS = [
  "redFlags",
  "fallen",
  "aid",
  "chairStand",
  "name",
  "born",
  "trainingConsent",
  "email",
  "verify",
];
/** Answered with Yes or No (values[step] is "yes" or "no"). */
export const QUESTION_STEPS = new Set(["redFlags", "fallen", "aid", "chairStand", "trainingConsent"]);
/** Skipped once the account exists. */
const ACCOUNT_STEPS = new Set(["email", "verify"]);
// Adults only, and nobody older than this (same limits as the backend): anything else is a typo.
const MIN_AGE = 18;
const MAX_AGE = 120;

export const normalizeCode = (value) => value.replace(/[\s-]/g, "").toUpperCase();

/** A problem with the year of birth, in plain words, or null when it's fine. */
export function birthYearProblem(value, now = new Date()) {
  if (!/^\d{4}$/.test(value)) return "Type the year you were born, with 4 numbers, like 1948.";
  const age = now.getFullYear() - Number(value);
  if (age < MIN_AGE) return "MoveMint is for adults. Check the year, or ask your care team.";
  if (age > MAX_AGE) return "Check the year you were born. It looks like 1948.";
  return null;
}

const isEmpty = (name, values) => {
  if (name === "verify") return false;
  return !(name === "code" ? normalizeCode(values.code) : values[name]?.trim?.());
};

/**
 * The step to show. One in the address that doesn't fit (a reload forgets what was typed) starts over at
 * the first unanswered step; coming back to confirm an email (resume) may go straight to "verify".
 */
export function currentStep({ requested, steps, values, accountReady, resume = false }) {
  const step = steps.includes(requested) ? requested : steps[0];
  const index = steps.indexOf(step);
  const unanswered = steps
    .slice(0, index)
    .find((name) => !(accountReady && ACCOUNT_STEPS.has(name)) && isEmpty(name, values));
  return unanswered && !(resume && step === "verify") ? unanswered : step;
}

/** The first step still to answer, other than making the account, or null when everything is answered. */
export function firstUnanswered(steps, values) {
  return steps.find((name) => !ACCOUNT_STEPS.has(name) && isEmpty(name, values)) ?? null;
}

/** A Yes here means no account: check with a doctor first. */
export const seeDoctorFirst = (step, answer) => step === "redFlags" && answer === "yes";

/** The self-check as the server takes it (api signUpFree). */
export const selfCheckOf = (values) => ({
  redFlags: values.redFlags === "yes",
  fallenLastYear: values.fallen === "yes",
  usesWalkingAid: values.aid === "yes",
  standsWithoutHands: values.chairStand === "yes",
});

/** The next step not already done (account steps are skipped once the account exists), or null: finish. */
export function nextStep(steps, step, accountReady) {
  return steps.slice(steps.indexOf(step) + 1).find((s) => !(accountReady && ACCOUNT_STEPS.has(s))) ?? null;
}

/** What's wrong with this step's answer, in plain words, or null. ("email" also needs looksLikeEmail.) */
export function stepProblem(step, values, looksLikeEmail) {
  const value = values[step]?.trim?.() ?? "";
  if (QUESTION_STEPS.has(step)) return ["yes", "no"].includes(value) ? null : "Choose Yes or No.";
  switch (step) {
    case "code": {
      const code = normalizeCode(values.code);
      if (!code) return "Type the code from your care team.";
      if (!/^[A-Z0-9]{8}$/.test(code))
        return "The code has 8 letters and numbers. Check the letter or email from your care team.";
      return null;
    }
    case "name":
      return value ? null : "Type your first name.";
    case "born":
      return birthYearProblem(value);
    case "email":
      if (!value) return "Type your email.";
      return looksLikeEmail(value) ? null : "Check your email. It looks like name@example.com.";
    case "verify":
      return /^\d{6}$/.test(value) ? null : "The code in the email has 6 numbers.";
    default:
      return null;
  }
}

const CODE_ERRORS = new Set(["invalid_code", "code_used", "code_expired"]);
const INVITE_STATUS = { code_used: "used", code_expired: "expired", invalid_code: "invalid" };
const SOMETHING_WRONG = "Something went wrong. Please try again.";

/**
 * Where an error from finishing sign-up belongs:
 *   { invite: status }        the emailed invite can't be used (show why)
 *   { doctor: true }          a red flag: check with a doctor first (the app stops before sending one)
 *   { step, message }         go back to that step and say what's wrong there
 *   { form, wrongEmail? }     say it on this screen
 */
export function finishProblem(error, { fromInvite }) {
  if (!(error instanceof ApiError)) return { form: error?.message || SOMETHING_WRONG };
  if (fromInvite && INVITE_STATUS[error.code]) return { invite: INVITE_STATUS[error.code] };
  if (error.code === "see_doctor_first") return { doctor: true };
  // Their account is made, with another email: only signing up again with the invited one helps.
  if (error.code === "invite_wrong_email") return { form: error.message, wrongEmail: true };
  if (CODE_ERRORS.has(error.code)) return { step: "code", message: error.message };
  if (error.code === "invalid_birth_year") return { step: "born", message: error.message };
  return { form: error.message || SOMETHING_WRONG };
}

/** Where a sign-in error belongs: next to the email code, or on the form (with "Sign in" when it helps). */
export function signInProblem(error) {
  if (!(error instanceof AuthFailure)) return { field: "form", message: error?.message || SOMETHING_WRONG };
  const field = { wrong_code: "verify", code_expired: "verify" }[error.code] ?? "form";
  return { field, message: error.message, signIn: error.code === "sign_in_to_finish" };
}
