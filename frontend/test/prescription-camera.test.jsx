// Camera sessions with sets: each set is its own recording, uploaded with set_index and side, and the
// result is saved set by set. Also the plan editor's load, for an exercise that takes one (added here,
// as the registry has none yet). Camera steps are stand-ins (they have their own tests).
import { gunzipSync } from "node:zlib";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const T = { timeout: 5000 };
const camera = { start: vi.fn(), stop: vi.fn(), status: "ready", preload: () => Promise.resolve() };
vi.mock("../src/lib/useCamera.js", () => ({ useCamera: () => camera }));
vi.mock("../src/components/session/CameraSetup.jsx", () => ({
  default: ({ onReady }) => <button onClick={onReady}>Camera ready</button>,
}));
let recording = 0;
vi.mock("../src/components/session/LiveSession.jsx", () => ({
  default: ({ onFinish, stepLabel, referenceSessionId }) => (
    <button data-reference={referenceSessionId ?? ""} onClick={() => {
      recording += 1;
      const id = `rec-${recording}`;
      onFinish({ exerciseId: "sit_to_stand", kind: "reps", mode: "live", target: { reps: 5 },
        sides: [{ side: null, reps: 5, seconds: 0 }], stoppedEarly: false, startedAt: "2026-11-25T15:00:00Z",
        endedAt: "2026-11-25T15:01:00Z",
        recording: { liveReps: 5, summary: { version: 1, recordingId: id, liveReps: 5, reps: [], feedback: [] },
          payload: { payload_version: "1", session_id: id, frames: [] } } });
    }}>
      Finish set ({stepLabel})
    </button>
  ),
}));
// An exercise that takes a load and a side, for the plan editor.
vi.mock("../src/data/exercises.js", async (importOriginal) => {
  const original = await importOriginal();
  const armRaise = { id: "arm_raise", name: "Arm raises", bodyArea: "upper", kind: "reps", sides: "each", perSide: true,
    positions: ["seated", "standing"], loads: true, defaultTarget: { reps: 10 }, instructions: "Lift your arm.",
    camera: null, tracking: "manual", pictogram: "arm_raise" };
  const EXERCISES = { ...original.EXERCISES, arm_raise: armRaise };
  return { ...original, EXERCISES, getExercise: (id) => EXERCISES[id] ?? null };
});

const PLAN = { date: "2026-11-25", timezone: "America/Toronto", patient: { firstName: "Ada" }, plan: [
  { id: 42, exerciseId: "sit_to_stand", target: { reps: 5 }, minutes: 3, sets: 2, side: null, position: null, load: null,
    restSeconds: 0, daysOfWeek: null, status: "next" }] };
const DETAIL = { asOf: "2026-11-23T15:00:00Z", patient: { id: "p1", firstName: "Ada", timezone: "America/Toronto",
  joinedAt: "2026-11-01T00:00:00Z", status: "active" }, reasons: [], unacknowledgedUnwell: 0, emergencyContact: null,
  plan: { today: "2026-11-23", upcoming: [], current: [] }, progress: { days: [], totals: {}, byExercise: [] },
  recentResults: [], unwellReports: [], notes: [], planHistory: [], baselines: [] };

