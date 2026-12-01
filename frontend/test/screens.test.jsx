// Help with the emergency contact, the Progress page, and the time zone.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CALL_911_NOW_IF } from "@/copy/safety.js";

const T = { timeout: 5000 };
async function start(path, { signedIn = true } = {}) {
  if (signedIn) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
  const { default: App } = await import("@/App.jsx");
  const { AuthProvider } = await import("@/auth/AuthContext.jsx");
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

  it("from Settings: removing asks first, then Settings offers to add someone", async () => {
    const user = userEvent.setup();
    await start("/settings");
    await h1("Settings");
    const safety = await screen.findByRole("region", { name: "Safety" }, T);
    await user.click(await within(safety).findByRole("link", { name: "Change" }, T));
    await h1("Your emergency contact");
    expect(screen.getByRole("link", { name: "Back to Settings" })).toHaveAttribute("href", "/settings#safety");
    await user.click(screen.getByRole("button", { name: "Remove this contact" }));
    const confirm = screen.getByRole("alertdialog");
    expect(confirm).toHaveTextContent("Remove Daniel?");
    await user.click(within(confirm).getByRole("button", { name: "Yes, remove" }));
    await h1("Settings");
    expect(screen.getByRole("status")).toHaveTextContent("Your emergency contact was removed.");
    expect(await screen.findByRole("link", { name: "Add someone to call" }, T)).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Add someone to call" }));
    expect(await h1("Add someone to call")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByLabelText("Their name")).toHaveAccessibleDescription("Type their name.");
  });

  it("Help works signed out, without the contact or account sections", async () => {
    await start("/help", { signedIn: false });
    await h1("Help");
    expect(screen.getByText(CALL_911_NOW_IF)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Your emergency contact" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });
});

describe("progress", () => {
  it("mock: headline, this week first then the earlier weeks folded away, each exercise now vs at the start", async () => {
    await start("/progress");
    await h1("My progress");
    const summary = await screen.findByRole("region", { name: "Summary" }, T);
    expect(summary).toHaveTextContent(/of 84 planned exercises done/);
    expect(screen.getByText("The last 4 weeks")).toBeInTheDocument();
    const weeks = screen.getAllByRole("list").filter((l) => /^(Week of|This week)/.test(l.getAttribute("aria-label") ?? ""));
    expect(weeks).toHaveLength(4);
    expect(weeks[0]).toHaveAttribute("aria-label", "This week"); // this week first
    expect(screen.getByText("Earlier weeks").closest("details")).not.toHaveAttribute("open");
    expect(within(weeks[0]).getAllByRole("listitem")).toHaveLength(7);
    expect(weeks[0]).toHaveTextContent(/all 3 done/);
    expect(screen.getByText("Arm raises to the side")).toBeInTheDocument();
    expect(screen.getByText("Side leg raises")).toBeInTheDocument();
    expect(screen.getByText(/420 repetitions in all/)).toBeInTheDocument();
    expect(screen.getByText(/Most in one go: 6 times when you started \(.+\)\. 12 times now\./)).toBeInTheDocument();
    expect(screen.getByText(/Most in one go: 5 times when you started \(.+\)\. 10 times now\./)).toBeInTheDocument();
    expect(screen.queryByText(/seconds of holding/)).toBeNull();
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

  const realProgress = (days, byExercise = []) => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const planned = days.reduce((sum, day) => sum + day.planned, 0);
    const progress = { from: days[0].date, to: days.at(-1).date, timezone: "America/Toronto", days,
      totals: { planned, done: 0, adherence: 0, activeDays: 0, unwellReports: 0 }, byExercise, lastActivityAt: null };
    vi.stubGlobal("fetch", vi.fn(async (url) => {
      const body = url === "/api/me" ? { id: "u", role: "patient", first_name: "Ada" } : url.startsWith("/api/me/progress") ? progress : {};
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
  };
  const day = (i, planned) => ({ date: new Date(Date.UTC(2026, 9, 27 + i)).toISOString().slice(0, 10), planned, done: 0, extra: 0, unwell: 0 });

  it("real: an account made today shows only today, with no earlier weeks", async () => {
    realProgress(Array.from({ length: 28 }, (_, i) => day(i, i === 27 ? 3 : 0)));
    await start("/progress", { signedIn: false });
    expect(await screen.findByText("You started today", {}, T)).toBeInTheDocument();
    expect(screen.getByText(/You have 3 exercises planned today/)).toBeInTheDocument();
    expect(screen.queryByText("Earlier weeks")).toBeNull();
    expect(screen.queryByText(/Week of/)).toBeNull();
    expect(within(screen.getByRole("list", { name: "Today" })).getAllByRole("listitem")).toHaveLength(1);
  });

  it("real: an account made 10 days ago shows 10 days, not 4 weeks", async () => {
    realProgress(Array.from({ length: 28 }, (_, i) => day(i, i >= 18 ? 3 : 0)));
    await start("/progress", { signedIn: false });
    expect(await screen.findByText(/^Since you started on/, {}, T)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "This week" })).getAllByRole("listitem")).toHaveLength(7);
    const earlier = screen.getAllByRole("list").filter((l) => /^Week of/.test(l.getAttribute("aria-label") ?? ""));
    expect(earlier).toHaveLength(1);
    expect(within(earlier[0]).getAllByRole("listitem")).toHaveLength(3);
  });

  it("real: no plan yet says so in plain words", async () => {
    realProgress(Array.from({ length: 28 }, (_, i) => day(i, 0)));
    await start("/progress", { signedIn: false });
    expect(await screen.findByText("You do not have any exercises yet.", {}, T)).toBeInTheDocument();
    expect(screen.queryByText("This week")).toBeNull();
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
    const { default: App } = await import("@/App.jsx");
    const { AuthProvider } = await import("@/auth/AuthContext.jsx");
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

describe("emailing the emergency contact", () => {
  const open = async () => {
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
    const { default: App } = await import("@/App.jsx");
    const { AuthProvider } = await import("@/auth/AuthContext.jsx");
    render(<MemoryRouter initialEntries={["/settings/contact"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    return screen.findByRole("checkbox", { name: /Yes, email Daniel when I press “I feel unwell”/ }, { timeout: 5000 });
  };

  it("off until chosen; shows the exact message; saves the choice; Settings says so", async () => {
    const user = userEvent.setup();
    const box = await open();
    expect(box).not.toBeChecked();
    expect(screen.getByLabelText(/Their email/)).toHaveValue("daniel@example.com");
    expect(screen.getByText(/Margaret reported feeling unwell during their exercises at 10:05 a.m. Please check on Margaret./))
      .toBeInTheDocument();
    expect(screen.getByText(/Nothing else about your health is sent/)).toBeInTheDocument();
    await user.click(box);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("We email them if you press “I feel unwell”.", {}, { timeout: 5000 })).toBeInTheDocument();
    const { getEmergencyContact } = await import("@/api/index.js");
    expect(await getEmergencyContact()).toMatchObject({ email: "daniel@example.com", notifyWhenUnwell: true });
  });

  it("agreeing needs their email, and a typed email must look like one", async () => {
    const user = userEvent.setup();
    const box = await open();
    const email = screen.getByLabelText(/Their email/);
    await user.clear(email);
    await user.click(box);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText(/Type their email so we can tell them/)).toBeInTheDocument();
    expect(email).toHaveFocus();
    await user.type(email, "daniel at example");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText(/Check the email address/)).toBeInTheDocument();
  });
});
