// lib/joinFlow.js: which step of joining shows, what's checked, and where errors go.
import { describe, expect, it } from "vitest";
import { ApiError } from "@/api/index.js";
import { AuthFailure } from "@/auth/providers.js";
import {
  CODE_ONLY_STEPS,
  FREE_ACCOUNT_STEPS,
  NEW_ACCOUNT_STEPS,
  birthYearProblem,
  currentStep,
  finishProblem,
  firstUnanswered,
  nextStep,
  seeDoctorFirst,
  selfCheckOf,
  signInProblem,
  stepProblem,
} from "@/lib/joinFlow.js";

const blank = { code: "", name: "", born: "", email: "", verify: "" };
const filled = { code: "ABCD2345", name: "Grace", born: "1950", email: "g@example.com", verify: "" };
const looksLikeEmail = (v) => v.includes("@");

describe("which step shows", () => {
  it("a step in the address that skips an unanswered one starts over there (a reload forgets answers)", () => {
    expect(currentStep({ requested: "email", steps: NEW_ACCOUNT_STEPS, values: blank, accountReady: false })).toBe(
      "code",
    );
    expect(currentStep({ requested: "email", steps: NEW_ACCOUNT_STEPS, values: filled, accountReady: false })).toBe(
      "email",
    );
    expect(currentStep({ requested: "nope", steps: NEW_ACCOUNT_STEPS, values: filled, accountReady: false })).toBe(
      "code",
    );
  });

  it("coming back to confirm an email goes straight to the email code", () => {
    expect(
      currentStep({ requested: "verify", steps: NEW_ACCOUNT_STEPS, values: blank, accountReady: false, resume: true }),
    ).toBe("verify");
  });

  it("once the account exists, its steps are skipped", () => {
    expect(nextStep(NEW_ACCOUNT_STEPS, "born", true)).toBeNull();
    expect(nextStep(NEW_ACCOUNT_STEPS, "born", false)).toBe("email");
    expect(nextStep(CODE_ONLY_STEPS, "name", false)).toBe("born");
  });
});

describe("what's checked", () => {
  it("each step says what's wrong in plain words", () => {
    expect(stepProblem("code", blank, looksLikeEmail)).toBe("Type the code from your care team.");
    expect(stepProblem("code", { code: "abc" }, looksLikeEmail)).toMatch(/8 letters and numbers/);
    expect(stepProblem("code", { code: "abcd-2345" }, looksLikeEmail)).toBeNull();
    expect(stepProblem("name", { name: "  " }, looksLikeEmail)).toBe("Type your first name.");
    expect(stepProblem("email", { email: "grace" }, looksLikeEmail)).toMatch(/name@example.com/);
    expect(stepProblem("verify", { verify: "12345" }, looksLikeEmail)).toMatch(/6 numbers/);
    expect(stepProblem("verify", { verify: "123456" }, looksLikeEmail)).toBeNull();
  });

  it("the year of birth: 4 numbers, an adult, and not a typo", () => {
    const now = new Date("2026-11-30");
    expect(birthYearProblem("48", now)).toMatch(/4 numbers/);
    expect(birthYearProblem("2015", now)).toMatch(/for adults/);
    expect(birthYearProblem("1890", now)).toMatch(/Check the year/);
    expect(birthYearProblem("1948", now)).toBeNull();
  });
});

describe("where errors go", () => {
  it("finishing: an unusable invite, a step to fix, or the form", () => {
    expect(finishProblem(new ApiError(400, "code_used", "Used."), { fromInvite: true })).toEqual({ invite: "used" });
    expect(finishProblem(new ApiError(400, "code_used", "Used."), { fromInvite: false })).toEqual({
      step: "code",
      message: "Used.",
    });
    expect(finishProblem(new ApiError(400, "invalid_birth_year", "Year?"), { fromInvite: false })).toEqual({
      step: "born",
      message: "Year?",
    });
    expect(finishProblem(new ApiError(403, "invite_wrong_email", "Other email."), { fromInvite: true })).toEqual({
      form: "Other email.",
      wrongEmail: true,
    });
    expect(finishProblem(new Error(""), { fromInvite: false }).form).toMatch(/Something went wrong/);
  });

  it("signing in: next to the email code, or on the form with a way to sign in", () => {
    expect(signInProblem(new AuthFailure("wrong_code", "No match."))).toMatchObject({
      field: "verify",
      message: "No match.",
    });
    expect(signInProblem(new AuthFailure("sign_in_to_finish", "Sign in."))).toMatchObject({
      field: "form",
      signIn: true,
    });
    expect(signInProblem(new Error("boom"))).toMatchObject({ field: "form", message: "boom" });
  });
});

describe("a free account", () => {
  const answers = { ...blank, redFlags: "no", fallen: "yes", aid: "no", chairStand: "yes", trainingConsent: "" };

  it("screens first, so a red flag stops before any account is made", () => {
    expect(FREE_ACCOUNT_STEPS.slice(0, 4)).toEqual(["redFlags", "fallen", "aid", "chairStand"]);
    expect(FREE_ACCOUNT_STEPS.indexOf("email")).toBeGreaterThan(FREE_ACCOUNT_STEPS.indexOf("trainingConsent"));
    expect(seeDoctorFirst("redFlags", "yes")).toBe(true);
    expect(seeDoctorFirst("redFlags", "no")).toBe(false);
    expect(seeDoctorFirst("fallen", "yes")).toBe(false);
  });

  it("each question needs a Yes or a No", () => {
    expect(stepProblem("fallen", { fallen: "" }, looksLikeEmail)).toBe("Choose Yes or No.");
    expect(stepProblem("fallen", { fallen: "no" }, looksLikeEmail)).toBeNull();
  });

  it("an unanswered question is where a reload starts over", () => {
    const values = { ...answers, aid: "" };
    expect(currentStep({ requested: "name", steps: FREE_ACCOUNT_STEPS, values, accountReady: false })).toBe("aid");
  });

  it("signed in without an account, the email steps are skipped and it finishes after the last question", () => {
    expect(nextStep(FREE_ACCOUNT_STEPS, "trainingConsent", true)).toBeNull();
    expect(firstUnanswered(FREE_ACCOUNT_STEPS, { ...answers, name: "June", born: "1950" })).toBe("trainingConsent");
    expect(
      firstUnanswered(FREE_ACCOUNT_STEPS, { ...answers, name: "June", born: "1950", trainingConsent: "no" }),
    ).toBeNull();
  });

  it("sends the answers as the server takes them", () => {
    expect(selfCheckOf(answers)).toEqual({
      redFlags: false,
      fallenLastYear: true,
      usesWalkingAid: false,
      standsWithoutHands: true,
    });
  });

  it("a red flag refused by the server goes to the doctor screen", () => {
    const error = new ApiError(422, "see_doctor_first", "Please check with your doctor.");
    expect(finishProblem(error, { fromInvite: false })).toEqual({ doctor: true });
  });
});
