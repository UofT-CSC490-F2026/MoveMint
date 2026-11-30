// Baselines on the clinician side (mock mode): the "First session in clinic" section on a patient's page,
// and recording a baseline. The camera steps are stand-ins here: CameraSetup and LiveSession have their
// own tests (session.test.jsx, live.test.jsx).
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const RUTH = "00000000-0000-4000-8000-000000000016";
const T = { timeout: 5000 };
vi.mock("../src/data/exercises.js", async (importOriginal) => {
  const original = await importOriginal();
  const EXERCISES = { ...original.EXERCISES, balance_hold: { id: "balance_hold", name: "Balance hold", kind: "hold",
    sides: "each", perSide: true, camera: null, tracking: "manual", defaultTarget: { seconds: 10 } } };
  return { ...original, EXERCISES, getExercise: (id) => EXERCISES[id] ?? null };
});

const camera = { start: vi.fn(), stop: vi.fn(), status: "idle" };
vi.mock("../src/lib/useCamera.js", () => ({ useCamera: () => camera }));
vi.mock("../src/components/session/CameraSetup.jsx", () => ({
  default: ({ onReady, onManual, leaveLabel }) => (
    <div>
      <h1>Camera setup</h1>
      <button onClick={onReady}>Camera ready</button>
      <button onClick={onManual}>{leaveLabel}</button>
    </div>
  ),
}));
const recording = (reps) => ({ recording: { liveReps: reps, payload: reps === null ? null : {
  payload_version: "1", session_id: `s-${reps}-${Math.random()}`, exercise_id: "sit_to_stand", client: { live_rep_estimate: reps } } } });
vi.mock("../src/components/session/LiveSession.jsx", () => ({
  default: ({ target, side, onFinish, onUnwell }) => (
    <div data-side={side}>
      <h1>Live, aiming for {target.reps}</h1>
      <button onClick={() => onFinish(recording(3))}>Finish with 3</button>
      <button onClick={() => onFinish(recording(2))}>Finish with 2</button>
      <button onClick={() => onFinish(recording(null))}>Finish with nothing</button>
      <button onClick={() => onUnwell({})}>Unwell</button>
    </div>
  ),
}));

async function start(path) {
  sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: "mock:mock-lee" }));
  const { default: App } = await import("../src/App.jsx");
  const { AuthProvider } = await import("../src/auth/AuthContext.jsx");
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}
const h1 = (name) => screen.findByRole("heading", { level: 1, name }, T);
const section = () => screen.getByRole("region", { name: "First session in clinic" });

describe("first session in clinic", () => {
  it("offers camera baseline recordings for each locked exercise", async () => {
    await start(`/clinician/patients/${RUTH}`);
    await h1("Ruth");
    expect(screen.getAllByText("Needs first session").length).toBeGreaterThan(0);
    expect(section()).toHaveTextContent("Ruth can’t do 3 exercises at home until you’ve introduced them in clinic.");
    const rows = within(section()).getAllByRole("listitem");
    expect(rows.map((r) => r.querySelector("p").textContent)).toEqual(["Arm raises to the side", "Sit to stand", "Side leg raises"]);
    for (const [index, exercise] of ["arm_abduction", "sit_to_stand", "side_leg_raise"].entries()) {
      expect(within(rows[index]).getByRole("link", { name: "Record baseline" })).toHaveAttribute(
        "href", `/clinician/patients/${RUTH}/baseline/${exercise}`);
    }
  });

  it("patients already exercising before baselines show as introduced", async () => {
    await start("/clinician/patients/00000000-0000-4000-8000-000000000012");
    await h1("Harold");
    expect(section()).toHaveTextContent("Every exercise has been introduced");
    expect(section()).toHaveTextContent("Already doing it before first sessions were recorded");
    const links = within(section()).getAllByRole("link", { name: "Record a new baseline" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/clinician/patients/00000000-0000-4000-8000-000000000012/baseline/arm_abduction",
      "/clinician/patients/00000000-0000-4000-8000-000000000012/baseline/sit_to_stand",
      "/clinician/patients/00000000-0000-4000-8000-000000000012/baseline/side_leg_raise",
    ]);
  });
});

