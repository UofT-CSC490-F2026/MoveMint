// Joining: a care team's code, an emailed invite, an existing account joining a care team, a free account.
import { db, expect, signIn, test } from "./fixtures.js";

/** Answers the step on screen: types into its field and presses its button. */
async function answer(page, label, value, button = "Continue") {
  await page.getByRole("textbox", { name: label, exact: true }).fill(value);
  await page.getByRole("button", { name: button }).click();
}

/** The email steps every new account ends with: the address, then the 6-digit code emailed to it. */
async function makeAccount(page, cognito, email) {
  await answer(page, "Email", email, "Email me a code");
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await answer(page, "Code from the email", cognito.mailbox.lastCode(email, "sign-up"), "Make my account");
}

test("a new patient joins with their care team's code", async ({ page, cognito, world }) => {
  const email = `new-${world.tag}@e2e.example`;
  await page.goto("/join");
  await answer(page, "Code from your care team", world.code.toLowerCase());
  await answer(page, "Your first name", "Rosa");
  await answer(page, "Year you were born", String(new Date().getFullYear() - 10));
  await expect(page.getByText("MoveMint is for adults")).toBeVisible();
  await answer(page, "Year you were born", "1949");
  await makeAccount(page, cognito, email);

  await expect(page).toHaveURL("/");
  await expect(page.getByRole("heading", { name: /Rosa/ })).toBeVisible();
});

test("an expired code sends them back to the code step, keeping the rest", async ({ page, cognito, world }) => {
  const expired = db("code", world.people.cole.sub, "expired").code;
  const email = `late-${world.tag}@e2e.example`;
  await page.goto("/join");
  await answer(page, "Code from your care team", expired);
  await answer(page, "Your first name", "Ines");
  await answer(page, "Year you were born", "1952");
  await makeAccount(page, cognito, email);

  await expect(page.getByText("This code has expired")).toBeVisible();
  await answer(page, "Code from your care team", world.code);
  await expect(page.getByRole("textbox", { name: "Your first name" })).toHaveValue("Ines");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("textbox", { name: "Year you were born" })).toHaveValue("1952");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL("/");
  await expect(page.getByRole("heading", { name: /Ines/ })).toBeVisible();
});

test("a used code says so", async ({ page, cognito, world }) => {
  const used = db("code", world.people.cole.sub, "used").code;
  await page.goto("/join");
  await answer(page, "Code from your care team", used);
  await answer(page, "Your first name", "Omar");
  await answer(page, "Year you were born", "1950");
  await makeAccount(page, cognito, `used-${world.tag}@e2e.example`);
  await expect(page.getByText("This code has already been used")).toBeVisible();
});

test("an emailed invite that was used or ran out says so straight away", async ({ page, world }) => {
  for (const [state, heading] of [
    ["used", "This invitation has already been used"],
    ["expired", "This invitation has run out"],
  ]) {
    await page.goto("about:blank"); // a link from an email opens a new page, not a hash change
    await page.goto(`/join#invite=${db("code", world.people.cole.sub, state).code}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
});

test("a patient with an account joins another clinician's care team", async ({ page, cognito, world, otherPage }) => {
  await signIn(page, cognito, world.people.quinn.email);
  await page.goto(`/join#invite=${world.code}`);
  await expect(page.getByRole("heading", { name: /^Join .*care team$/ })).toBeVisible();
  await page.getByRole("button", { name: "Join" }).click();
  await expect(page).toHaveURL("/");

  const cole = await otherPage();
  await signIn(cole, cognito, world.people.cole.email);
  await expect(cole.getByRole("link", { name: /^Quinn\b/ })).toBeVisible();
});

test.describe("a free account, without a code", () => {
  test("the self-check, then the account", async ({ page, cognito, world }) => {
    const email = `free-${world.tag}@e2e.example`;
    await page.goto("/sign-in");
    await page.getByRole("link", { name: "Create a free account" }).click();
    await page.getByRole("button", { name: "No, none of these" }).click();
    await page.getByRole("button", { name: "No", exact: true }).click(); // fallen in the last year
    await page.getByRole("button", { name: "No", exact: true }).click(); // walker or cane
    await page.getByRole("button", { name: "Yes", exact: true }).click(); // stands without hands
    await answer(page, "Your first name", "Faye");
    await answer(page, "Year you were born", "1955");
    await page.getByRole("button", { name: "No, thank you" }).click(); // recordings for training
    await makeAccount(page, cognito, email);

    await expect(page).toHaveURL("/");
    await expect(page.getByRole("heading", { name: /Faye/ })).toBeVisible();
  });

  test("a red flag stops before any account is made", async ({ page, cognito }) => {
    await page.goto("/join?flow=free");
    await page.getByRole("button", { name: "Yes, one or more" }).click();
    await expect(page.getByRole("heading", { name: "Please talk to your doctor first" })).toBeVisible();
    expect(cognito.calls).not.toContain("SignUp");
  });
});
