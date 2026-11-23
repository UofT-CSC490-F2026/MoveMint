// Help with the emergency contact, the Progress page, and forgot password.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
async function start(path, { signedIn = true } = {}) {
  if (signedIn) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

describe("emergency contact + Help", () => {
  it("Help shows the contact with a phone link; Change edits it", async () => {
    const user = userEvent.setup();
    await start("/help");
    await h1("Help");
    const phone = await screen.findByRole("link", { name: "416-555-0142" }, T);
    expect(phone).toHaveAttribute("href", "tel:4165550142");
    expect(screen.getByText("Daniel (Son)")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Change" }));
    expect(await h1("Your emergency contact")).toHaveFocus();
    const number = screen.getByLabelText("Their phone number");
    expect(number).toHaveValue("416-555-0142");
    await user.clear(number);
    await user.type(number, "12");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(number).toHaveFocus();
    expect(number).toHaveAccessibleDescription(/416-555-0142/);
    await user.clear(number);
    await user.type(number, "(647) 555-0110");
    await user.clear(screen.getByLabelText(/How do you know them/));
    await user.type(screen.getByLabelText(/How do you know them/), "Neighbour");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await h1("Help");
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
    expect(await screen.findByRole("link", { name: "(647) 555-0110" }, T)).toHaveAttribute("href", "tel:6475550110");
    expect(screen.getByText("Daniel (Neighbour)")).toBeInTheDocument();
  });

  it("removing asks first, then Help offers to add someone", async () => {
    const user = userEvent.setup();
    await start("/help/contact");
    await h1("Your emergency contact");
    await user.click(screen.getByRole("button", { name: "Remove this contact" }));
    const confirm = screen.getByRole("alertdialog");
    expect(confirm).toHaveTextContent("Remove Daniel?");
    await user.click(within(confirm).getByRole("button", { name: "Yes, remove" }));
    await h1("Help");
    expect(await screen.findByRole("link", { name: "Add someone to call" }, T)).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Add someone to call" }));
    expect(await h1("Add someone to call")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByLabelText("Their name")).toHaveAccessibleDescription("Type their name.");
  });

  it("Help works signed out, without the contact or account sections", async () => {
    await start("/help", { signedIn: false });
    await h1("Help");
    expect(screen.getByText(/Call 911 now if you have/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Your emergency contact" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });
});

describe("progress", () => {
  it("mock: headline, 4 weeks of days with words, each exercise", async () => {
    await start("/progress");
    await h1("My progress");
    const summary = await screen.findByRole("region", { name: "Summary" }, T);
    expect(summary).toHaveTextContent(/of 84 planned exercises done/);
    const weeks = screen.getAllByRole("list").filter((l) => /^Week of/.test(l.getAttribute("aria-label") ?? ""));
    expect(weeks).toHaveLength(4);
    expect(within(weeks[0]).getAllByRole("listitem")).toHaveLength(7);
    expect(weeks[0]).toHaveTextContent(/all 3 done/);
    expect(screen.getByText("Calf raises")).toBeInTheDocument();
    expect(screen.getByText(/210 repetitions in all/)).toBeInTheDocument();
    expect(screen.getByText(/340 seconds of holding in all/)).toBeInTheDocument();
  });

  it("real: nothing done yet never shows a big zero", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const days = Array.from({ length: 28 }, (_, i) => ({
      date: new Date(Date.UTC(2026, 9, 27 + i)).toISOString().slice(0, 10), planned: 3, done: 0, extra: 0, unwell: 0,
    }));
    const progress = { from: days[0].date, to: days.at(-1).date, timezone: "America/Toronto", days,
      totals: { planned: 84, done: 0, adherence: 0, activeDays: 0, unwellReports: 0 }, byExercise: [], lastActivityAt: null };
    const calls = [];
    vi.stubGlobal("fetch", vi.fn(async (url) => {
      calls.push(url);
      const body = url === "/api/me" ? { id: "u", role: "patient", first_name: "Ada" } : url.startsWith("/api/me/progress") ? progress : {};
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    await start("/progress", { signedIn: false });
    expect(await screen.findByText(/84 exercises were planned. Today is a good day to start/, {}, T)).toBeInTheDocument();
    expect(screen.queryByText("0")).toBeNull();
    expect(calls).toContain("/api/me/progress?days=28");
    expect(screen.getAllByText("Today").length).toBeGreaterThan(0);
  });
});

describe("forgot password", () => {
  it("email, then code and new password, then sign in with it", async () => {
    const user = userEvent.setup();
    await start("/sign-in", { signedIn: false });
    await user.click(await screen.findByRole("link", { name: "Forgot your password?" }, T));
    expect(await h1("Forgot your password?")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Send me a code" }));
    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription("Type your email.");
    await user.type(screen.getByLabelText("Email"), "margaret@example.com");
    await user.click(screen.getByRole("button", { name: "Send me a code" }));
    expect(await h1("Make a new password")).toHaveFocus();
    expect(screen.getByText(/If there is an account for margaret@example.com/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code from the email"), "12");
    await user.type(screen.getByLabelText("New password"), "short");
    await user.click(screen.getByRole("button", { name: "Save new password" }));
    expect(screen.getByLabelText("Code from the email")).toHaveAccessibleDescription(/6 numbers/);
    await user.type(screen.getByLabelText("Code from the email"), "3456");
    await user.type(screen.getByLabelText("New password"), " and longer now");
    await user.click(screen.getByRole("button", { name: "Save new password" }));
    expect(await h1("Sign in")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Your password is changed");
    expect(screen.getByLabelText("Email")).toHaveValue("margaret@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert", {}, T)).toHaveTextContent("didn't match");
    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), "short and longer now");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await h1(/Margaret/)).toBeInTheDocument();
  });
});
