// An axe scan (WCAG 2.1 A and AA) of each main screen, in a real browser: colour contrast included.
import AxeBuilder from "@axe-core/playwright";
import { expect, openPatient, signIn, test } from "./fixtures.js";

async function expectNoViolations(page, path) {
  await page.goto(path);
  await expect(page.locator("main")).toBeVisible();
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0); // every loading state has finished
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(violations.map((v) => `${path}: ${v.id} (${v.nodes.length})`)).toEqual([]);
}

test("signed-out screens", async ({ page }) => {
  for (const path of ["/welcome", "/sign-in", "/join", "/join?flow=free", "/clinician-invite", "/help"]) {
    await expectNoViolations(page, path);
  }
});

test("patient screens", async ({ page, cognito, world }) => {
  await signIn(page, cognito, world.people.pat.email);
  for (const path of [
    "/",
    "/progress",
    "/settings",
    "/settings/contact",
    "/settings/history",
    "/session/sit_to_stand",
  ]) {
    await expectNoViolations(page, path);
  }
});

test("clinician screens", async ({ page, cognito, world }) => {
  await openPatient(page, cognito, world.people.hana, "Quinn");
  const detail = new URL(page.url()).pathname;
  for (const path of ["/clinician/patients", detail, `${detail}/plan`, "/clinician/codes", "/clinician/team"]) {
    await expectNoViolations(page, path);
  }
});