function realBackend(role = "patient") {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  const calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url, init = {}) => {
    const method = init.method ?? "GET";
    const gzipped = init.headers?.["Content-Encoding"] === "gzip";
    const text = gzipped ? gunzipSync(Buffer.from(init.body)).toString() : init.body;
    const body = text && JSON.parse(text);
    calls.push({ key: `${method} ${url}`, body });
    let reply = [404, { error: "nope" }];
    if (url === "/api/me") reply = [200, { id: "u1", role, first_name: role === "patient" ? "Ada" : "Lee" }];
    if (url === "/api/today") reply = [200, PLAN];
    if (url === "/api/results") reply = [201, PLAN];
    if (url === "/api/sessions") reply = [200, { session_id: body.session_id }];
    if (url === "/api/reference-sessions") reply = [200, { session_id: body.session_id,
      baselineCheck: { ok: true, usableReps: 3, needed: 3 } }];
    if (url.startsWith("/api/patients/p1?")) reply = [200, DETAIL];
    if (url === "/api/patients/p1/plan") reply = [200, { startDate: "2026-11-23", items: [] }];
    return new Response(JSON.stringify(reply[1]), { status: reply[0], headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

async function start(path) {
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

describe("camera sets", () => {
  it("records references before the workout and passes their id into the exercise", async () => {
    recording = 0;
    const calls = realBackend();
    const user = userEvent.setup();
    await start("/session/sit_to_stand");
    await user.click(await screen.findByRole("button", { name: "Record 3 baseline reps" }, T));
    const safety = async () => {
      await screen.findAllByRole("checkbox", {}, T);
      for (const checkbox of screen.getAllByRole("checkbox")) await user.click(checkbox);
      await user.click(screen.getAllByRole("button").find((button) => /ready/i.test(button.textContent)));
    };
    await safety();
    await user.click(screen.getByRole("button", { name: "Camera ready" }));
    await user.click(screen.getByRole("button", { name: /Finish set \(Baseline:/ }));
    await user.click(await screen.findByRole("button", { name: "Start my exercise" }, T));
    expect(calls.filter((call) => call.key === "POST /api/reference-sessions")).toHaveLength(1);
    expect(calls.some((call) => call.key === "POST /api/results")).toBe(false);
    await safety();
    await user.click(screen.getByRole("button", { name: "Camera ready" }));
    expect(screen.getByRole("button", { name: /Finish set \(Set 1 of 2/ })).toHaveAttribute("data-reference", "rec-1");
  });

  it("records and uploads each set with its number, then saves both sets linked to the first", async () => {
    recording = 0;
    const calls = realBackend();
    const user = userEvent.setup();
    await start("/session/sit_to_stand");
    await user.click(await screen.findByRole("button", { name: "Continue without recording" }, T));
    await screen.findAllByRole("checkbox", {}, T);
    for (const box of screen.getAllByRole("checkbox")) await user.click(box);
    await user.click(screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent)));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }, T));
    await user.click(await screen.findByRole("button", { name: /Finish set \(Set 1 of 2/ }, T));
    // No rest set (0 s): straight into set 2's count-in.
    await user.click(await screen.findByRole("button", { name: /Finish set \(Set 2 of 2/ }, T));
    await user.click(await screen.findByRole("button", { name: "Save and go to Today" }, T));
    await screen.findByRole("heading", { level: 1, name: /Ada/ }, T);
    const uploads = calls.filter((c) => c.key === "POST /api/sessions").map((c) => [c.body.session_id, c.body.set_index, c.body.side]);
    expect(uploads).toEqual([["rec-1", 1, null], ["rec-2", 2, null]]);
    const saved = calls.find((c) => c.key === "POST /api/results").body;
    expect(saved).toMatchObject({ mode: "live", planItemId: 42, recordingId: "rec-1", sessionId: "rec-1",
      sets: [{ set: 1, sides: [{ side: null, reps: 5, seconds: 0 }] }, { set: 2, sides: [{ side: null, reps: 5, seconds: 0 }] }],
      sides: [{ side: null, reps: 10, seconds: 0 }] });
    expect(camera.stop).toHaveBeenCalled();
  });
});

describe("plan editor: load", () => {
  it("offers a side and a load where the exercise allows them, and saves them", async () => {
    const calls = realBackend("clinician");
    const user = userEvent.setup();
    await start("/clinician/patients/p1/plan");
    await screen.findByRole("heading", { level: 1, name: "Change Ada’s plan" }, T);
    await user.click(screen.getByRole("button", { name: "Add an exercise" }));
    const row = within(screen.getByRole("group", { name: "Exercises, in order" })).getAllByRole("listitem").at(-1);
    await user.selectOptions(within(row).getByLabelText("Exercise"), "arm_raise");
    await user.type(within(row).getByLabelText(/^Target/), "8");
    await user.selectOptions(within(row).getByLabelText("Side"), "right");
    await user.selectOptions(within(row).getByLabelText("Position"), "seated");
    await user.type(within(row).getByLabelText("kg (optional)"), "1");
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    expect(await screen.findByText("Arm raises: Say what to use before its weight.", {}, T)).toBeInTheDocument();
    await user.type(within(row).getByLabelText("Use (optional)"), "  Red   band ");
    const preview = screen.getByRole("region", { name: /What Ada will see/ });
    expect(within(preview).getByRole("listitem")).toHaveTextContent(
      "Arm raises · 8 times · Right arm only · Sitting down · Use: Red band · about 2 minutes");
    // Choosing an exercise that takes no load or side clears them.
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    const put = await vi.waitFor(() => calls.find((c) => c.key === "PUT /api/patients/p1/plan") ?? Promise.reject(new Error("not yet")));
    expect(put.body.items).toEqual([{ exerciseId: "arm_raise", target: { reps: 8 }, minutes: 2, sets: 1, side: "right",
      position: "seated", load: { description: "Red band", kg: 1 }, restSeconds: null, daysOfWeek: null }]);
  });

  it("switching to an exercise without a load or side drops them", async () => {
    realBackend("clinician");
    const user = userEvent.setup();
    await start("/clinician/patients/p1/plan");
    await screen.findByRole("heading", { level: 1, name: "Change Ada’s plan" }, T);
    await user.click(screen.getByRole("button", { name: "Add an exercise" }));
    const row = within(screen.getByRole("group", { name: "Exercises, in order" })).getAllByRole("listitem").at(-1);
    await user.selectOptions(within(row).getByLabelText("Exercise"), "arm_raise");
    await user.type(within(row).getByLabelText("Use (optional)"), "Red band");
    await user.selectOptions(within(row).getByLabelText("Side"), "left");
    await user.selectOptions(within(row).getByLabelText("Exercise"), "calf_raise");
    expect(within(row).queryByLabelText("Use (optional)")).toBeNull();
    expect(within(row).queryByLabelText("Side")).toBeNull();
    await user.selectOptions(within(row).getByLabelText("Exercise"), "arm_raise");
    expect(within(row).getByLabelText("Use (optional)")).toHaveValue("");
    expect(within(row).getByLabelText("Side")).toHaveValue("");
  });
});
