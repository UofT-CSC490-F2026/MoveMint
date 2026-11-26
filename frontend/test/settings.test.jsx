// Settings: change password (everyone), unwell alert email and a new sign-in app (clinicians), and Help
// pointing there. Mock mode, then the real calls: Cognito for password and MFA, /api for the alert email.
import axe from "axe-core";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };

// As in a11y.test.jsx: jsdom has no CSS, so hide the wide-screen nav like a phone would (one "Main" nav).
const style = document.createElement("style");
style.textContent = ".hidden { display: none; }";
document.head.append(style);
async function show(path, account) {
  if (account) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: `mock:${account}` }));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);
const region = (name) => screen.findByRole("region", { name }, T);
async function noAxeProblems(container) {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } }, resultTypes: ["violations"] });
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

describe("finding Settings", () => {
  it("is in the nav for patients and clinicians", async () => {
    await show("/", "mock-margaret");
    await h1(/Margaret/);
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Today", "My Progress", "Settings", "Help"]);
  });

  it("patients: Help keeps the unwell advice and points to Settings", async () => {
    const user = userEvent.setup();
    await show("/help", "mock-margaret");
    await h1("Help");
    expect(screen.queryByRole("region", { name: "Daily reminder" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    await user.click(screen.getByRole("link", { name: "Go to Settings" }));
    await h1("Settings");
    for (const name of ["Daily reminder", "Your time zone", "Your password", "Your information", "Sign out"]) {
      expect(await region(name)).toBeInTheDocument();
    }
    expect(screen.queryByRole("region", { name: "Unwell alerts" })).toBeNull();
  });

  it("clinicians see their own sections, not the patient ones", async () => {
    await show("/settings", "mock-lee");
    await h1("Settings");
    for (const name of ["Unwell alerts", "Your password", "Your sign-in app", "Sign out"]) {
      expect(await region(name)).toBeInTheDocument();
    }
    expect(screen.queryByRole("region", { name: "Daily reminder" })).toBeNull();
  });

  it("old Help links still work", async () => {
    await show("/help/history", "mock-margaret");
    expect(await h1("Who has seen your information")).toBeInTheDocument();
  });

  it("signed out: no Settings, so text size stays on Help", async () => {
    await show("/settings", null);
    await h1(/Welcome/);
    sessionStorage.clear();
  });
});

describe("change password (mock)", () => {
  it("checks the fields, then changes it; the new password works at sign-in", async () => {
    const user = userEvent.setup();
    const { container } = await show("/settings", "mock-margaret");
    const section = await region("Your password");
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    expect(within(section).getByLabelText("Current password")).toHaveFocus();
    await noAxeProblems(container);
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    expect(within(section).getByText("Type your current password.")).toBeInTheDocument();
    await user.type(within(section).getByLabelText("Current password"), "old password 1");
    await user.type(within(section).getByLabelText("New password"), "short");
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    expect(within(section).getByText("Use at least 10 characters.")).toBeInTheDocument();
    await user.clear(within(section).getByLabelText("New password"));
    await user.type(within(section).getByLabelText("New password"), "a brand new password");
    await user.type(within(section).getByLabelText("New password again"), "a brand new passw0rd");
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    expect(within(section).getByText("This doesn’t match the new password. Type it again.")).toBeInTheDocument();
    expect(within(section).getByLabelText("New password again")).toHaveFocus();
    await user.clear(within(section).getByLabelText("New password again"));
    await user.type(within(section).getByLabelText("New password again"), "a brand new password");
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    expect(await within(section).findByText(/Your password was changed/, {}, T)).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Change password" })).toHaveFocus();
    const { loadMockAccounts } = await import("../src/mocks/accountStore.js");
    expect(loadMockAccounts().accounts["margaret@example.com"]).toMatchObject({ password: "a brand new password", anyPassword: false });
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
    expect(await within(section).findByText("Saved. Unwell alerts now go to lee@clinic.ca.", {}, T)).toBeInTheDocument();
    expect(within(section).getByText("lee@clinic.ca")).toBeInTheDocument();
  });

  it("warns plainly when there is no alert email", async () => {
    sessionStorage.setItem("movemint.mock.alertEmail", "null");
    await show("/settings", "mock-lee");
    const section = await region("Unwell alerts");
    expect(await within(section).findByText(/you won’t be emailed when a patient feels unwell/, {}, T)).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Add alert email" })).toBeInTheDocument();
  });
});

describe("new sign-in app (mock)", () => {
  it("checks it's them, shows the key, then switches after the new app's code", async () => {
    const user = userEvent.setup();
    const { container } = await show("/settings", "mock-lee");
    const section = await region("Your sign-in app");
    expect(within(section).getByText("Lost your phone?")).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Use a new sign-in app" }));
    expect(within(section).getByLabelText("Your password")).toHaveFocus();
    await user.click(within(section).getByRole("button", { name: "Continue" }));
    expect(within(section).getByText("Type your password.")).toBeInTheDocument();
    await user.type(within(section).getByLabelText("Your password"), "a long password");
    await user.type(within(section).getByLabelText("6-digit code from your current app"), "12a34");
    expect(within(section).getByLabelText("6-digit code from your current app")).toHaveValue("1234");
    await user.click(within(section).getByRole("button", { name: "Continue" }));
    expect(within(section).getByText("Type the 6 numbers your current app shows, with no spaces.")).toBeInTheDocument();
    await user.type(within(section).getByLabelText("6-digit code from your current app"), "56");
    await user.click(within(section).getByRole("button", { name: "Continue" }));
    expect(await within(section).findByText("Step 2 of 2: add MoveMint to your new app", {}, T)).toHaveFocus();
    expect(within(section).getByText("KRSX G5CT MVRX EZLU KN2X AZLS ONSW C3TE")).toBeInTheDocument();
    expect(within(section).getByText("Until this step is done, your old app keeps working.")).toBeInTheDocument();
    await noAxeProblems(container);
    await user.type(within(section).getByLabelText("6-digit code from your new app"), "654321");
    await user.click(within(section).getByRole("button", { name: "Switch to the new app" }));
    expect(await within(section).findByText(/From now on, use the code from your new app/, {}, T)).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------------------------ real

function cognito(replies, { role = "clinician" } = {}) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_COGNITO_REGION", "ca-central-1");
  vi.stubEnv("VITE_COGNITO_CLIENT_ID", "client-1");
  sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "at0", refreshToken: "rt0",
    expiresAt: Date.now() + 3600_000, email: "lee@example.com" }));
  const calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    if (url.startsWith("/api/")) {
      calls.push({ api: `${init.method ?? "GET"} ${url}`, body: init.body && JSON.parse(init.body) });
      if (url === "/api/me") return new Response(JSON.stringify({ id: "c1", role, first_name: "Lee" }), { status: 200 });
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
  }));
  return calls;
}

describe("Cognito and /api", () => {
  it("ChangePassword with their token; a wrong current password is said plainly", async () => {
    const calls = cognito({ ChangePassword: [[400, { __type: "NotAuthorizedException" }], [200, {}]] });
    const user = userEvent.setup();
    await show("/settings");
    const section = await region("Your password");
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    await user.type(within(section).getByLabelText("Current password"), "not my password");
    await user.type(within(section).getByLabelText("New password"), "a brand new password");
    await user.type(within(section).getByLabelText("New password again"), "a brand new password");
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    expect(await within(section).findByText("That isn't your current password. Check it and try again.", {}, T))
      .toBeInTheDocument();
    expect(within(section).getByLabelText("Current password")).toHaveFocus();
    await user.click(within(section).getByRole("button", { name: "Change password" }));
    await within(section).findByText(/Your password was changed/, {}, T);
    expect(calls.filter((c) => c.action === "ChangePassword").at(-1).body).toEqual({ AccessToken: "at0",
      PreviousPassword: "not my password", ProposedPassword: "a brand new password" });
  });

  it("new app: signs in again with password + current code, then associates, verifies and prefers it", async () => {
    const calls = cognito({
      InitiateAuth: [200, { ChallengeName: "SOFTWARE_TOKEN_MFA", Session: "s1" }],
      RespondToAuthChallenge: [[400, { __type: "CodeMismatchException" }],
        [200, { AuthenticationResult: { AccessToken: "at1", RefreshToken: "rt1", ExpiresIn: 3600 } }]],
      AssociateSoftwareToken: [200, { SecretCode: "ABCDEFGHIJKLMNOP" }],
      VerifySoftwareToken: [[400, { __type: "EnableSoftwareTokenMFAException" }], [200, { Status: "SUCCESS" }]],
      SetUserMFAPreference: [200, {}],
    });
    const user = userEvent.setup();
    await show("/settings");
    const section = await region("Your sign-in app");
    await user.click(within(section).getByRole("button", { name: "Use a new sign-in app" }));
    await user.type(within(section).getByLabelText("Your password"), "a long password");
    await user.type(within(section).getByLabelText("6-digit code from your current app"), "111111");
    await user.click(within(section).getByRole("button", { name: "Continue" }));
    expect(await within(section).findByText(/That code didn't match/, {}, T)).toBeInTheDocument();
    expect(within(section).getByLabelText("6-digit code from your current app")).toHaveFocus();
    await user.click(within(section).getByRole("button", { name: "Continue" }));
    expect(await within(section).findByText("ABCD EFGH IJKL MNOP", {}, T)).toBeInTheDocument();
    await user.type(within(section).getByLabelText("6-digit code from your new app"), "222222");
    await user.click(within(section).getByRole("button", { name: "Switch to the new app" }));
    expect(await within(section).findByText(/Check the key was typed exactly/, {}, T)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Switch to the new app" }));
    await within(section).findByText(/From now on, use the code from your new app/, {}, T);

    const cognitoCalls = calls.filter((c) => c.action);
    expect(cognitoCalls.map((c) => c.action)).toEqual(["InitiateAuth", "RespondToAuthChallenge", "InitiateAuth",
      "RespondToAuthChallenge", "AssociateSoftwareToken", "VerifySoftwareToken", "VerifySoftwareToken", "SetUserMFAPreference"]);
    expect(cognitoCalls[0].body).toEqual({ ClientId: "client-1", AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: "lee@example.com", PASSWORD: "a long password" } });
    expect(cognitoCalls[3].body.ChallengeResponses).toEqual({ USERNAME: "lee@example.com", SOFTWARE_TOKEN_MFA_CODE: "111111" });
    // From here on, the fresh token from signing in again.
    expect(cognitoCalls[4].body).toEqual({ AccessToken: "at1" });
    expect(cognitoCalls[6].body).toEqual({ AccessToken: "at1", UserCode: "222222", FriendlyDeviceName: "MoveMint" });
    expect(cognitoCalls[7].body).toEqual({ AccessToken: "at1",
      SoftwareTokenMfaSettings: { Enabled: true, PreferredMfa: true } });
  });

  it("a wrong password at step 1 is said plainly", async () => {
    cognito({ InitiateAuth: [400, { __type: "NotAuthorizedException" }] });
    const user = userEvent.setup();
    await show("/settings");
    const section = await region("Your sign-in app");
    await user.click(within(section).getByRole("button", { name: "Use a new sign-in app" }));
    await user.type(within(section).getByLabelText("Your password"), "wrong");
    await user.type(within(section).getByLabelText("6-digit code from your current app"), "111111");
    await user.click(within(section).getByRole("button", { name: "Continue" }));
    expect(await within(section).findByText("That isn't your current password. Check it and try again.", {}, T))
      .toBeInTheDocument();
  });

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
