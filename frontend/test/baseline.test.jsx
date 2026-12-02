// Baselines on the clinician side (mock mode): the "First session in clinic" section on a patient's page,
// and recording a baseline. The camera steps are stand-ins here: CameraSetup and LiveSession have their
// own tests (session.test.jsx, live.test.jsx).
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp } from "./renderApp.jsx";

const RUTH = "00000000-0000-4000-8000-000000000016";
const T = { timeout: 5000 };
vi.mock("@/data/exercises.js", async (importOriginal) => {
  const original = await importOriginal();
  const EXERCISES = {
    ...original.EXERCISES,
    balance_hold: {
      id: "balance_hold",
      name: "Balance hold",
      kind: "hold",
      sides: "each",
      perSide: true,
      camera: null,
      tracking: "manual",
      defaultTarget: { seconds: 10 },
    },
  };
  return { ...original, EXERCISES, getExercise: (id) => EXERCISES[id] ?? null };
});

const camera = { start: vi.fn(), stop: vi.fn(), status: "idle" };
vi.mock("@/hooks/useCamera.js", () => ({ useCamera: () => camera }));
vi.mock("@/components/session/CameraSetup.jsx", () => ({
  default: ({ onReady, onManual, leaveLabel }) => (
    <div>
      <h1>Camera setup</h1>
      <button onClick={onReady}>Camera ready</button>
      <button onClick={onManual}>{leaveLabel}</button>
    </div>
  ),
}));
const recording = (reps) => ({
  recording: {
    liveReps: reps,
    payload:
      reps === null
        ? null
        : {
            payload_version: "1",
            session_id: `s-${reps}-${Math.random()}`,
            exercise_id: "sit_to_stand",
            client: { live_rep_estimate: reps },
          },
  },
});
vi.mock("@/components/session/LiveSession.jsx", () => ({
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
  return renderApp(path, { account: "mock-lee" });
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
    expect(rows.map((r) => r.querySelector("p").textContent)).toEqual([
      "Arm raises to the side",
      "Sit to stand",
      "Side leg raises",
    ]);
    for (const [index, exercise] of ["arm_abduction", "sit_to_stand", "side_leg_raise"].entries()) {
      expect(within(rows[index]).getByRole("link", { name: "Practise with camera" })).toHaveAttribute(
        "href",
        `/clinician/patients/${RUTH}/baseline/${exercise}`,
      );
    }
  });

  it("patients already exercising before baselines show as introduced", async () => {
    await start("/clinician/patients/00000000-0000-4000-8000-000000000012");
    await h1("Harold");
    expect(section()).toHaveTextContent("Every exercise has been introduced");
    expect(section()).toHaveTextContent("Already doing it before first sessions were recorded");
    const links = within(section()).getAllByRole("link", { name: "Practise again" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/clinician/patients/00000000-0000-4000-8000-000000000012/baseline/arm_abduction",
      "/clinician/patients/00000000-0000-4000-8000-000000000012/baseline/sit_to_stand",
      "/clinician/patients/00000000-0000-4000-8000-000000000012/baseline/side_leg_raise",
    ]);
  });
});

