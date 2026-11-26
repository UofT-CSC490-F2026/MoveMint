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

describe("time zone", () => {
  const fakeBrowserZone = (timeZone) => {
    const real = Intl.DateTimeFormat.prototype.resolvedOptions;
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockImplementation(function () {
      return { ...real.call(this), timeZone };
    });
  };

  it("Settings names the zone in plain words and offers this computer's zone", async () => {
    fakeBrowserZone("America/Vancouver");
    const user = userEvent.setup();
    await start("/settings");
    const section = await screen.findByRole("region", { name: "Your time zone" }, T);
    expect(await within(section).findByText("Eastern time (Toronto, Ottawa)", {}, T)).toBeInTheDocument();
    expect(within(section).getByText(/This computer is set to Pacific time \(Vancouver\)/)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Use Vancouver time" }));
    expect(await within(section).findByText("Saved. Your days now follow Pacific time.", {}, T)).toBeInTheDocument();
    expect(within(section).getByText("Pacific time (Vancouver)")).toBeInTheDocument();
    expect(within(section).queryByRole("button", { name: /Use .* time/ })).toBeNull();
  });

  it("choose a zone from the list", async () => {
    fakeBrowserZone("America/Toronto");
    const user = userEvent.setup();
    await start("/settings");
    const section = await screen.findByRole("region", { name: "Your time zone" }, T);
    await within(section).findByText("Eastern time (Toronto, Ottawa)", {}, T);
    expect(within(section).queryByText(/This computer is set to/)).toBeNull();
    await user.click(within(section).getByRole("button", { name: "Change time zone" }));
    await user.selectOptions(within(section).getByLabelText("Choose your time zone"), "America/Regina");
    await user.click(within(section).getByRole("button", { name: "Save" }));
    expect(await within(section).findByText("Saved. Your days now follow Saskatchewan time.", {}, T)).toBeInTheDocument();
  });

  it("real: sign-up sends the browser's zone, and retries without it if the server refuses it", async () => {
    fakeBrowserZone("Europe/Atlantis");
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok-new");
    const posts = [];
    vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
      if (url === "/api/me") return new Response(JSON.stringify({ code: "not_registered" }), { status: 403 });
      if (url === "/api/patients") {
        const body = JSON.parse(init.body);
        posts.push(body);
        if (body.timezone) return new Response(JSON.stringify({ error: "bad zone", code: "invalid_request" }), { status: 422 });
        return new Response(JSON.stringify({ id: "u1", role: "patient", first_name: "Vic" }), { status: 201 });
      }
      return new Response("{}", { status: 404 });
    }));
    const user = userEvent.setup();
    const { default: App } = await import("../src/App.jsx");
    const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
    render(<MemoryRouter initialEntries={["/"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    await user.type(await screen.findByLabelText("Code from your care team", {}, T), "DEMO2026");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Your first name", {}, T), "Vic");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.type(await screen.findByLabelText("Year you were born", {}, T), "1947");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await h1(/Vic/)).toBeInTheDocument();
    expect(posts).toEqual([
      { referral_code: "DEMO2026", first_name: "Vic", birth_year: 1947, timezone: "Europe/Atlantis" },
      { referral_code: "DEMO2026", first_name: "Vic", birth_year: 1947 },
    ]);
  });

  it("real: saving the zone PUTs it", async () => {
    fakeBrowserZone("America/Halifax");
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const calls = [];
    vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
      calls.push({ key: `${init.method ?? "GET"} ${url}`, body: init.body && JSON.parse(init.body) });
      const routes = {
        "GET /api/me": { id: "u", role: "patient", first_name: "Ada" },
        "GET /api/today": { date: "2026-11-24", timezone: "America/Toronto", patient: { firstName: "Ada" }, plan: [] },
        "GET /api/me/timezone": { timezone: "America/Toronto" },
        "GET /api/me/emergency-contact": null,
        "PUT /api/me/timezone": { timezone: "America/Halifax" },
      };
      const key = `${init.method ?? "GET"} ${url}`;
      return new Response(JSON.stringify(key in routes ? routes[key] : {}), { status: key in routes ? 200 : 404 });
    }));
    const user = userEvent.setup();
    await start("/settings", { signedIn: false });
    const section = await screen.findByRole("region", { name: "Your time zone" }, T);
    await user.click(await within(section).findByRole("button", { name: "Use Halifax time" }, T));
    expect(await within(section).findByText("Saved. Your days now follow Atlantic time.", {}, T)).toBeInTheDocument();
    expect(calls.find((c) => c.key === "PUT /api/me/timezone").body).toEqual({ timezone: "America/Halifax" });
  });
});

it("Help survives a malformed contact answer and offers to add one", async () => {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  vi.stubGlobal("fetch", vi.fn(async (url) => {
    const body = { "/api/me": { id: "u", role: "patient", first_name: "Ada" }, "/api/me/emergency-contact": {},
      "/api/today": { date: "2026-11-24", timezone: "America/Toronto", patient: { firstName: "Ada" }, plan: [] } }[url];
    return new Response(JSON.stringify(body ?? {}), { status: body ? 200 : 404 });
  }));
  await start("/help", { signedIn: false });
  expect(await screen.findByRole("link", { name: "Add someone to call" }, T)).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 1, name: "Help" })).toBeInTheDocument();
});

describe("texting the emergency contact", () => {
  it("off until chosen; shows the exact text; saves the choice; Help says so", async () => {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
    const { default: App } = await import("../src/App.jsx");
    const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/help/contact"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    const box = await screen.findByRole("checkbox", { name: /Yes, text Daniel when I press “I feel unwell”/ }, { timeout: 5000 });
    expect(box).not.toBeChecked();
    expect(screen.getByText(/Margaret reported feeling unwell during their exercises at 10:05 a.m. Please check on Margaret./))
      .toBeInTheDocument();
    expect(screen.getByText(/Nothing else about your health is sent/)).toBeInTheDocument();
    await user.click(box);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("We text them if you press “I feel unwell”.", {}, { timeout: 5000 })).toBeInTheDocument();
    const { getEmergencyContact } = await import("../src/api/index.js");
    expect((await getEmergencyContact()).textWhenUnwell).toBe(true);
  });
});
