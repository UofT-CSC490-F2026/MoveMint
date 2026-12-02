// A clinician's work: patient detail (notes, unwell reports, baselines), the plan editor, referral codes,
// inviting a patient by email, bulk reminders and where unwell alerts go.
import { db, expect, openPatient, signIn, startTapToCount, test } from "./fixtures.js";

test("an unwell report is acknowledged and a note added", async ({ page, cognito, world, otherPage }) => {
  const pat = await otherPage();
  await signIn(pat, cognito, world.people.pat.email);
  await startTapToCount(pat, "sit_to_stand");
  await pat.getByRole("button", { name: "I feel unwell" }).click();
  await expect(pat.getByRole("heading", { name: "Stop and sit down" })).toBeVisible();

  await openPatient(page, cognito, world.people.cole, "Pat");
  await page.getByRole("button", { name: "Acknowledge" }).click();
  await expect(page.getByText(/Acknowledged the report from/)).toBeVisible();

  await page.getByLabel("Add a note about Pat").fill("Rest this week, then try again.");
  await page.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByText("Note saved.")).toBeVisible();
  await expect(page.getByLabel("Notes, newest first")).toContainText("Rest this week, then try again.");
});

test("a plan change shows on the patient's Today", async ({ page, cognito, world, otherPage }) => {
  await openPatient(page, cognito, world.people.cole, "Pat");
  await page.getByRole("link", { name: "Change plan" }).click();
  await page.getByRole("button", { name: "Remove Side leg raises" }).click();
  await page.getByRole("button", { name: "Save plan" }).click();
  await expect(page).toHaveURL(/\/clinician\/patients\/[^/]+$/);

  const pat = await otherPage();
  await signIn(pat, cognito, world.people.pat.email);
  const plan = pat.getByRole("listitem").filter({ hasText: /Arm raises|Sit to stand|Side leg raises/ });
  await expect(plan.filter({ hasText: "Sit to stand" }).first()).toBeVisible();
  await expect(plan.filter({ hasText: "Side leg raises" })).toHaveCount(0);
});

// Approving a camera recording needs a real person in front of the camera (the fake webcam shows a test
// pattern), so this stops at the recording screen.
test("an exercise not introduced in clinic is locked until recorded", async ({ page, cognito, world, otherPage }) => {
  db("forget-baseline", world.people.pat.sub, "side_leg_raise");
  const pat = await otherPage();
  await signIn(pat, cognito, world.people.pat.email);
  await expect(pat.getByText("Side leg raises is not ready yet.")).toBeVisible();

  await openPatient(page, cognito, world.people.cole, "Pat");
  const baselines = page.getByRole("region", { name: "First session in clinic" });
  await expect(baselines).toContainText("Not introduced yet: locked at home");
  await baselines.getByRole("link", { name: "Practise with camera" }).click();
  await expect(page.getByRole("heading", { name: "Practise side leg raises with Pat" })).toBeVisible();
});

test("a referral code is made, then expired", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.cole.email);
  await page.getByRole("link", { name: "Referral codes" }).first().click();
  await page.getByRole("button", { name: "Create a code" }).click();
  await page.getByRole("button", { name: "Close" }).click();

  const rows = page.getByRole("row").filter({ hasText: "Unused" });
  await expect(rows).toHaveCount(2); // the world's code and the new one
  await rows
    .first()
    .getByRole("button", { name: /^Expire / })
    .click();
  await page.getByRole("button", { name: "Yes, expire" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Unused" })).toHaveCount(1);
});

test("a patient invited by email joins from the link", async ({ page, cognito, world, otherPage }) => {
  const email = `jo-${world.tag}@e2e.example`;
  await signIn(page, cognito, world.people.cole.email);
  await page.getByRole("link", { name: "Referral codes" }).first().click();
  await page.getByRole("button", { name: "Invite by email" }).click();
  await page.getByLabel("Their first name").fill("Jo");
  await page.getByLabel("Their email", { exact: true }).fill(email);
  await page.getByLabel("Their email again").fill(email);
  await page.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByText(/Invitation sent/)).toBeVisible();

  const jo = await otherPage();
  await jo.goto(`/join#invite=${db("invite-code", email).code}`);
  await expect(jo.getByRole("textbox", { name: "Your first name" })).toHaveValue("Jo");
  await jo.getByRole("button", { name: "Continue" }).click();
  await jo.getByRole("textbox", { name: "Year you were born" }).fill("1947");
  await jo.getByRole("button", { name: "Continue" }).click();
  await jo.getByRole("textbox", { name: "Email" }).fill(email);
  await jo.getByRole("button", { name: "Email me a code" }).click();
  await jo.getByRole("textbox", { name: "Code from the email" }).fill(cognito.mailbox.lastCode(email, "sign-up"));
  await jo.getByRole("button", { name: "Make my account" }).click();
  await expect(jo).toHaveURL("/");

  await page.goto("/clinician/patients");
  await expect(page.getByRole("link", { name: /^Jo\b/ })).toBeVisible();
});

test("a reminder is sent now to a patient picked on the list", async ({ page, cognito, world, otherPage }) => {
  const pat = await otherPage();
  await signIn(pat, cognito, world.people.pat.email);
  await pat.goto("/settings");
  await pat.getByLabel("Send me a daily reminder").check();
  await pat.getByRole("textbox", { name: "Your email" }).fill(world.people.pat.email);
  await pat.getByRole("button", { name: "Save reminder" }).click();
  await expect(pat.getByText(/We remind you at/)).toBeVisible();

  await signIn(page, cognito, world.people.cole.email);
  await page.getByRole("checkbox", { name: "Select Pat" }).check();
  await page.getByRole("button", { name: "Send reminder…" }).click();
  await page.getByRole("button", { name: "Yes, send 1 reminder" }).click();
  await expect(page.getByRole("status").filter({ hasText: /reminder/ })).toBeVisible();
});

test("unwell alerts go to the alert email the clinician chose", async ({ page, cognito, world, otherPage }) => {
  const alertEmail = `cole-alerts-${world.tag}@e2e.example`;
  await signIn(page, cognito, world.people.cole.email);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Change alert email" }).click();
  await page.getByLabel("Alert email", { exact: true }).fill(alertEmail);
  await page.getByLabel("Alert email again").fill(alertEmail);
  await page.getByRole("button", { name: "Save alert email" }).click();

  const pat = await otherPage();
  await signIn(pat, cognito, world.people.pat.email);
  await startTapToCount(pat, "sit_to_stand");
  await pat.getByRole("button", { name: "I feel unwell" }).click();
  await expect
    .poll(() => db("outbox", world.people.pat.sub).find((a) => a.recipient === "clinician")?.destination)
    .toBe(alertEmail);
});
