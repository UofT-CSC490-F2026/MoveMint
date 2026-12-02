// The e2e test API: `test` with a fake Cognito on every page, a fresh clinic per test, and sign-in helpers.
import { execFileSync } from "node:child_process";
import { test as base, expect } from "@playwright/test";
import { BACKEND_ENV, E2E_DIR, PYTHON, REPO_ROOT } from "./env.js";
import { FakeCognito } from "./fake-cognito.js";

/** Runs e2e/db_helper.py against the e2e database and returns its JSON. */
export function db(command, ...args) {
  const out = execFileSync(PYTHON, [`${E2E_DIR}db_helper.py`, command, ...args], {
    cwd: REPO_ROOT,
    env: { ...process.env, ...BACKEND_ENV },
    encoding: "utf8",
  });
  return JSON.parse(out);
}

// The seed's demo clinic (backend/app/seed.py), for tests that only read.
export const SEED = {
  margaret: { email: "margaret@e2e.example", sub: "dev-margaret" },
  lee: { email: "lee@e2e.example", sub: "dev-clinician" },
};

/** Silent speech: each line "finishes" at once, so the coaching voice never plays through the speakers. */
function silenceSpeech() {
  window.speechSynthesis.speak = (utterance) => setTimeout(() => utterance.onend?.(new Event("end")), 0);
}

export const test = base.extend({
  context: async ({ context }, use) => {
    await context.addInitScript(silenceSpeech);
    await use(context);
  },
  cognito: async ({ context }, use) => {
    const cognito = new FakeCognito();
    for (const person of Object.values(SEED)) cognito.addUser(person);
    await cognito.install(context);
    await use(cognito);
  },
  /** A clinic of its own (db_helper.py make_world), its people already in the user pool. */
  world: async ({ cognito }, use) => {
    const world = db("world");
    for (const person of Object.values(world.people)) cognito.addUser(person);
    await use(world);
  },
  /** Opens a page for a second person: their own browser context (own storage), the same user pool. */
  otherPage: async ({ browser, cognito }, use) => {
    const contexts = [];
    await use(async () => {
      const context = await browser.newContext();
      contexts.push(context);
      await context.addInitScript(silenceSpeech);
      await cognito.install(context);
      return context.newPage();
    });
    await Promise.all(contexts.map((context) => context.close()));
  },
});

/** Signs in through the two screens, with the code from the mailbox, and waits for the first screen. */
export async function signIn(page, cognito, email) {
  await page.goto("/sign-in");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.getByLabel("Code from the email").fill(cognito.mailbox.lastCode(email, "sign-in"));
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).not.toHaveURL(/sign-in/);
}

/** Signs a clinician in and opens one patient's page from their list. */
export async function openPatient(page, cognito, clinician, firstName) {
  await signIn(page, cognito, clinician.email);
  await page.getByRole("link", { name: new RegExp(`^${firstName}\\b`) }).click();
  await expect(page).toHaveURL(/\/clinician\/patients\/[^/]+$/);
}

/** Ticks the safety check's items (the opt-in for the emergency contact is left alone) and goes on. */
export async function passSafetyCheck(page) {
  await expect(page.getByRole("heading", { name: "Before you start" })).toBeVisible();
  const items = page.getByRole("group", { name: "Tick each one when it is true" }).locator("label");
  for (const item of await items.all()) await item.click();
  await page.getByRole("button", { name: "I’m ready" }).click();
}

/** From the safety check to the counting screen, choosing tap-to-count at the camera step. */
export async function startTapToCount(page, exerciseId) {
  await page.goto(`/session/${exerciseId}`);
  await passSafetyCheck(page);
  await expect(page.getByRole("heading", { name: "How to do it" })).toBeVisible();
  await page.getByRole("button", { name: "I’m ready" }).click();
  await page.getByRole("button", { name: "I can’t use a camera" }).click();
  await expect(page.getByRole("button", { name: "I did one" })).toBeVisible();
}

export { expect };
