// A patient's Settings: who they are, how the app looks, their email, emergency contact, who has seen
// their information, adding a clinician, and deleting the account.
import { expect, signIn, test } from "./fixtures.js";

test("name, year of birth, time zone and text size are saved", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.pat.email);
  await page.goto("/settings");

  await page.getByRole("button", { name: "Change name" }).click();
  await page.getByRole("textbox", { name: "Your first name" }).fill("Patricia");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByText("Saved. We’ll call you Patricia.")).toBeVisible();

  await page.getByRole("button", { name: "Change year of birth" }).click();
  await page.getByRole("textbox", { name: "Year you were born" }).fill("1951");
  await page.getByRole("button", { name: "Save year of birth" }).click();

  await page.getByRole("button", { name: "Change time zone" }).click();
  await page.getByLabel("Choose your time zone").selectOption("America/Vancouver");
  await page.getByRole("button", { name: "Save", exact: true }).click();

  await page.getByRole("radio", { name: /Large$/ }).check({ force: true }); // a card around a hidden radio

  await page.reload();
  await expect(page.getByText("Patricia").first()).toBeVisible();
  await expect(page.getByText("1951").first()).toBeVisible();
  await expect(page.getByText(/Vancouver/).first()).toBeVisible();
  await expect(page.getByRole("radio", { name: /Large$/ })).toBeChecked();
});

test("a new email is confirmed with a code, then used to sign in", async ({ page, cognito, world }) => {
  const newEmail = `pat-new-${world.tag}@e2e.example`;
  await signIn(page, cognito, world.people.pat.email);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Change email" }).click();
  await page.getByRole("textbox", { name: "New email" }).fill(newEmail);
  await page.getByRole("button", { name: "Send me a code" }).click();
  await page
    .getByRole("textbox", { name: "Code from the email" })
    .fill(cognito.mailbox.lastCode(newEmail, "verify-email"));
  await page.getByRole("button", { name: "Change my email" }).click();
  await expect(page.getByText(newEmail).first()).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).first().click();
  await page.getByRole("button", { name: "Yes, sign me out" }).click();
  await signIn(page, cognito, newEmail);
  await expect(page).toHaveURL("/");
});

test("the emergency contact is removed and another added", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.pat.email);
  await page.goto("/settings/contact");
  await page.getByRole("button", { name: "Remove this contact" }).click();
  await page.getByRole("button", { name: "Yes, remove" }).click();

  await page.goto("/settings");
  await page.getByRole("link", { name: "Add someone to call" }).click();
  await page.getByRole("textbox", { name: "Their name" }).fill("Sam");
  await page.getByRole("textbox", { name: "Their phone number" }).fill("416-555-0123");
  await page.getByRole("textbox", { name: /Their email/ }).fill(`sam-${world.tag}@e2e.example`);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved. This is who we will show when you feel unwell.")).toBeVisible();
  await expect(page.getByText("Sam").first()).toBeVisible();
});

test("the patient sees that their clinician looked at their information", async ({
  page,
  cognito,
  world,
  otherPage,
}) => {
  const cole = await otherPage();
  await signIn(cole, cognito, world.people.cole.email);
  await cole.getByRole("link", { name: /^Pat\b/ }).click();
  await expect(cole).toHaveURL(/\/clinician\/patients\/.+/);

  await signIn(page, cognito, world.people.pat.email);
  await page.goto("/settings");
  await page.getByRole("link", { name: "Who has seen your information" }).click();
  await expect(page.getByRole("heading", { name: "Who has seen your information" })).toBeVisible();
  await expect(page.getByText(/Cole/).first()).toBeVisible();
});

test("a patient adds a clinician with the code they were given", async ({ page, cognito, world, otherPage }) => {
  await signIn(page, cognito, world.people.quinn.email);
  await page.goto("/settings/add-clinician");
  await page.getByRole("textbox", { name: "Code from your clinician" }).fill(world.code);
  await page.getByRole("button", { name: "Join" }).click();
  await expect(page).toHaveURL("/");

  const cole = await otherPage();
  await signIn(cole, cognito, world.people.cole.email);
  await expect(cole.getByRole("link", { name: /^Quinn\b/ })).toBeVisible();
});

test("deleting the account removes the login too, and signs out", async ({ page, cognito, world }) => {
  const { email } = world.people.pat;
  await signIn(page, cognito, email);
  await page.goto("/settings");
  await page.getByRole("link", { name: "Delete my account" }).click();
  await page.getByText("I understand that my account and information will be deleted for good").click();
  await page.getByRole("button", { name: "Delete my account" }).click();

  await expect(page).toHaveURL("/welcome");
  await expect(page.getByText("Your account and information were deleted")).toBeVisible();
  expect(cognito.deleted).toEqual([email]);
});
