// Settings: the unwell alert email (clinicians), Help pointing there, and no password or sign-in app
// sections (everyone signs in with an email code). Mock mode, then the real /api calls.
import axe from "axe-core";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const T = { timeout: 5000 };

// As in a11y.test.jsx: jsdom has no CSS, so hide the wide-screen nav like a phone would (one "Main" nav).
const style = document.createElement("style");
style.textContent = ".hidden { display: none; }";
document.head.append(style);
async function show(path, account) {
  return renderApp(path, { account: account });
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);
const region = (name) => screen.findByRole("region", { name }, T);
async function noAxeProblems(container) {
  const results = await axe.run(container, {
    rules: { "color-contrast": { enabled: false } },
    resultTypes: ["violations"],
  });
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

describe("finding Settings", () => {
  it("is in the nav for patients and clinicians", async () => {
    await show("/", "mock-margaret");
    await h1(/Margaret/);
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    expect(
      within(nav)
        .getAllByRole("link")
        .map((l) => l.textContent),
    ).toEqual(["Today", "Progress", "Settings", "Help"]);
  });

  it("patients: Help keeps the unwell advice and points to Settings", async () => {
    const user = userEvent.setup();
    await show("/help", "mock-margaret");
    await h1("Help");
    expect(screen.queryByRole("region", { name: "Daily reminder" })).toBeNull();
    // The header has its own Sign out; Help itself has none (account choices live in Settings).
    expect(within(screen.getByRole("main")).queryByRole("button", { name: "Sign out" })).toBeNull();
    await user.click(screen.getByRole("link", { name: "Go to Settings" }));
    await h1("Settings");
    for (const name of ["Daily reminder", "Your time zone", "Your email", "Your information", "Sign out"]) {
      expect(await region(name)).toBeInTheDocument();
    }
    expect(screen.queryByRole("region", { name: "Unwell alerts" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Your password" })).toBeNull();
  });

  it("clinicians see their own sections, not the patient ones", async () => {
    await show("/settings", "mock-lee");
    await h1("Settings");
    for (const name of ["Unwell alerts", "Your email", "Sign out"]) {
      expect(await region(name)).toBeInTheDocument();
    }
    expect(screen.queryByRole("region", { name: "Daily reminder" })).toBeNull();
    for (const name of ["Your password", "Your sign-in app"]) expect(screen.queryByRole("region", { name })).toBeNull();
  });

  it("clinicians: Help is about their job, not the patient advice", async () => {
    const { container } = await show("/help", "mock-lee");
    await h1("Help");
    expect(await region("When a patient reports feeling unwell")).toBeInTheDocument();
    for (const name of ["1. Add a patient", "3. Introduce each exercise in clinic", "4. Check who needs follow-up"]) {
      expect(screen.getByRole("region", { name })).toBeInTheDocument();
    }
    expect(screen.queryByRole("region", { name: "If you feel unwell" })).toBeNull();
    expect(screen.getByRole("link", { name: "Go to Referral codes" })).toHaveAttribute("href", "/clinician/codes");
    expect(screen.getByRole("link", { name: "Back to Patients" })).toBeInTheDocument();
    await noAxeProblems(container);
  });

  it("old Help links still work", async () => {
    await show("/help/history", "mock-margaret");
    expect(await h1("Who has seen your information")).toBeInTheDocument();
  });

  it("old emergency contact link opens it under Settings", async () => {
    await show("/help/contact", "mock-margaret");
    expect(await h1("Your emergency contact")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Settings" })).toBeInTheDocument();
  });
});

describe("Settings groups", () => {
  it("patients: groups in order, listed on the page, with the emergency contact under Safety", async () => {
    await show("/settings", "mock-margaret");
    await h1("Settings");
    const groups = [
      "How MoveMint looks",
      "About you",
      "Safety",
      "Your exercises",
      "Your care team",
      "Privacy",
      "Sign out",
    ];
    const contents = screen.getByRole("navigation", { name: "On this page" });
    expect(
      within(contents)
        .getAllByRole("link")
        .map((l) => l.textContent),
    ).toEqual(groups);
    expect(
      screen
        .getAllByRole("heading", { level: 2 })
        .map((h) => h.textContent)
        .slice(1),
    ).toEqual(groups);
    const safety = await region("Safety");
    expect(await within(safety).findByRole("link", { name: "416-555-0142" }, T)).toBeInTheDocument();
    expect(within(safety).getByRole("heading", { level: 3, name: "Your emergency contact" })).toBeInTheDocument();
    expect(
      within(await region("Your exercises")).getByRole("heading", { level: 3, name: "Daily reminder" }),
    ).toBeInTheDocument();
  });

  it("a link in the list moves to its group; Back to the top returns", async () => {
    const user = userEvent.setup();
    await show("/settings", "mock-margaret");
    await h1("Settings");
    const contents = screen.getByRole("navigation", { name: "On this page" });
    expect(within(contents).getByRole("link", { name: "How MoveMint looks" })).toHaveAttribute(
      "aria-current",
      "location",
    );
    await user.click(within(contents).getByRole("link", { name: "About you" }));
    expect(screen.getByRole("heading", { level: 2, name: "About you" })).toHaveFocus();
    expect(within(contents).getByRole("link", { name: "About you" })).toHaveAttribute("aria-current", "location");
    expect(within(contents).getByRole("link", { name: "How MoveMint looks" })).not.toHaveAttribute("aria-current");
    await user.click(within(await region("About you")).getByRole("link", { name: "Back to the top" }));
    expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toHaveFocus();
  });

  it("clinicians: their own groups", async () => {
    await show("/settings", "mock-lee");
    await h1("Settings");
    const contents = screen.getByRole("navigation", { name: "On this page" });
    expect(
      within(contents)
        .getAllByRole("link")
        .map((l) => l.textContent),
    ).toEqual(["Alerts", "About you", "How MoveMint looks", "Sign out"]);
    expect(screen.queryByRole("region", { name: "Safety" })).toBeNull();
  });

  it("signed out: no Settings, so text size stays on Help", async () => {
    await show("/settings", null);
    await h1(/Welcome/);
    sessionStorage.clear();
  });
});

describe("unwell alert email (mock)", () => {
  it("shows where alerts go; changing it needs the address twice", async () => {
    const user = userEvent.setup();
    const { container } = await show("/settings", "mock-lee");
    const section = await region("Unwell alerts");
    expect(await within(section).findByText("lee@clinic.example", {}, T)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Change alert email" }));
    const field = within(section).getByLabelText("Alert email");
    expect(field).toHaveFocus();
    await noAxeProblems(container);
    await user.clear(field);
    await user.type(field, "lee@clinic");
    await user.click(within(section).getByRole("button", { name: "Save alert email" }));
    expect(within(section).getByText("Type a full email address, like name@clinic.ca.")).toBeInTheDocument();
    await user.type(field, ".ca");
    await user.type(within(section).getByLabelText("Alert email again"), "lee@clinic.com");
    await user.click(within(section).getByRole("button", { name: "Save alert email" }));
    expect(within(section).getByText("This doesn’t match. Type the email again.")).toBeInTheDocument();
    await user.clear(within(section).getByLabelText("Alert email again"));
    await user.type(within(section).getByLabelText("Alert email again"), "LEE@clinic.ca");
    await user.click(within(section).getByRole("button", { name: "Save alert email" }));
    expect(
      await within(section).findByText("Saved. Unwell alerts now go to lee@clinic.ca.", {}, T),
    ).toBeInTheDocument();
    expect(within(section).getByText("lee@clinic.ca")).toBeInTheDocument();
  });

  it("warns plainly when there is no alert email", async () => {
    sessionStorage.setItem("movemint.mock.alertEmail", "null");
    await show("/settings", "mock-lee");
    const section = await region("Unwell alerts");
    expect(
      await within(section).findByText(/you won’t be emailed when a patient feels unwell/, {}, T),
    ).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Add alert email" })).toBeInTheDocument();
  });
});

function cognito(replies, { role = "clinician" } = {}) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_COGNITO_REGION", "ca-central-1");
  vi.stubEnv("VITE_COGNITO_CLIENT_ID", "client-1");
  sessionStorage.setItem(
    "movemint.auth",
    JSON.stringify({
      accessToken: "at0",
      refreshToken: "rt0",
      expiresAt: Date.now() + 3600_000,
      email: "lee@example.com",
    }),
  );
  const calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url, init = {}) => {
      if (url.startsWith("/api/")) {
        calls.push({ api: `${init.method ?? "GET"} ${url}`, body: init.body && JSON.parse(init.body) });
        if (url === "/api/me")
          return new Response(JSON.stringify({ id: "c1", role, first_name: "Lee" }), { status: 200 });
        if (url === "/api/me/alert-email") {
          return new Response(init.body ?? JSON.stringify({ email: "lee@clinic.example" }), { status: 200 });
        }
        return new Response("{}", { status: 404 });
      }
      const action = init.headers?.["X-Amz-Target"]?.split(".").pop();
      calls.push({ action, body: JSON.parse(init.body) });
      const replyFor = replies[action] ?? [400, {}];
      const [status, reply] = Array.isArray(replyFor[0]) ? replyFor.shift() : replyFor;
      return new Response(JSON.stringify(reply), { status });
    }),
  );
  return calls;
}

describe("Cognito and /api", () => {
  it("alert email: GET, then PUT { email }", async () => {
    const calls = cognito({});
    const user = userEvent.setup();
    await show("/settings");
    const section = await region("Unwell alerts");
    await within(section).findByText("lee@clinic.example", {}, T);
    await user.click(within(section).getByRole("button", { name: "Change alert email" }));
    await user.clear(within(section).getByLabelText("Alert email"));
    await user.type(within(section).getByLabelText("Alert email"), "alerts@clinic.ca");
    await user.type(within(section).getByLabelText("Alert email again"), "alerts@clinic.ca");
    await user.click(within(section).getByRole("button", { name: "Save alert email" }));
    await within(section).findByText("Saved. Unwell alerts now go to alerts@clinic.ca.", {}, T);
    expect(calls.find((c) => c.api === "PUT /api/me/alert-email").body).toEqual({ email: "alerts@clinic.ca" });
  });
});
