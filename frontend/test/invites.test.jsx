// Emailed invites: the clinician sends one; the patient opens /join#invite=CODE and skips typing the code.
import { render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
const heading = (name) => screen.findByRole("heading", { level: 1, name }, T);

/** Open the app the way an email link does: the code is in the address after "#". */
async function openLink(hash, { signedInAs } = {}) {
  window.history.replaceState(null, "", `/join${hash}`);
  if (signedInAs) sessionStorage.setItem("movemint.auth", JSON.stringify(signedInAs));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={["/join"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

afterEach(() => window.history.replaceState(null, "", "/"));

async function problems() {
  // The new screens only: the shell has a wide and a narrow nav, one hidden by CSS that jsdom doesn’t apply.
  const results = await axe.run(document.querySelector("main"), {
    rules: { "color-contrast": { enabled: false } }, // jsdom has no rendering; a11y.test.jsx checks colours
    resultTypes: ["violations"],
  });
  return results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`);
}

async function continueWith(user, label, value) {
  const field = screen.getByLabelText(label);
  await user.clear(field);
  await user.type(field, value);
}

describe("patient opens an invite", () => {
  it("skips the code, fills in the name, takes the code out of the address, and joins", async () => {
    const user = userEvent.setup();
    await openLink("#invite=JOIN2026");
    expect(await heading("What should we call you?")).toHaveFocus();
    expect(window.location.hash).toBe(""); // not left in the browser's history
    expect(screen.getByText(/Step 1 of 4/)).toBeInTheDocument();
    expect(screen.getByText(/Lee, your clinician, invited you to MoveMint/)).toBeInTheDocument();
    expect(screen.getByLabelText("Your first name")).toHaveValue("Grace");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What year were you born?");
    await continueWith(user, "Year you were born", "1948");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What is your email?");
    await continueWith(user, "Email", "grace@example.com");
    await user.click(screen.getByRole("button", { name: /email me a code/i }));
    await heading("Check your email");
    expect(screen.getByText(/Step 4 of 4/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code from the email"), "123456");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    expect(await heading(/Grace/)).toBeInTheDocument();
    expect(sessionStorage.getItem("movemint.invite")).toBeNull();
  });

  it("another email can't use it, and says which one can", async () => {
    const user = userEvent.setup();
    await openLink("#invite=JOIN2026");
    await heading("What should we call you?");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What year were you born?");
    await continueWith(user, "Year you were born", "1948");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await heading("What is your email?");
    await continueWith(user, "Email", "someone@else.com");
    await user.click(screen.getByRole("button", { name: /email me a code/i }));
    await heading("Check your email");
    await user.type(screen.getByLabelText("Code from the email"), "123456");
    await user.click(screen.getByRole("button", { name: /make my account/i }));
    expect(await screen.findByText(/This invitation was sent to g•••@example\.com\. Use that email/, {}, T)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out and start again" })).toBeInTheDocument();
  });

  it("an invite that ran out says so straight away, and a printed code still works", async () => {
    const user = userEvent.setup();
    await openLink("#invite=OLD20260");
    expect(await heading("This invitation has run out")).toBeInTheDocument();
    expect(await problems()).toEqual([]);
    expect(screen.getByText(/Ask your care team to send a new one/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Type a code instead" }));
    expect(await heading("Enter your code")).toBeInTheDocument();
    expect(screen.getByText(/Step 1 of 5/)).toBeInTheDocument();
  });

  it("a used invite points to sign in", async () => {
    await openLink("#invite=USED2026");
    expect(await heading("This invitation has already been used")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });

  it("someone with an account joins the new clinician in one step", async () => {
    const user = userEvent.setup();
    await openLink("#invite=BACK2026", { signedInAs: { accessToken: "mock:mock-margaret", email: "margaret@example.com" } });
    expect(await heading("Join Lee’s care team")).toBeInTheDocument();
    expect(screen.getByText(/will no longer see your information/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Year you were born")).toBeNull(); // she gave it when she joined
    expect(await problems()).toEqual([]);
    await user.click(await screen.findByRole("button", { name: "Join" }));
    expect(await heading(/Margaret/)).toBeInTheDocument();
  });

  it("signed in with the wrong email, it says who is signed in", async () => {
    const user = userEvent.setup();
    await openLink("#invite=JOIN2026", { signedInAs: { accessToken: "mock:mock-margaret", email: "margaret@example.com" } });
    await heading("Join Lee’s care team");
    await user.click(await screen.findByRole("button", { name: "Join" }));
    expect(await screen.findByText(/sent to g•••@example\.com.*You are signed in as margaret@example\.com/, {}, T))
      .toBeInTheDocument();
    expect(within(screen.getByRole("main")).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });
});

describe("clinician invites by email", () => {
  async function startCodes() {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-lee" }));
    const { default: App } = await import("../src/App.jsx");
    const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
    render(<MemoryRouter initialEntries={["/clinician/codes"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    await heading("Referral codes");
    await screen.findByRole("table", {}, T);
  }

  it("checks the email twice, sends, resends and cancels", async () => {
    const user = userEvent.setup();
    await startCodes();
    expect(screen.getByRole("row", { name: /JOIN 2026/ })).toHaveTextContent("Sent");
    await user.click(screen.getByRole("button", { name: "Invite by email" }));
    const form = screen.getByRole("form", { name: "Invite by email" });
    expect(within(form).getByLabelText("Their first name")).toHaveFocus();
    await user.type(within(form).getByLabelText("Their first name"), "Ruth");
    await user.type(within(form).getByLabelText("Their email"), "ruth@example.com");
    await user.type(within(form).getByLabelText("Their email again"), "ruht@example.com");
    await user.click(within(form).getByRole("button", { name: "Send invitation" }));
    expect(within(form).getByLabelText("Their email again")).toHaveAccessibleDescription(/don’t match/);
    expect(within(form).getByLabelText("Their email again")).toHaveFocus();
    expect(await problems()).toEqual([]);
    await continueWith(user, "Their email again", "RUTH@example.com");
    await user.click(within(form).getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByText("Invitation sent to ruth@example.com.", {}, T)).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Invite by email" })).toBeNull();

    const row = screen.getByRole("row", { name: /Ruth/ });
    expect(row).toHaveTextContent("ruth@example.com");
    expect(row).toHaveTextContent("Sent");
    await user.click(within(row).getByRole("button", { name: "Resend the invitation to Ruth" }));
    expect(await screen.findByText("Sent again to ruth@example.com.", {}, T)).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Cancel the invitation to Ruth" }));
    await user.click(within(row).getByRole("button", { name: "Yes, cancel" }));
    expect(await screen.findByText(/The invitation to Ruth is cancelled/, {}, T)).toBeInTheDocument();
    const cancelled = screen.getByRole("row", { name: /Ruth/ });
    expect(cancelled).toHaveTextContent("Expired");
    expect(cancelled).not.toHaveTextContent("ruth@example.com"); // the address is forgotten
    await user.click(within(cancelled).getByRole("button", { name: "Invite Ruth again" }));
    const again = screen.getByRole("form", { name: "Invite by email" });
    expect(within(again).getByLabelText("Their first name")).toHaveValue("Ruth");
    expect(within(again).getByLabelText("Their email")).toHaveFocus();
  });
});

describe("inviting from the Patients list (the first visit)", () => {
  it("sends an invite and shows who is waiting to join, with resend and cancel", async () => {
    const user = userEvent.setup();
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-lee" }));
    const { default: App } = await import("../src/App.jsx");
    const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
    render(<MemoryRouter initialEntries={["/clinician/patients"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    await heading("Your Patients");
    const waiting = await screen.findByRole("region", { name: /Waiting to join \(1\)/ }, T);
    expect(waiting).toHaveTextContent("Grace");
    expect(waiting).toHaveTextContent("grace@example.com");

    await user.click(screen.getByRole("button", { name: "Invite a patient" }));
    const form = screen.getByRole("form", { name: "Invite by email" });
    expect(within(form).getByLabelText("Their first name")).toHaveFocus();
    await user.type(within(form).getByLabelText("Their first name"), "Ruth");
    await user.type(within(form).getByLabelText("Their email"), "ruth@example.com");
    await user.type(within(form).getByLabelText("Their email again"), "ruth@example.com");
    expect(await problems()).toEqual([]);
    await user.click(within(form).getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByText(/Invitation sent to ruth@example\.com\. Ruth will appear in your patients once they join\./, {}, T))
      .toBeInTheDocument();
    const list = screen.getByRole("region", { name: /Waiting to join \(2\)/ });
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent("Ruth");

    await user.click(within(list).getByRole("button", { name: "Resend the invitation to Ruth" }));
    expect(await screen.findByText("Sent again to ruth@example.com.", {}, T)).toBeInTheDocument();
    await user.click(within(list).getByRole("button", { name: "Cancel the invitation to Ruth" }));
    await user.click(within(list).getByRole("button", { name: "Yes, cancel" }));
    expect(await screen.findByText("The invitation to Ruth is cancelled.", {}, T)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /Waiting to join \(1\)/ })).not.toHaveTextContent("Ruth");
  });
});

describe("real endpoints", () => {
  it("lookup is a POST with the code in the body; joining sends the ID token", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    const calls = [];
    vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
      calls.push({ url, method: init.method, body: init.body && JSON.parse(init.body), headers: init.headers });
      const data = url === "/api/invites/lookup" ? { status: "active", first_name: "Grace", clinician: "Lee" }
        : { id: "u1", role: "patient", first_name: "Grace" };
      return new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "acc", idToken: "idt" }));
    const api = await import("../src/api/index.js");
    expect(await api.lookupInvite("JOIN2026")).toEqual({ status: "active", firstName: "Grace", clinician: "Lee" });
    expect(calls[0]).toMatchObject({ url: "/api/invites/lookup", method: "POST", body: { code: "JOIN2026" } });
    await api.signUpPatient({ referralCode: "JOIN2026", firstName: "Grace", birthYear: 1948 });
    expect(calls[1].url).toBe("/api/patients");
    expect(calls[1].headers).toMatchObject({ Authorization: "Bearer acc", "X-Id-Token": "idt" });
    await api.redeemReferralCode({ referralCode: "JOIN2026" });
    expect(calls[2]).toMatchObject({ url: "/api/me/referral-code", body: { referral_code: "JOIN2026" } });
    expect(calls[2].headers["X-Id-Token"]).toBe("idt");
    await api.createInvite({ firstName: "Grace", email: "g@example.com", daysValid: 30 });
    expect(calls[3]).toMatchObject({ url: "/api/invites", method: "POST",
      body: { first_name: "Grace", email: "g@example.com", days_valid: 30 } });
  });
});
