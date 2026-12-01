// Accessibility checks (the senior-accessible-ui and clinician-dashboard-ux checklists, the parts a test can do):
// - every text/background colour pair in both themes meets WCAG AAA (7:1);
// - axe-core finds no violations on each screen (colour contrast is checked above instead: jsdom can't render).
// Still checked by hand: 200% zoom, real screen readers, touch target sizes on a device (see docs/frontend/settings-and-accessibility.md).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";
import { renderApp } from "./renderApp.jsx";
import { passSafetyCheck, startExercise } from "./sessionSteps.js";

const T = { timeout: 5000 };

// ------------------------------------------------------------------------------------------------ contrast

const css = readFileSync(resolve(__dirname, "../src/index.css"), "utf8");
function tokens(block) {
  return Object.fromEntries(
    [...block.matchAll(/--color-([a-z-]+):\s*(#[0-9a-f]{6})/gi)].map(([, name, hex]) => [name, hex]),
  );
}
const STANDARD = tokens(css.slice(css.indexOf("@theme"), css.indexOf("--text-body")));
const HIGH = { ...STANDARD, ...tokens(css.slice(css.indexOf('html[data-contrast="high"]'))) };

function luminance(hex) {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const ratio = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// [text, background] pairs the screens use.
const PAIRS = [
  ["ink", "ground"],
  ["ink-soft", "ground"],
  ["mint", "ground"],
  ["vermilion", "ground"],
  ["ground", "mint"],
  ["ground", "mint-deep"],
  ["ground", "ink"],
  ["ground", "vermilion"],
  ["ink", "ground-deep"],
  ["ink-soft", "ground-deep"],
  ["mint", "ground-deep"],
  ["ink", "mint-pale"],
  ["mint", "mint-pale"],
];

describe("colour contrast", () => {
  for (const [name, theme] of [
    ["standard", STANDARD],
    ["high contrast", HIGH],
  ]) {
    it(`${name}: every text colour is at least 7:1 on its background`, () => {
      const weak = PAIRS.map(([fg, bg]) => [`${fg} on ${bg}`, ratio(theme[fg], theme[bg])]).filter(([, r]) => r < 7);
      expect(weak.map(([pair, r]) => `${pair}: ${r.toFixed(2)}:1`)).toEqual([]);
    });
  }

  it("high contrast is never weaker than standard", () => {
    for (const [fg, bg] of PAIRS)
      expect(ratio(HIGH[fg], HIGH[bg])).toBeGreaterThanOrEqual(ratio(STANDARD[fg], STANDARD[bg]) - 0.01);
  });
});

// ---------------------------------------------------------------------------------------------- axe-core

// jsdom doesn't load the app's CSS. The two navs (top on wide screens, bottom on narrow ones) are never
// shown together; this one rule makes jsdom see the narrow layout, as a phone's screen reader would.
const style = document.createElement("style");
style.textContent = ".hidden { display: none; }";
document.head.append(style);

async function show(path, account) {
  return renderApp(path, { account: account });
}

async function violations(container) {
  const results = await axe.run(container, {
    rules: { "color-contrast": { enabled: false } }, // checked above; jsdom has no rendering
    resultTypes: ["violations"],
  });
  return results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`);
}

const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

const SCREENS = [
  ["Welcome", "/welcome", null, /Welcome/],
  ["Sign in", "/sign-in", null, /Welcome back/],
  ["Join with a code", "/join", null, /code/i],
  ["Free account self-check", "/join?flow=free", null, /Before you start/],
  ["Settings, free account", "/settings", "mock-june", "Settings"],
  ["Add your clinician", "/settings/add-clinician", "mock-june", "Add your clinician"],
  ["Help, signed out", "/help", null, "Help"],
  ["Today", "/", "mock-margaret", /Margaret/],
  ["Progress", "/progress", "mock-margaret", /progress/i],
  ["Help, signed in", "/help", "mock-margaret", "Help"],
  ["Emergency contact", "/settings/contact", "mock-margaret", /emergency contact|someone to call/i],
  ["Settings, patient", "/settings", "mock-margaret", "Settings"],
  ["Who has seen your information", "/settings/history", "mock-margaret", "Who has seen your information"],
  ["Delete account", "/settings/delete", "mock-margaret", "Delete your account"],
  ["Safety check", "/session/arm_abduction", "mock-margaret", /.+/],
  ["Patient list", "/clinician/patients", "mock-lee", "Your Patients"],
  ["Patient detail", "/clinician/patients/00000000-0000-4000-8000-000000000011", "mock-lee", "Margaret"],
  ["Change plan", "/clinician/patients/00000000-0000-4000-8000-000000000011/plan", "mock-lee", /Change/],
  ["Referral codes", "/clinician/codes", "mock-lee", /code/i],
  ["Settings, clinician", "/settings", "mock-lee", "Settings"],
  ["Team", "/clinician/team", "mock-lee", "Team"],
  ["Clinician invitation, signed out", "/clinician-invite", null, /Join your clinic/],
  [
    "Record baseline",
    "/clinician/patients/00000000-0000-4000-8000-000000000016/baseline/sit_to_stand",
    "mock-lee",
    /with Ruth/,
  ],
];

describe("axe finds no problems", () => {
  for (const [name, path, account, heading] of SCREENS) {
    it(name, async () => {
      const { container } = await show(path, account);
      await h1(heading);
      expect(await violations(container)).toEqual([]);
    });
  }

  it("a session: tap-to-count, the summary, and 'I feel unwell'", async () => {
    const user = userEvent.setup();
    const { container } = await show("/session/arm_abduction", "mock-margaret");
    await startExercise(user);
    await user.click(await screen.findByRole("button", { name: "I did one" }, T));
    expect(await violations(container)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Stop" }));
    await user.click(await screen.findByRole("button", { name: "Yes, stop" }, T));
    await screen.findByRole("button", { name: "Save and go to Today" }, T);
    expect(await violations(container)).toEqual([]);
  });

  it("How to do it: the picture has alt text and can be paused, showing a still frame", async () => {
    const user = userEvent.setup();
    const { container } = await show("/session/side_leg_raise", "mock-margaret");
    await passSafetyCheck(user);
    await h1("How to do it");
    const picture = screen.getByRole("img", { name: /lifts the leg on the left of the picture.*your left leg/ });
    expect(picture).toHaveAttribute("src", "/exercises/side_leg_raise-left.gif");
    expect(container.querySelector("source")).toHaveAttribute("media", "(prefers-reduced-motion: reduce)");
    expect(await violations(container)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Pause the picture" }));
    expect(picture).toHaveAttribute("src", "/exercises/side_leg_raise-left.png");
    await user.click(screen.getByRole("button", { name: "Play the picture" }));
    expect(picture).toHaveAttribute("src", "/exercises/side_leg_raise-left.gif");
  });

  it("the unwell screen", async () => {
    const user = userEvent.setup();
    const { container } = await show("/session/arm_abduction", "mock-margaret");
    await startExercise(user);
    await user.click(await screen.findByRole("button", { name: "I feel unwell" }, T));
    await h1("Stop and sit down");
    await screen.findByText(/We emailed/, {}, T);
    expect(await violations(container)).toEqual([]);
  });
});

describe("text size and colours", () => {
  it("apply at once, are remembered, and follow the computer's contrast until chosen", async () => {
    window.matchMedia = (query) => ({
      matches: query === "(prefers-contrast: more)",
      addEventListener() {},
      removeEventListener() {},
    });
    const { applyDisplay, readDisplay } = await import("@/lib/display.js");
    applyDisplay(readDisplay());
    expect(document.documentElement.dataset.contrast).toBe("high"); // the computer asks for more contrast

    const user = userEvent.setup();
    await show("/help", null);
    await h1("Help");
    expect(screen.getByRole("radio", { name: /^High contrast/ })).toBeChecked();
    expect(screen.getByText(/follows your computer’s contrast setting/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /^Largest$/ }));
    expect(document.documentElement.dataset.textSize).toBe("largest");
    expect(screen.getByText("Text size: Largest.")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /^Standard colours/ }));
    expect(document.documentElement.dataset.contrast).toBeUndefined();
    expect(JSON.parse(localStorage.getItem("movemint.display"))).toEqual({
      textSize: "largest",
      contrast: "standard",
      captions: null,
      skeleton: null,
      outline: null,
    });
    await user.click(screen.getByRole("radio", { name: /^Standard$/ }));
    expect(document.documentElement.dataset.textSize).toBeUndefined();
    delete window.matchMedia;
  });
});
