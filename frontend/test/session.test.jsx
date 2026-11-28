// Exercise sessions against the real endpoints: Today, saving a result, and "I feel unwell".
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
const PLAN = { date: "2026-11-23", timezone: "America/Toronto", patient: { firstName: "Margaret" }, plan: [
  { id: 41, exerciseId: "calf_raise", target: { reps: 10 }, minutes: 2, status: "next" },
  { id: 42, exerciseId: "sit_to_stand", target: { reps: 10 }, minutes: 3, status: "later" },
  { id: 43, exerciseId: "one_leg_stand", target: { seconds: 10 }, minutes: 2, status: "later" }] };
const ANSWER = { id: 7, reportedAt: "2026-11-23T15:00:00+00:00", alertSent: false, careTeam: { clinicianFirstName: "Lee" },
  emergencyContact: { name: "Daniel", phone: "416-555-0142", relationship: "Son" } };

function realBackend(extra = {}) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  const calls = [];
  const routes = { "GET /api/me": [200, { id: "u1", role: "patient", first_name: "Margaret" }], "GET /api/today": [200, PLAN],
    "POST /api/results": [201, { ...PLAN, plan: [{ ...PLAN.plan[0], status: "done" }, ...PLAN.plan.slice(1)] }],
    "POST /api/alerts/unwell": [201, ANSWER], ...extra };
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    calls.push({ url, method: init.method ?? "GET", headers: init.headers, body: init.body && JSON.parse(init.body) });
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

async function passSafetyCheck(user) {
  await screen.findAllByRole("checkbox", {}, T);
  for (const box of screen.getAllByRole("checkbox")) await user.click(box);
  const ready = screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent));
  await user.click(ready);
}

describe("real endpoints", () => {
  it("prepares sit-to-stand coaching while the safety check is still open", async () => {
    const calls = realBackend({ "POST /api/coaching/prepare": [200, { status: "ready" }] });
    await start("/session/sit_to_stand");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Continue without recording" }, T));
    await screen.findAllByRole("checkbox", {}, T);
    const prepared = await vi.waitFor(() => calls.find((c) => c.url === "/api/coaching/prepare") ?? Promise.reject(new Error("not prepared")));
    expect(prepared.body).toEqual({ exercise_id: "sit_to_stand", camera_view: "front" });
    expect(prepared.headers.Authorization).toBe("Bearer tok");
    expect(calls.some((c) => c.url === "/api/coaching")).toBe(false);
  });

  it("Today comes from GET /api/today with the token", async () => {
    const calls = realBackend();
    await start("/");
    expect(await screen.findByRole("heading", { level: 1, name: /Margaret/ }, T)).toBeInTheDocument();
    // The greeting can show before Today's own request goes out: wait for the request.
    const today = await vi.waitFor(() => calls.find((c) => c.url === "/api/today") ?? Promise.reject(new Error("not yet")));
    expect(today.headers.Authorization).toBe("Bearer tok");
    expect(await screen.findByText(/Start: Calf raises|Start: Calf raise/i, {}, T)).toBeInTheDocument();
  });

  it("a tap-to-count session saves to POST /api/results with the plan item id", async () => {
    const calls = realBackend();
    const user = userEvent.setup();
    await start("/session/calf_raise");
    await passSafetyCheck(user);
    await user.click(await screen.findByRole("button", { name: "I did one" }, T));
    await user.click(screen.getByRole("button", { name: "Stop" }));
    await user.click(await screen.findByRole("button", { name: "Yes, stop" }, T));
    await screen.findByRole("heading", { level: 1, name: /good effort|well done/i }, T);
    await user.click(screen.getByRole("button", { name: "Save and go to Today" }));
    await screen.findByRole("heading", { level: 1, name: /Margaret/ }, T);
    const post = calls.find((c) => c.url === "/api/results");
    expect(post.method).toBe("POST");
    expect(post.body).toMatchObject({ exerciseId: "calf_raise", kind: "reps", mode: "manual", planIndex: 0, planItemId: 41 });
    expect(post.body.sides[0].reps).toBe(1);
  });

  it("'I feel unwell' reports, then shows the contact and says nobody was told yet", async () => {
    const calls = realBackend();
    const user = userEvent.setup();
    await start("/session/calf_raise");
    await passSafetyCheck(user);
    await user.click(await screen.findByRole("button", { name: "I feel unwell" }, T));
    expect(await screen.findByRole("heading", { level: 1, name: "Stop and sit down" }, T)).toBeInTheDocument();
    expect(await screen.findByText(/Lee, your clinician, will see it, but they are not told right away/, {}, T)).toBeInTheDocument();
    expect(screen.queryByText(/We have let your care team know/)).toBeNull();
    const phone = screen.getByRole("link", { name: "416-555-0142" });
    expect(phone).toHaveAttribute("href", "tel:4165550142");
    expect(screen.getByText(/Call Daniel \(Son\)/)).toBeInTheDocument();
    const report = calls.find((c) => c.url === "/api/alerts/unwell");
    expect(report.body).toMatchObject({ exerciseId: "calf_raise", planIndex: 0, planItemId: 41 });
  });

  it("if the report can't be saved, the screen says so", async () => {
    realBackend({ "POST /api/alerts/unwell": [500, { error: "boom" }] });
    const user = userEvent.setup();
    await start("/session/calf_raise");
    await passSafetyCheck(user);
    await user.click(await screen.findByRole("button", { name: "I feel unwell" }, T));
    expect(await screen.findByText(/could not save this. Please tell your care team/, {}, T)).toBeInTheDocument();
  });
});

