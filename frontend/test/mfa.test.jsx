// The second sign-in step for clinicians (MFA): mock mode, and Cognito's challenge calls.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
async function start(path = "/sign-in") {
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}
const heading = (name) => screen.findByRole("heading", { level: 1, name }, T);

async function password(user, email = "lee@example.com") {
  await user.type(await screen.findByLabelText("Email", {}, T), email);
  await user.type(screen.getByLabelText("Password"), "a long password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("mock mode", () => {
  it("asks for the code, checks it is 6 numbers, then signs in", async () => {
    const user = userEvent.setup();
    await start();
    await password(user);
    expect(await heading("Enter your sign-in code")).toHaveFocus();
    expect(screen.getByText(/Open your authenticator app/)).toBeInTheDocument();
    const field = screen.getByLabelText("6-digit code");
    expect(field).toHaveAttribute("autocomplete", "one-time-code");
    await user.type(field, "12a3");
    expect(field).toHaveValue("123"); // numbers only
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Type the 6 numbers, with no spaces.")).toBeInTheDocument();
    await user.type(field, "456");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await heading("Patients")).toBeInTheDocument();
  });

  it("Start again goes back to the password", async () => {
    const user = userEvent.setup();
    await start();
    await password(user);
    await heading("Enter your sign-in code");
    await user.click(screen.getByRole("button", { name: "Start again" }));
    expect(await heading("Sign in")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });

  it("patients have no second step", async () => {
    const user = userEvent.setup();
    await start();
    await password(user, "margaret@example.com");
    expect(await heading(/Margaret/)).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------------------------- Cognito

function cognito(replies) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_COGNITO_REGION", "ca-central-1");
  vi.stubEnv("VITE_COGNITO_CLIENT_ID", "client-1");
  const calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    if (url === "/api/me") {
      return new Response(JSON.stringify({ id: "c1", role: "clinician", first_name: "Lee" }), { status: 200 });
    }
    if (url === "/api/patients") {
      return new Response(JSON.stringify({ asOf: "2026-11-25T15:00:00Z", windowDays: 7, patients: [] }), { status: 200 });
    }
    const action = init.headers?.["X-Amz-Target"]?.split(".").pop();
    const body = JSON.parse(init.body);
    calls.push({ action, body });
    // One reply ([status, body]) every time, or a list of replies ([[status, body], ...]) in turn.
    const replyFor = replies[action] ?? [400, {}];
    const [status, reply] = Array.isArray(replyFor[0]) ? replyFor.shift() : replyFor;
    return new Response(JSON.stringify(reply), { status });
  }));
  return calls;
}
const TOKENS = { AuthenticationResult: { AccessToken: "at", RefreshToken: "rt", ExpiresIn: 3600 } };

describe("Cognito", () => {
  it("SOFTWARE_TOKEN_MFA: answers the challenge with the session and the code", async () => {
    const calls = cognito({ InitiateAuth: [200, { ChallengeName: "SOFTWARE_TOKEN_MFA", Session: "s1" }],
      RespondToAuthChallenge: [200, TOKENS] });
    const user = userEvent.setup();
    await start();
    await password(user);
    await user.type(await screen.findByLabelText("6-digit code", {}, T), "654321");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await heading("Patients")).toBeInTheDocument();
    expect(calls.at(-1)).toEqual({ action: "RespondToAuthChallenge", body: { ClientId: "client-1",
      ChallengeName: "SOFTWARE_TOKEN_MFA", Session: "s1",
      ChallengeResponses: { USERNAME: "lee@example.com", SOFTWARE_TOKEN_MFA_CODE: "654321" } } });
  });

  it("SMS_MFA says where the code was sent; a wrong code can be tried again", async () => {
    cognito({ InitiateAuth: [200, { ChallengeName: "SMS_MFA", Session: "s1",
      ChallengeParameters: { CODE_DELIVERY_DESTINATION: "+*******0142" } }],
    RespondToAuthChallenge: [[400, { __type: "CodeMismatchException" }], [200, TOKENS]] });
    const user = userEvent.setup();
    await start();
    await password(user);
    expect(await screen.findByText("We texted a 6-digit code to +*******0142.", {}, T)).toBeInTheDocument();
    await user.type(screen.getByLabelText("6-digit code"), "111111");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/That code didn’t match|That code didn't match/, {}, T)).toBeInTheDocument();
    await user.clear(screen.getByLabelText("6-digit code"));
    await user.type(screen.getByLabelText("6-digit code"), "222222");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await heading("Patients")).toBeInTheDocument();
  });

  it("MFA_SETUP: shows the key, verifies the first code, then finishes", async () => {
    const calls = cognito({ InitiateAuth: [200, { ChallengeName: "MFA_SETUP", Session: "s1" }],
      AssociateSoftwareToken: [200, { SecretCode: "ABCDEFGHIJKLMNOP", Session: "s2" }],
      VerifySoftwareToken: [200, { Status: "SUCCESS", Session: "s3" }],
      RespondToAuthChallenge: [200, TOKENS] });
    const user = userEvent.setup();
    await start();
    await password(user);
    expect(await heading("Set up your sign-in code")).toBeInTheDocument();
    expect(screen.getByText("ABCD EFGH IJKL MNOP")).toBeInTheDocument();
    await user.type(screen.getByLabelText("6-digit code"), "333333");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await heading("Patients")).toBeInTheDocument();
    expect(calls.map((c) => c.action)).toEqual(["InitiateAuth", "AssociateSoftwareToken", "VerifySoftwareToken",
      "RespondToAuthChallenge"]);
    expect(calls[1].body).toEqual({ Session: "s1" }); // no ClientId for these two
    expect(calls[2].body).toEqual({ Session: "s2", UserCode: "333333", FriendlyDeviceName: "MoveMint" });
    expect(calls[3].body).toMatchObject({ ChallengeName: "MFA_SETUP", Session: "s3" });
  });

  it("too slow: back to the password with a plain message", async () => {
    cognito({ InitiateAuth: [200, { ChallengeName: "SOFTWARE_TOKEN_MFA", Session: "s1" }],
      RespondToAuthChallenge: [400, { __type: "NotAuthorizedException", message: "Invalid session" }] });
    const user = userEvent.setup();
    await start();
    await password(user);
    await user.type(await screen.findByLabelText("6-digit code", {}, T), "654321");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await heading("Sign in")).toBeInTheDocument();
    expect(screen.getByText("That took too long. Please sign in again.")).toBeInTheDocument();
  });
});
