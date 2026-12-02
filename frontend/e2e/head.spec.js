// The head of a clinic: inviting and removing clinicians, care teams, and what view-only and
// not-on-the-care-team access allow.
import { expect, openPatient, signIn, test } from "./fixtures.js";

test("an invited clinician accepts and starts with no patients", async ({ page, cognito, world, otherPage }) => {
  const email = `kai-${world.tag}@e2e.example`;
  await signIn(page, cognito, world.people.hana.email);
  await page.goto("/clinician/team");
  const form = page.getByRole("form", { name: "Invite a clinician" });
  await form.getByLabel("First name").fill("Kai");
  await form.getByLabel("Work email").fill(email);
  await form.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByRole("button", { name: "Cancel the invitation to Kai" })).toBeVisible();

  const kai = await otherPage();
  await kai.goto("/clinician-invite");
  await kai.getByLabel("Work email").fill(email);
  await kai.getByRole("button", { name: "Email me a code" }).click();
  await kai.getByLabel("Code from the email").fill(cognito.mailbox.lastCode(email, "sign-up"));
  await kai.getByRole("button", { name: "Continue" }).click();
  await kai.getByRole("button", { name: "Accept and continue" }).click();
  await expect(kai.getByRole("heading", { name: `Welcome to ${world.clinic}` })).toBeVisible();
  await kai.getByRole("button", { name: "Go to my patients" }).click();
  await expect(kai.getByText("No patients yet.")).toBeVisible();
});

test("removing a clinician hands their patients to someone else", async ({ page, cognito, world, otherPage }) => {
  await signIn(page, cognito, world.people.hana.email);
  await page.goto("/clinician/team");
  await page.getByRole("button", { name: "Remove Cole from the clinic" }).click();
  await page.getByLabel("New main clinician for Pat").selectOption({ label: "Hana" });
  await page.getByRole("button", { name: "Remove Cole", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove Cole from the clinic" })).toHaveCount(0);

  await page.goto("/clinician/patients");
  await expect(page.getByRole("link", { name: /^Pat\b/ })).toBeVisible();
  const cole = await otherPage();
  await signIn(cole, cognito, world.people.cole.email);
  await expect(cole).toHaveURL("/no-clinic");
});

test("the head changes a patient's care team", async ({ page, cognito, world }) => {
  await openPatient(page, cognito, world.people.hana, "Pat");
  await page.getByRole("button", { name: "Change care team" }).click();
  await page.getByRole("group", { name: "Change Pat’s care team" }).getByLabel("Vi’s access").selectOption("full");
  await page.getByRole("button", { name: "Save care team" }).click();
  await expect(page.getByRole("group", { name: "Change Pat’s care team" })).toBeHidden();
  const team = page.getByRole("region", { name: "Care team" }).getByRole("listitem");
  await expect(team.filter({ hasText: "Full access" })).toContainText("Vi");
});

test("view-only access can't change the plan", async ({ page, cognito, world }) => {
  await openPatient(page, cognito, world.people.vi, "Pat");
  await expect(page.getByRole("button", { name: "Change plan" })).toBeDisabled();
  await expect(page.getByRole("link", { name: "Change plan" })).toHaveCount(0);
});

test("a head not on the care team sees the patient, and can join the team", async ({ page, cognito, world }) => {
  await openPatient(page, cognito, world.people.hana, "Pat");
  await expect(page.getByRole("link", { name: "Change plan" })).toHaveCount(0);
  await page.getByRole("button", { name: "Add me to the care team" }).click();
  await expect(page.getByRole("link", { name: "Change plan" })).toBeVisible();
});

test("a clinician in another clinic can't open the patient", async ({ page, cognito, world }) => {
  await signIn(page, cognito, "lee@e2e.example"); // the seed's clinic
  await page.goto(`/clinician/patients/${world.people.pat.id}`);
  await expect(page.getByRole("link", { name: "Change plan" })).toHaveCount(0);
  await expect(page.getByText("Pat", { exact: true })).toHaveCount(0);
});