describe("mock mode still works", () => {
  it("unwell in mock mode shows the fictional contact", async () => {
    const user = userEvent.setup();
    sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-margaret" }));
    await start("/session/calf_raise");
    await passSafetyCheck(user);
    await user.click(await screen.findByRole("button", { name: "I feel unwell" }, T));
    expect(await screen.findByRole("link", { name: "416-555-0142" }, T)).toBeInTheDocument();
  });
});

describe("unwell alerts", () => {
  const ANSWER_SENT = { id: 7, reportedAt: "2026-11-23T15:00:00+00:00", alertSent: true,
    alerts: [{ to: "clinician", channel: "email", status: "sent", sentAt: "2026-11-23T15:00:00+00:00", error: null },
      { to: "emergency_contact", channel: "sms", status: "sent", sentAt: "2026-11-23T15:00:00+00:00", error: null }],
    careTeam: { clinicianFirstName: "Lee" }, emergencyContact: { name: "Daniel", phone: "416-555-0142", relationship: "Son",
      textWhenUnwell: true } };

  it("says who was emailed and texted", async () => {
    realBackend({ "POST /api/alerts/unwell": [201, ANSWER_SENT] });
    const user = userEvent.setup();
    await start("/session/calf_raise");
    await passSafetyCheck(user);
    await user.click(await screen.findByRole("button", { name: "I feel unwell" }, T));
    expect(await screen.findByText("We emailed Lee, your clinician, to say you stopped because you felt unwell.", {}, T))
      .toBeInTheDocument();
    expect(screen.getByText("We sent Daniel a text asking them to check on you.")).toBeInTheDocument();
  });

  it("a failed email is 'still trying', and an untexted contact isn't claimed", async () => {
    realBackend({ "POST /api/alerts/unwell": [201, { ...ANSWER_SENT, alertSent: false, alerts: [
      { to: "clinician", channel: "email", status: "failed", sentAt: null, error: "Throttling" },
      { to: "emergency_contact", channel: "sms", status: "skipped", sentAt: null, error: "can't be texted" }] }] });
    const user = userEvent.setup();
    await start("/session/calf_raise");
    await passSafetyCheck(user);
    await user.click(await screen.findByRole("button", { name: "I feel unwell" }, T));
    expect(await screen.findByText("We saved that you stopped. We are still trying to tell Lee, your clinician.", {}, T))
      .toBeInTheDocument();
    expect(screen.queryByText(/We sent Daniel a text/)).toBeNull();
    expect(screen.queryByText(/We emailed/)).toBeNull();
  });
});