describe("recording a baseline", () => {
  const path = `/clinician/patients/${RUTH}/baseline/sit_to_stand`;

  it.each([
    ["arm_abduction", "arm"],
    ["side_leg_raise", "leg"],
  ])("assigns an announced side to the %s baseline", async (exerciseId, limb) => {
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
    const api = await import("@/api/index.js");
    vi.spyOn(api, "uploadBaselineSession").mockResolvedValueOnce({
      session_id: "unstable",
      calibration: { calibration_status: "not_still" },
      baselineCheck: { usableReps: 0, needed: 3, ok: false },
      reps: Array.from({ length: 3 }, (_, rep_index) => ({ rep_index, is_usable: true })),
    });
    const user = userEvent.setup();
    await start(path);
    await user.click(await screen.findByRole("button", { name: "Start camera" }, T));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Finish with 3" }));
    await h1("Not enough clear reps");
    expect(screen.getByRole("alert")).toHaveTextContent("tracked joint positions were not stable enough");
    expect(screen.getAllByText("No: standing camera check failed")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: "Approve for home" })).not.toBeInTheDocument();
  });

  it("records 3 good reps, shows each rep, and approving unlocks the exercise", async () => {
    const user = userEvent.setup();
    await start(path);
    await h1("Practise sit to stand with Ruth");
    await user.click(screen.getByRole("button", { name: "Start camera" }));
    expect(camera.start).toHaveBeenCalled();
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    expect(await h1("Live, aiming for 3")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Finish with 3" }));
    expect(camera.stop).toHaveBeenCalled();
    expect(await h1("Ready to do this at home?")).toBeInTheDocument();
    expect(screen.getByText("3 clear of 3 needed")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Each rep, as measured" })).getAllByRole("row")).toHaveLength(4);
    await user.type(screen.getByLabelText("Note (optional)"), "Good depth");
    await user.click(screen.getByRole("button", { name: "Approve for home" }));

    await h1("Ruth");
    expect(screen.getByRole("status")).toHaveTextContent("Sit to stand is now unlocked for Ruth at home.");
    const row = within(section()).getAllByRole("listitem")[1];
    expect(row).toHaveTextContent("Practised with the camera, 3 clear reps");
    expect(row).toHaveTextContent("“Good depth”");
  });

  it("too few usable reps can't be approved: record again", async () => {
    const user = userEvent.setup();
    await start(path);
    await user.click(await screen.findByRole("button", { name: "Start camera" }, T));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Finish with 2" }));
    expect(await h1("Not enough clear reps")).toBeInTheDocument();
    expect(screen.getByText("2 clear of 3 needed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve for home" })).not.toBeInTheDocument();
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

  it.each([
    [
      "sit_to_stand",
      "a clear space and a sturdy chair",
      "in front of the chair",
      "3 careful sit-to-stands",
      ["Knee bend", "Forward lean"],
    ],
    [
      "arm_abduction",
      "room to lift both arms out to the sides",
      "with their arms by their sides",
      "3 careful arm raises",
      ["Arm lift", "Side lean"],
    ],
    [
      "side_leg_raise",
      "a sturdy support to hold, like a chair or a walker",
      "holding the support",
      "3 careful side leg raises",
      ["Leg lift", "Side lean"],
    ],
  ])("the %s baseline describes that exercise", async (exerciseId, space, place, ask, columns) => {
    const api = await import("@/api/index.js");
    vi.spyOn(api, "uploadBaselineSession").mockResolvedValueOnce({
      session_id: `measured-${exerciseId}`,
      baselineCheck: { usableReps: 3, needed: 3, ok: true },
      reps: Array.from({ length: 3 }, (_, rep_index) => ({
        rep_index,
        is_usable: true,
        rep_duration_ms: 2000,
        knee_rom_deg: 80,
        trunk_lean_max_deg: 30,
        arm_peak_elevation_deg: 85,
        arm_trunk_side_lean_deg: 4,
        leg_peak_abduction_deg: 25,
        leg_trunk_side_lean_deg: 6,
      })),
    });
    const user = userEvent.setup();
    await start(`/clinician/patients/${RUTH}/baseline/${exerciseId}`);
    const intro = (await screen.findByRole("button", { name: "Start camera" }, T)).closest("section");
    expect(intro).toHaveTextContent(space);
    expect(intro).toHaveTextContent(place);
    expect(intro).toHaveTextContent(ask);
    if (exerciseId === "arm_abduction") expect(intro).not.toHaveTextContent(/chair|sit-to-stand/);
    expect(intro).not.toHaveTextContent(/baseline|compared/i);
    await user.click(screen.getByRole("button", { name: "Start camera" }));
    await user.click(await screen.findByRole("button", { name: "Camera ready" }));
    await user.click(await screen.findByRole("button", { name: "Finish with 3" }));
    await h1("Ready to do this at home?");
    const headers = within(screen.getByRole("table", { name: "Each rep, as measured" })).getAllByRole("columnheader");
    expect(headers.map((th) => th.textContent)).toEqual(["Rep", "Time", ...columns, "Usable?"]);
  });

  it("an exercise the camera can't count can't be recorded", async () => {
    await start(`/clinician/patients/${RUTH}/baseline/balance_hold`);
    expect(await h1("The camera can’t record this exercise")).toBeInTheDocument();
  });
});
