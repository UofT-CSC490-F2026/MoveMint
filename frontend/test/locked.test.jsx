// Exercises not introduced in clinic yet ("locked" in GET /api/today): shown, but they can't be started.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
const item = (id, exerciseId, status, target = { reps: 10 }) => ({ id, exerciseId, target, minutes: 2, status,
  ...(exerciseId === "arm_abduction" ? { position: "seated" } : {}) });

function realBackend(plan, extra = {}) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  const calls = [];
  const routes = { "GET /api/me": [200, { id: "u1", role: "patient", first_name: "Ruth" }],
    "GET /api/today": [200, { date: "2026-11-25", timezone: "America/Toronto", patient: { firstName: "Ruth" }, plan }], ...extra };
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    calls.push({ url, method: init.method ?? "GET", body: init.body && JSON.parse(init.body) });
    const [status, body] = routes[`${init.method ?? "GET"} ${url}`] ?? [404, { error: "nope" }];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

async function start(path) {
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);

describe("Today with locked exercises", () => {
  it("a new patient: everything waits for the care team, nothing to start, no count", async () => {
    realBackend([item(1, "arm_abduction", "locked"), item(2, "sit_to_stand", "locked"),
      item(3, "side_leg_raise", "locked", { seconds: 10 })]);
    await start("/");
    await h1(/Ruth/);
    expect(await screen.findByText("Your care team will show you these exercises first", {}, T)).toBeInTheDocument();
    expect(screen.getAllByText("In clinic first")).toHaveLength(3);
    expect(screen.queryByRole("link", { name: /Start:/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/exercises today|done$/)).not.toBeInTheDocument();
  });

  it("some ready, some locked: start the next ready one, and say which are waiting", async () => {
    realBackend([item(1, "arm_abduction", "next"), item(2, "sit_to_stand", "locked"),
      item(3, "side_leg_raise", "later", { seconds: 10 })]);
    await start("/");
    expect(await screen.findByRole("link", { name: "Start: Arm raises to the side" }, T)).toBeInTheDocument();
    expect(screen.getByText(/Sit to stand is not ready yet/)).toBeInTheDocument();
    expect(screen.getAllByText("2")[0]).toBeInTheDocument(); // "2 exercises today": the locked one isn't counted
    expect(screen.getAllByText("exercises today")[0]).toBeInTheDocument();
  });

  it("everything ready is done: well done, without claiming every exercise", async () => {
    realBackend([item(1, "arm_abduction", "done"), item(2, "sit_to_stand", "locked")]);
    await start("/");
    expect(await screen.findByText(/You finished everything you can do today/, {}, T)).toBeInTheDocument();
    expect(screen.getAllByText("of 1 done")[0]).toBeInTheDocument();
  });
});

describe("starting a locked exercise anyway", () => {
  it("opened directly: says the care team will show it first, with no safety check", async () => {
    realBackend([item(1, "arm_abduction", "next"), item(2, "sit_to_stand", "locked")]);
    await start("/session/sit_to_stand");
    expect(await h1("Your care team will show you this one first")).toBeInTheDocument();
    expect(screen.getByText(/Sit to stand isn’t ready to do at home yet/)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("if the server refuses the result, the same screen shows instead of an error", async () => {
    // Today said it was ready, but the clinician's baseline was replaced meanwhile.
    realBackend([item(41, "arm_abduction", "next")], {
      "POST /api/results": [403, { error: "Your care team will show you this exercise first.", code: "needs_baseline" }],
    });
    const user = userEvent.setup();
    await start("/session/arm_abduction");
    await screen.findAllByRole("checkbox", {}, T);
    for (const box of screen.getAllByRole("checkbox")) await user.click(box);
    await user.click(screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent)));
    await user.click(await screen.findByRole("button", { name: "I did one" }, T));
    await user.click(screen.getByRole("button", { name: "Stop" }));
    await user.click(await screen.findByRole("button", { name: "Yes, stop" }, T));
    await user.click(await screen.findByRole("button", { name: "Save and go to Today" }, T));
    expect(await h1("Your care team will show you this one first")).toBeInTheDocument();
  });
});
