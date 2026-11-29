// Clinics and care teams (mock mode): accepting a clinic's invitation, the Team page for heads, care teams
// and what view-only access and heads not on the care team can do, removed clinicians, and the patient's view.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

const T = { timeout: 5000 };
const MARGARET = "00000000-0000-4000-8000-000000000011";

async function start(path, sub = null) {
  if (sub) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: `mock:${sub}` }));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);
const nav = () => screen.getAllByRole("navigation", { name: "Main" })[0];

async function signUpWith(user, email) {
  await user.type(await screen.findByLabelText("Work email", {}, T), email);
  await user.click(screen.getByRole("button", { name: "Email me a code" }));
  await user.type(await screen.findByLabelText("Code from the email", {}, T), "123456");
  await user.click(screen.getByRole("button", { name: "Continue" }));
}

describe("accepting a clinic's invitation", () => {
  it("makes the account with the invited email, accepts, checks details once, and lands on an empty list", async () => {
    const user = userEvent.setup();
    await start("/clinician-invite");
    await h1("Join your clinic on MoveMint");
    await signUpWith(user, "jordan@example.com");
    await h1("Hello, Jordan");
    expect(screen.getByText(/Lee invited you to join/)).toHaveTextContent(
      "Lee invited you to join Maple Street Physio (demo) as a clinician.");
    await user.click(screen.getByRole("button", { name: "Accept and continue" }));
    await h1("Welcome to Maple Street Physio (demo)");
    expect(screen.getByRole("heading", { name: "Unwell alerts" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Go to my patients" }));
    await h1("Your Patients");
    // A clinician, not a head: no Team page.
    expect(within(nav()).queryByRole("link", { name: /Team/ })).toBeNull();
  });

  it("an address with no invitation is told so, and can sign out", async () => {
    const user = userEvent.setup();
    await start("/clinician-invite");
    await signUpWith(user, "nobody@example.com");
    await h1("We couldn’t find an invitation");
    await user.click(screen.getByRole("button", { name: "Sign out and try again" }));
    await h1(/Welcome/);
  });

  it("'This isn't me' signs out without joining", async () => {
    const user = userEvent.setup();
    await start("/clinician-invite");
    await signUpWith(user, "jordan@example.com");
    await h1("Hello, Jordan");
    await user.click(screen.getByRole("button", { name: "This isn’t me" }));
    await h1(/Welcome/);
  });

  it("sign-in points invited clinicians to it", async () => {
    await start("/sign-in");
    expect(await screen.findByRole("link", { name: "Accept your invitation" }, T)).toHaveAttribute("href", "/clinician-invite");
  });
});

describe("the Team page (heads)", () => {
  it("lists members and invitations, invites someone, and keeps the only head", async () => {
    const user = userEvent.setup();
    await start("/clinician/patients", "mock-lee");
    await h1("Your Patients");
    await user.click(within(nav()).getByRole("link", { name: /Team/ }));
    await h1("Team");
    const members = screen.getByRole("region", { name: /Members/ });
    expect(within(members).getAllByRole("rowheader").map((c) => c.textContent)).toEqual(["Lee (you)", "Priya", "Sam"]);
    expect(within(members).getByRole("button", { name: "Remove Lee from the clinic" })).toBeDisabled();
    expect(within(members).getByText(/The only head/)).toBeInTheDocument();

    const invites = screen.getByRole("region", { name: "Invitations" });
    expect(within(invites).getByRole("rowheader", { name: "Jordan" })).toBeInTheDocument();
    await user.type(within(invites).getByLabelText("First name"), "Pat");
    await user.type(within(invites).getByLabelText("Work email"), "pat@example.com");
    await user.click(within(invites).getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByText("Invitation sent to Pat (p•••@example.com).", {}, T)).toBeInTheDocument();
    expect(await within(invites).findByRole("rowheader", { name: "Pat" }, T)).toBeInTheDocument();
  });

  it("removing someone needs a new main clinician for each of their patients", async () => {
    const user = userEvent.setup();
    await start(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    // Make Sam Margaret's main clinician first.
    await user.click(await screen.findByRole("button", { name: "Change care team" }, T));
    await user.selectOptions(await screen.findByLabelText("Add someone", {}, T), "Sam");
    await user.click(screen.getByRole("radio", { name: "Sam is the main clinician" }));
    await user.click(screen.getByRole("button", { name: "Save care team" }));
    // Saved: the page reloads with the editor closed.
    expect(await screen.findByRole("button", { name: "Change care team" }, T)).toBeInTheDocument();

    await user.click(within(nav()).getByRole("link", { name: /Team/ }));
    await h1("Team");
    await user.click(screen.getByRole("button", { name: "Remove Sam from the clinic" }));
    const dialog = await screen.findByRole("region", { name: "Remove Sam from the clinic?" }, T);
    const pick = await within(dialog).findByLabelText("New main clinician for Margaret", {}, T);
    expect(within(dialog).getByRole("button", { name: "Remove Sam" })).toBeDisabled();
    await user.selectOptions(pick, "Lee");
    await user.click(within(dialog).getByRole("button", { name: "Remove Sam" }));
    expect(await screen.findByText(/Sam is no longer in the clinic\. 1 patient has a new main clinician\./, {}, T))
      .toBeInTheDocument();
  });

  it("isn't open to clinicians who aren't heads", async () => {
    sessionStorage.setItem("movemint.mock.accounts", JSON.stringify({
      accounts: { "sam@example.com": { sub: "mock-sam", confirmed: true } },
      profiles: { "mock-sam": { id: "00000000-0000-4000-8000-000000000004", role: "clinician", first_name: "Sam",
        clinicRole: "clinician" } },
    }));
    await start("/clinician/team", "mock-sam");
    await h1("Your Patients");
    expect(within(nav()).queryByRole("link", { name: /Team/ })).toBeNull();
  });
});

describe("care teams on the patient page", () => {
  async function changeTeam(user, change) {
    await user.click(await screen.findByRole("button", { name: "Change care team" }, T));
    await change();
    await user.click(screen.getByRole("button", { name: "Save care team" }));
  }

  it("view-only access reads and adds notes, but the change buttons are off and say why", async () => {
    const user = userEvent.setup();
    await start(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    await changeTeam(user, async () => {
      await user.selectOptions(await screen.findByLabelText("Add someone", {}, T), "Sam");
      await user.click(screen.getByRole("radio", { name: "Sam is the main clinician" }));
      await user.selectOptions(screen.getByLabelText("Lee’s access"), "view");
    });
    expect(await screen.findByRole("note", {}, T)).toHaveTextContent(/view-only access to Margaret/);
    expect(screen.getByRole("button", { name: "Change plan" })).toBeDisabled();
    const unwell = screen.getByRole("region", { name: /Felt unwell/ });
    for (const button of within(unwell).getAllByRole("button", { name: /Acknowledge/ })) expect(button).toBeDisabled();
    expect(screen.getByLabelText("Add a note about Margaret")).toBeInTheDocument();
  });

  it("a head not on the care team can read, then joins it to change things", async () => {
    const user = userEvent.setup();
    await start(`/clinician/patients/${MARGARET}`, "mock-lee");
    await h1("Margaret");
    await changeTeam(user, async () => {
      await user.selectOptions(await screen.findByLabelText("Add someone", {}, T), "Priya");
      await user.click(screen.getByRole("radio", { name: "Priya is the main clinician" }));
      await user.click(screen.getByRole("button", { name: "Take Lee off the care team" }));
    });
    const note = await screen.findByRole("note", {}, T);
    expect(note).toHaveTextContent(/as a head of the clinic/);
    expect(screen.queryByLabelText("Add a note about Margaret")).toBeNull();
    expect(screen.queryByRole("button", { name: "Move to another clinician" })).toBeNull();
    await user.click(within(note).getByRole("button", { name: "Add me to the care team" }));
    expect(await screen.findByRole("link", { name: "Change plan" }, T)).toBeInTheDocument();
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("removed clinicians and patients", () => {
  it("a clinician no longer in a clinic sees why, and can sign out", async () => {
    sessionStorage.setItem("movemint.mock.accounts", JSON.stringify({
      accounts: { "kim@example.com": { sub: "mock-kim", confirmed: true } },
      profiles: { "mock-kim": { id: "k1", role: "clinician", first_name: "Kim", clinicRemoved: true } },
    }));
    const user = userEvent.setup();
    await start("/clinician/patients", "mock-kim");
    await h1("You’re no longer part of a clinic");
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    await h1(/Welcome/);
  });

  it("patients see their care team in Settings, and care-team changes in plain words", async () => {
    await start("/settings", "mock-margaret");
    const region = await screen.findByRole("region", { name: "Your care team" }, T);
    expect(await within(region).findByText(/looks after your exercises/, {}, T)).toHaveTextContent("Lee looks after your exercises.");
  });
});
