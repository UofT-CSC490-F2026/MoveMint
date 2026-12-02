// A patient's day: an exercise counted by tapping, saved and seen on Progress and by their clinician;
// "I feel unwell", with the alerts it writes; the camera with a fake webcam.
import { db, expect, passSafetyCheck, signIn, startTapToCount, test } from "./fixtures.js";

test("tap-to-count: saved, on Progress, and seen by the clinician", async ({ page, cognito, world, otherPage }) => {
  await signIn(page, cognito, world.people.pat.email);
  await startTapToCount(page, "sit_to_stand");
  for (let rep = 0; rep < 10; rep += 1) await page.getByRole("button", { name: "I did one" }).click();
  await page.getByRole("button", { name: "Finish" }).click();

  await page.getByText("Just right").click();
  await page.getByRole("button", { name: "Save and go to Today" }).click();
  await expect(page).toHaveURL("/");
  await expect(page.getByRole("list").filter({ hasText: "Sit to stand" })).toContainText("Done");

  await page.getByRole("link", { name: "Progress" }).first().click();
  await expect(page.getByRole("heading", { name: "My progress" })).toBeVisible();
  await expect(page.getByText("Sit to stand").first()).toBeVisible();

  const cole = await otherPage();
  await signIn(cole, cognito, world.people.cole.email);
  await cole.getByRole("link", { name: /^Pat\b/ }).click();
  const saved = cole.getByLabel("Recent exercises, scrollable").getByRole("row").filter({ hasText: "Sit to stand" });
  await expect(saved).toContainText("Just right");
});

test("“I feel unwell” stops the exercise and alerts the clinician and contact", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.pat.email);
  await startTapToCount(page, "sit_to_stand");
  await page.getByRole("button", { name: "I feel unwell" }).click();

  await expect(page.getByRole("heading", { name: "Stop and sit down" })).toBeVisible();
  await expect(page.getByText("Dana")).toBeVisible();
  await expect
    .poll(() => db("outbox", world.people.pat.sub).map((a) => [a.recipient, a.destination, a.status]))
    .toEqual(
      expect.arrayContaining([
        ["clinician", world.people.cole.email, "logged"],
        ["emergency_contact", world.contactEmail, "logged"],
      ]),
    );
});

test.describe("the camera", () => {
  test.use({ permissions: ["camera"] }); // the fake webcam itself: playwright.config.js

  test("starts with a fake webcam and asks the patient to step into view", async ({ page, cognito, world }) => {
    await signIn(page, cognito, world.people.pat.email);
    await page.goto("/session/sit_to_stand");
    await passSafetyCheck(page);
    await page.getByRole("button", { name: "I’m ready" }).click(); // how to do it
    await page.getByRole("button", { name: "Turn on camera" }).click();
    // Chromium's fake camera shows a test pattern, not a person: MediaPipe finds nobody to count.
    await expect(page.locator("video")).toBeVisible({ timeout: 30_000 }); // MediaPipe loads first
    await expect(page.getByRole("button", { name: /tap-to-count instead/ })).toBeVisible();
  });
});
