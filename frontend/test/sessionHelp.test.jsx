// The Help button during a session opens a popup about that step, pauses, and never leaves the session.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
const PLAN = { date: "2026-11-23", timezone: "America/Toronto", patient: { firstName: "Margaret" }, plan: [
  { id: 41, exerciseId: "arm_abduction", position: "seated", target: { reps: 10 }, minutes: 2, status: "next" }] };
const CONTACT = { name: "Daniel", phone: "416-555-0142", relationship: "Son", email: "daniel@example.com", notifyWhenUnwell: true };

function realBackend() {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  const routes = { "GET /api/me": [200, { id: "u1", role: "patient", first_name: "Margaret" }], "GET /api/today": [200, PLAN],
    "GET /api/me/emergency-contact": [200, CONTACT],
    "POST /api/alerts/unwell": [201, { alertSent: false, careTeam: null, emergencyContact: CONTACT, alerts: [] }] };
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    const [status, body] = routes[`${init.method ?? "GET"} ${url}`] ?? [404, { error: "nope" }];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }));
}

async function startTapToCount(user) {
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={["/session/arm_abduction"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  await screen.findAllByRole("checkbox", {}, T);
  for (const box of screen.getAllByRole("checkbox")) await user.click(box);
  await user.click(screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent)));
  await user.click(await screen.findByRole("button", { name: "I did one" }, T));
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

// Imported per test: modules are reset after each one, and the auth provider is picked at import.
const loadButton = async () => (await import("../src/components/session/SessionHelp.jsx")).default;

describe("session Help popup", () => {
  it("opens over the exercise, pauses it, and goes back to it with the count kept", async () => {
    realBackend();
    const user = userEvent.setup();
    await startTapToCount(user);
    const help = screen.getByRole("button", { name: "Help" });
    await user.click(help);

    const dialog = screen.getByRole("dialog", { name: "Help with your exercise" });
    expect(within(dialog).getByText("Your exercise is paused.")).toBeInTheDocument();
    expect(within(dialog).getByText(/Press “I did one” each time/)).toBeInTheDocument();
    const back = within(dialog).getByRole("button", { name: "Back to my exercise" });
    expect(back).toHaveFocus(); // not stolen by the Paused screen's "Carry on" behind it
    // Their contact, to call, without a way to edit it from here (that would leave the exercise).
    expect(await within(dialog).findByRole("link", { name: "416-555-0142" }, T)).toBeInTheDocument();
    expect(within(dialog).queryByRole("link", { name: "Change" })).toBeNull();

    await user.click(back);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(help).toHaveFocus();
    // Still in the session, paused, and they carry on themselves.
    expect(screen.getByText("Paused")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Carry on" }).at(-1));
    expect(await screen.findByText("1", {}, T)).toBeInTheDocument();
  });

  it("Escape closes it", async () => {
    realBackend();
    const user = userEvent.setup();
    await startTapToCount(user);
    await user.click(screen.getByRole("button", { name: "Help" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("'I feel unwell' inside it goes to the unwell screen", async () => {
    realBackend();
    const user = userEvent.setup();
    await startTapToCount(user);
    await user.click(screen.getByRole("button", { name: "Help" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "I feel unwell" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("heading", { level: 1, name: "Stop and sit down" }, T)).toBeInTheDocument();
  });

  it("says what fits the step", async () => {
    const SessionHelpButton = await loadButton();
    const user = userEvent.setup();
    const onOpen = vi.fn();
    const onClose = vi.fn();
    const { unmount } = render(<SessionHelpButton step="camera" onOpen={onOpen} onClose={onClose} />);
    await user.click(screen.getByRole("button", { name: "Help" }));
    expect(onOpen).toHaveBeenCalledOnce();
    let dialog = screen.getByRole("dialog", { name: "Help with the camera" });
    expect(within(dialog).getByText(/whole body, from your head to your feet/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "I feel unwell" })).toBeNull(); // nothing to stop yet
    await user.click(within(dialog).getByRole("button", { name: "Back to finding my spot" }));
    expect(onClose).toHaveBeenCalledOnce();
    unmount();

    render(<SessionHelpButton step="rest" onUnwell={() => {}} />);
    await user.click(screen.getByRole("button", { name: "Help" }));
    dialog = screen.getByRole("dialog", { name: "Help while you rest" });
    expect(within(dialog).getByText("Your rest timer is paused.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "I feel unwell" })).toBeInTheDocument();
  });

  it("a hold says the side starts again", async () => {
    const SessionHelpButton = await loadButton();
    const user = userEvent.setup();
    render(<SessionHelpButton step="manual" kind="hold" />);
    await user.click(screen.getByRole("button", { name: "Help" }));
    expect(screen.getByText(/When you carry on, this side starts again/)).toBeInTheDocument();
  });
});

describe("the Help page from a session", () => {
  it("goes back to camera setup, not the safety check", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "tok");
    const plan = { ...PLAN, plan: [{ id: 42, exerciseId: "sit_to_stand", target: { reps: 10 }, minutes: 2, status: "next" }] };
    const routes = { "GET /api/me": [200, { id: "u1", role: "patient", first_name: "Margaret" }], "GET /api/today": [200, plan],
      "GET /api/me/emergency-contact": [200, CONTACT] };
    vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
      const [status, body] = routes[`${init.method ?? "GET"} ${url}`] ?? [404, { error: "nope" }];
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    }));
    const user = userEvent.setup();
    const { default: App } = await import("../src/App.jsx");
    const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
    render(<MemoryRouter initialEntries={["/session/sit_to_stand"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    await screen.findAllByRole("checkbox", {}, T);
    for (const box of screen.getAllByRole("checkbox")) await user.click(box);
    await user.click(screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent)));
    expect(await screen.findByRole("heading", { name: "Next, your camera" }, T)).toBeInTheDocument();

    await user.click(screen.getAllByRole("link", { name: "Help" })[0]);
    expect(await screen.findByRole("heading", { name: "Help", level: 1 }, T)).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Back" }));
    expect(await screen.findByRole("heading", { name: "Next, your camera" }, T)).toBeInTheDocument();
  });
});
