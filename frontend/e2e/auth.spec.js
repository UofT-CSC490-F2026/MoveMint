// Signing in with an email code, signing out, the idle timeout, and who may open which screen.
import { expect, signIn, test } from "./fixtures.js";

async function askForCode(page, email) {
  await page.goto("/sign-in");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
}

async function typeCode(page, code) {
  await page.getByLabel("Code from the email").fill(code);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test("a patient signs in with the emailed code and lands on Today", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.pat.email);
  await expect(page).toHaveURL("/");
  await expect(page.getByRole("heading", { name: /Pat/ })).toBeVisible();
});

test("a clinician lands on their patient list", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.cole.email);
  await expect(page).toHaveURL("/clinician/patients");
  await expect(page.getByRole("link", { name: /^Pat\b/ })).toBeVisible();
});

test("a wrong code says so, and the right one still works", async ({ page, cognito, world }) => {
  const { email } = world.people.pat;
  await askForCode(page, email);
  await typeCode(page, "00000000");
  await expect(page.getByText("That code didn't match")).toBeVisible();
  await typeCode(page, cognito.mailbox.lastCode(email));
  await expect(page).toHaveURL("/");
});

test("an expired code asks for a new one", async ({ page, cognito, world }) => {
  const { email } = world.people.pat;
  await askForCode(page, email);
  cognito.expireCode(email);
  await typeCode(page, cognito.mailbox.lastCode(email));
  await expect(page.getByText("That code has run out")).toBeVisible();
});

test("a code that stopped working is replaced with “Send a new code”", async ({ page, cognito, world }) => {
  const { email } = world.people.pat;
  await askForCode(page, email);
  const first = cognito.mailbox.lastCode(email);
  cognito.endSessions(email);
  await typeCode(page, first);
  await expect(page.getByText("doesn't work any more")).toBeVisible();

  await page.getByRole("button", { name: "Send a new code" }).click();
  await expect(page.getByText(`We sent a new code to ${email}`)).toBeVisible();
  await typeCode(page, cognito.mailbox.lastCode(email));
  await expect(page).toHaveURL("/");
});

test("an unknown email gets a code step, but no code matches", async ({ page, cognito }) => {
  await askForCode(page, "nobody@e2e.example");
  await typeCode(page, "12345678");
  await expect(page.getByText("That code didn't match")).toBeVisible();
  expect(cognito.mailbox.messages).toHaveLength(0);
});

test("signing out asks first, then lands on Welcome", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.pat.email);
  await page.getByRole("button", { name: "Sign out" }).first().click();
  await page.getByRole("button", { name: "Yes, sign me out" }).click();
  await expect(page).toHaveURL("/welcome");
  await expect(page.getByText("You are signed out.")).toBeVisible();
  await page.goto("/progress");
  await expect(page).toHaveURL("/welcome");
});

test("after a while without use, a warning, then sign-out", async ({ page, cognito, world }) => {
  await page.clock.install();
  await signIn(page, cognito, world.people.pat.email);

  await page.clock.fastForward("13:30");
  const warning = page.getByRole("alertdialog", { name: "Are you still there?" });
  await expect(warning).toBeVisible();
  await warning.getByRole("button", { name: "Keep me signed in" }).click();
  await expect(warning).toBeHidden();

  await page.clock.fastForward("15:30");
  await expect(page).toHaveURL("/welcome");
  await expect(page.getByText("not used for a while")).toBeVisible();
});

test.describe("screens are only for the people they're for", () => {
  test("signed out: sent to Welcome", async ({ page }) => {
    for (const path of ["/", "/progress", "/settings", "/clinician/patients", "/clinician/team"]) {
      await page.goto(path);
      await expect(page).toHaveURL("/welcome");
    }
  });

  test("a patient can't open clinician screens", async ({ page, cognito, world }) => {
    await signIn(page, cognito, world.people.pat.email);
    for (const path of ["/clinician/patients", "/clinician/codes", "/clinician/team"]) {
      await page.goto(path);
      await expect(page).toHaveURL("/");
    }
  });

  test("a clinician can't open patient screens or the clinic's team", async ({ page, cognito, world }) => {
    await signIn(page, cognito, world.people.cole.email);
    for (const path of ["/", "/progress", "/settings/contact", "/clinician/team"]) {
      await page.goto(path);
      await expect(page).toHaveURL("/clinician/patients");
    }
    await expect(page.getByRole("link", { name: "Team" })).toHaveCount(0);
  });

  test("the head of the clinic manages its team", async ({ page, cognito, world }) => {
    await signIn(page, cognito, world.people.hana.email);
    await page.getByRole("link", { name: "Team" }).first().click();
    await expect(page).toHaveURL("/clinician/team");
  });
});