describe("recording a baseline", () => {
  const path = `/clinician/patients/${RUTH}/baseline/sit_to_stand`;

  it.each([["arm_abduction", "arm"], ["side_leg_raise", "leg"]])("assigns an announced side to the %s baseline", async (exerciseId, limb) => {
    const user = userEvent.setup();
    await start(`/clinician/patients/${RUTH}/baseline/${exerciseId}`);
    await screen.findByRole("button", { name: "Start camera" }, T);
    expect(screen.getByText(new RegExp(`using their left ${limb}`))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Start camera" }));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    const heading = await h1("Live, aiming for 3");
    expect(heading.parentElement).toHaveAttribute("data-side", "left");
  });

  it("explains a failed standing check and does not label the rejected baseline reps usable", async () => {
    const api = await import("../src/api/index.js");
    vi.spyOn(api, "uploadBaselineSession").mockResolvedValueOnce({
      session_id: "unstable", calibration: { calibration_status: "not_still" },
      baselineCheck: { usableReps: 0, needed: 3, ok: false },
      reps: Array.from({ length: 3 }, (_, rep_index) => ({ rep_index, is_usable: true })),
    });
    const user = userEvent.setup();
    await start(path);
    await user.click(await screen.findByRole("button", { name: "Start camera" }, T));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Finish with 3" }));
    await h1("Not enough usable reps");
    expect(screen.getByRole("alert")).toHaveTextContent("tracked joint positions were not stable enough");
    expect(screen.getAllByText("No: standing camera check failed")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: "Use as baseline" })).not.toBeInTheDocument();
  });

  it("records 3 good reps, shows each rep, and approving unlocks the exercise", async () => {
    const user = userEvent.setup();
    await start(path);
    await h1("Record Ruth’s baseline: Sit to stand");
    await user.click(screen.getByRole("button", { name: "Start camera" }));
    expect(camera.start).toHaveBeenCalled();
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    expect(await h1("Live, aiming for 3")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Finish with 3" }));
    expect(camera.stop).toHaveBeenCalled();
    expect(await h1("Use this as the baseline?")).toBeInTheDocument();
    expect(screen.getByText("3 usable of 3 needed")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Each rep, as measured" })).getAllByRole("row")).toHaveLength(4);
    await user.type(screen.getByLabelText("Note (optional)"), "Good depth");
    await user.click(screen.getByRole("button", { name: "Use as baseline" }));

    await h1("Ruth");
    expect(screen.getByRole("status")).toHaveTextContent("Sit to stand is now unlocked for Ruth at home.");
    const row = within(section()).getAllByRole("listitem")[1];
    expect(row).toHaveTextContent("Recorded with the camera, 3 usable reps");
    expect(row).toHaveTextContent("“Good depth”");
  });

  it("too few usable reps can't be approved: record again", async () => {
    const user = userEvent.setup();
    await start(path);
    await user.click(await screen.findByRole("button", { name: "Start camera" }, T));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Finish with 2" }));
    expect(await h1("Not enough usable reps")).toBeInTheDocument();
    expect(screen.getByText("2 usable of 3 needed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use as baseline" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Record again" }));
    expect(await screen.findByRole("heading", { name: "Camera setup" })).toBeInTheDocument();
  });

  it("stopping, feeling unwell or recording nothing goes back to the start, saying why", async () => {
    const user = userEvent.setup();
    await start(path);
    await user.click(await screen.findByRole("button", { name: "Start camera" }, T));
    await user.click(await screen.findByRole("button", { name: "Go back" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Recording stopped. Nothing was saved.");

    await user.click(screen.getByRole("button", { name: "Start camera" }));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Unwell" }));
    expect(await screen.findByRole("status")).toHaveTextContent("felt unwell");

    await user.click(screen.getByRole("button", { name: "Start camera" }));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Finish with nothing" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Nothing was recorded");
  });

  it("an exercise the camera can't count can't be recorded", async () => {
    await start(`/clinician/patients/${RUTH}/baseline/balance_hold`);
    expect(await h1("The camera can’t record this exercise")).toBeInTheDocument();
  });
});
