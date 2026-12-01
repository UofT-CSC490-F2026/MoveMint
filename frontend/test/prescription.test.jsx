// Prescriptions (sets, side, position, load, rest, days): the words patients and clinicians read, the
// plan editor, Today, and sessions that go set by set with a rest between sets.
import { screen, within } from "@testing-library/react";
import axe from "axe-core";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { getExercise } from "@/data/exercises.js";
import {
  combineParts,
  describeAmount,
  describeDays,
  describeForClinician,
  describePrescription,
  restBefore,
  sessionParts,
} from "@/lib/prescription.js";
import { renderApp } from "./renderApp.jsx";

// Two kinds of exercise the registry (exercises/*.json) has none of right now, for these tests only, so
// the screens keep working for any exercise added later: tap-to-count with no sides or load, and a
// timed hold on each side.
vi.mock("@/data/exercises.js", async (importOriginal) => {
  const original = await importOriginal();
  const manual = { bodyArea: "lower", sides: "none", perSide: false, loads: false, camera: null, tracking: "manual" };
  const EXERCISES = {
    ...original.EXERCISES,
    marching: {
      ...manual,
      id: "marching",
      name: "Marching",
      kind: "reps",
      positions: ["standing_with_support", "standing"],
      defaultTarget: { reps: 10 },
      instructions: "Hold the chair and march on the spot.",
      pictogram: "marching",
    },
    balance_hold: {
      ...manual,
      id: "balance_hold",
      name: "Balance hold",
      kind: "hold",
      sides: "each",
      perSide: true,
      positions: ["standing_with_support", "standing"],
      defaultTarget: { seconds: 10 },
      instructions: "Hold the chair, lift one foot and balance.",
      pictogram: "balance_hold",
    },
  };
  return { ...original, EXERCISES, getExercise: (id) => EXERCISES[id] ?? null };
});

const T = { timeout: 5000 };
const marching = getExercise("marching");
const hold = getExercise("balance_hold");
const UPPER = { id: "arm_raise", name: "Arm raises", bodyArea: "upper", kind: "reps", perSide: true };

describe("in plain words", () => {
  it("says the amount, then side, position and load when set", () => {
    expect(describePrescription(marching, { target: { reps: 10 } })).toEqual(["10 times"]);
    expect(
      describePrescription(marching, { target: { reps: 10 }, sets: 2, position: "standing_with_support" }),
    ).toEqual(["2 sets of 10 times", "Standing, holding a support"]);
    expect(describeAmount(hold, { target: { seconds: 10 } })).toBe("10 seconds each side");
    expect(describePrescription(hold, { target: { seconds: 10 }, side: "left" })).toEqual([
      "10 seconds",
      "Left leg only",
    ]);
    expect(
      describePrescription(UPPER, {
        target: { reps: 8 },
        sets: 3,
        side: "right",
        position: "seated",
        load: { description: "Red band" },
      }),
    ).toEqual(["3 sets of 8 times", "Right arm only", "Sitting down", "Use: Red band"]);
  });

  it("days, and what clinicians read", () => {
    expect(describeDays(null)).toBe("Every day");
    expect(describeDays(["fri", "mon", "wed"])).toBe("Mondays, Wednesdays and Fridays");
    expect(describeDays(["tue"], { short: true })).toBe("Tue");
    expect(describeForClinician(marching, { target: { reps: 10 }, sets: 2, daysOfWeek: ["mon", "thu"] })).toBe(
      "2 sets of 10 times · Mon, Thu · 30 s rest (default)",
    );
    expect(
      describeForClinician(UPPER, {
        target: { reps: 8 },
        load: { description: "Water bottle", kg: 0.5 },
        sets: 2,
        restSeconds: 45,
      }),
    ).toBe("2 sets of 8 times each side · Use: Water bottle · 0.5 kg · Every day · 45 s rest");
    expect(describeForClinician(null, { target: { reps: 1 } })).toBe("");
  });

  it("a session's parts: each set, each side; rest only between sets", () => {
    expect(sessionParts(marching, { target: { reps: 10 } })).toEqual([{ set: 1, side: null }]);
    const parts = sessionParts(hold, { target: { seconds: 10 }, sets: 2 });
    expect(parts).toEqual([
      { set: 1, side: "left" },
      { set: 1, side: "right" },
      { set: 2, side: "left" },
      { set: 2, side: "right" },
    ]);
    expect(sessionParts(hold, { target: { seconds: 10 }, side: "right" })).toEqual([{ set: 1, side: "right" }]);
    expect(parts.map((_, i) => restBefore(parts, i, { sets: 2, restSeconds: 20 }))).toEqual([0, 0, 20, 0]);
    expect(restBefore(parts, 2, { sets: 2 })).toBe(30); // the app's default
  });

  it("combines what was done, set by set and each side's total", () => {
    expect(
      combineParts([
        { set: 1, side: "left", reps: 0, seconds: 10 },
        { set: 1, side: "right", reps: 0, seconds: 8 },
        { set: 2, side: "left", reps: 0, seconds: 10 },
      ]),
    ).toEqual({
      sets: [
        {
          set: 1,
          sides: [
            { side: "left", reps: 0, seconds: 10 },
            { side: "right", reps: 0, seconds: 8 },
          ],
        },
        { set: 2, sides: [{ side: "left", reps: 0, seconds: 10 }] },
      ],
      sides: [
        { side: "left", reps: 0, seconds: 20 },
        { side: "right", reps: 0, seconds: 8 },
      ],
    });
  });
});

// --------------------------------------------------------------------------------------- against the API

const ITEM = { sets: 1, side: null, position: null, load: null, restSeconds: null, daysOfWeek: null };
const PLAN = {
  date: "2026-11-23",
  timezone: "America/Toronto",
  patient: { firstName: "Margaret" },
  plan: [
    {
      id: 41,
      exerciseId: "marching",
      target: { reps: 3 },
      minutes: 3,
      ...ITEM,
      sets: 2,
      restSeconds: 2,
      position: "standing_with_support",
      status: "next",
    },
    { id: 43, exerciseId: "balance_hold", target: { seconds: 10 }, minutes: 2, ...ITEM, side: "left", status: "later" },
  ],
};
const DETAIL = {
  asOf: "2026-11-23T15:00:00Z",
  patient: {
    id: "p1",
    firstName: "Ada",
    timezone: "America/Toronto",
    joinedAt: "2026-11-01T00:00:00Z",
    status: "active",
  },
  reasons: [],
  unacknowledgedUnwell: 0,
  emergencyContact: null,
  plan: {
    today: "2026-11-23",
    upcoming: [],
    current: [
      {
        id: 5,
        exerciseId: "marching",
        target: { reps: 10 },
        minutes: 2,
        ...ITEM,
        sets: 2,
        restSeconds: 45,
        daysOfWeek: ["mon", "wed", "fri"],
        order: 0,
        startDate: "2026-11-01",
        endDate: null,
      },
    ],
  },
  progress: {
    from: "2026-11-17",
    to: "2026-11-23",
    timezone: "America/Toronto",
    days: [],
    totals: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
    byExercise: [],
    lastActivityAt: null,
  },
  recentResults: [],
  unwellReports: [],
  notes: [],
  planHistory: [],
  baselines: [],
};

function realBackend(role = "patient", detail = DETAIL) {
  vi.stubEnv("VITE_USE_MOCKS", "false");
  vi.stubEnv("VITE_DEV_TOKEN", "tok");
  const calls = [];
  const routes = {
    "GET /api/me": [200, { id: "u1", role, first_name: role === "patient" ? "Margaret" : "Lee" }],
    "GET /api/today": [200, PLAN],
    "POST /api/results": [201, PLAN],
    "GET /api/patients/p1?days=7": [200, detail],
    "GET /api/patients/p1?days=28": [200, detail],
    "PUT /api/patients/p1/plan": [200, { startDate: "2026-11-23", items: [] }],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url, init = {}) => {
      const key = `${init.method ?? "GET"} ${url}`;
      calls.push({ key, body: init.body && JSON.parse(init.body) });
      const [status, body] = routes[key] ?? [404, { error: "nope" }];
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    }),
  );
  return calls;
}

async function start(path) {
  return renderApp(path);
}

async function passSafetyCheck(user) {
  await screen.findAllByRole("checkbox", {}, T);
  for (const box of screen.getAllByRole("checkbox")) await user.click(box);
  await user.click(screen.getAllByRole("button").find((b) => /ready|start|begin/i.test(b.textContent)));
}

describe("Today", () => {
  it("says each exercise's prescription in plain words", async () => {
    realBackend();
    await start("/");
    expect(await screen.findByText("2 sets of 3 times", {}, T)).toBeInTheDocument();
    expect(screen.getByText("10 seconds")).toBeInTheDocument(); // left only: not "each side"
    expect(screen.getByText(/2 sets of 3 times · Standing, holding a support\. We begin/)).toBeInTheDocument();
  });
});

describe("a session, set by set", () => {
  it("does set 1, rests until they're ready, does set 2, then saves both sets", async () => {
    const calls = realBackend();
    const user = userEvent.setup();
    await start("/session/marching");
    await passSafetyCheck(user);
    expect(await screen.findByText(/Set 1 of 2/, {}, T)).toBeInTheDocument();
    for (let i = 0; i < 3; i += 1) await user.click(screen.getByRole("button", { name: "I did one" }));
    await user.click(screen.getByRole("button", { name: /Next: set 2/ }));
    // Rest: a countdown, and nothing starts until they say so.
    expect(await screen.findByText("seconds of rest", {}, T)).toBeInTheDocument();
    expect(screen.getByText(/Next: Set 2 of 2/)).toBeInTheDocument();
    expect(await screen.findByText("Ready when you are", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "I did one" })).toBeNull();
    await user.click(screen.getByRole("button", { name: /I’m ready/ }));
    expect(await screen.findByText(/Set 2 of 2/, {}, T)).toBeInTheDocument();
    for (let i = 0; i < 2; i += 1) await user.click(screen.getByRole("button", { name: "I did one" }));
    await user.click(screen.getByRole("button", { name: "Stop" }));
    await user.click(await screen.findByRole("button", { name: "Yes, stop" }, T));
    // Summary: over both sets, and how many sets.
    expect(await screen.findByText(/2 of 2 sets/, {}, T)).toBeInTheDocument();
    expect(screen.getByText("of 6 times")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /Just right/ }));
    await user.click(screen.getByRole("button", { name: "Save and go to Today" }));
    const saved = await vi.waitFor(
      () => calls.find((c) => c.key === "POST /api/results") ?? Promise.reject(new Error("not yet")),
    );
    expect(saved.body).toMatchObject({
      exerciseId: "marching",
      planItemId: 41,
      stoppedEarly: true,
      sets: [
        { set: 1, sides: [{ side: null, reps: 3, seconds: 0 }] },
        { set: 2, sides: [{ side: null, reps: 2, seconds: 0 }] },
      ],
      sides: [{ side: null, reps: 5, seconds: 0 }],
    });
    expect(saved.body.setsPlanned).toBeUndefined(); // only for the summary
  });

  it("Stop during the rest keeps the sets already done", async () => {
    const calls = realBackend();
    const user = userEvent.setup();
    await start("/session/marching");
    await passSafetyCheck(user);
    for (let i = 0; i < 3; i += 1) await user.click(await screen.findByRole("button", { name: "I did one" }, T));
    await user.click(screen.getByRole("button", { name: /Next: set 2/ }));
    await screen.findByText(/seconds of rest|Ready when you are/, {}, T);
    await user.click(screen.getByRole("button", { name: "Stop" }));
    await user.click(await screen.findByRole("button", { name: "Yes, stop" }, T));
    expect(await screen.findByText(/1 of 2 sets/, {}, T)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save and go to Today" }));
    const saved = await vi.waitFor(
      () => calls.find((c) => c.key === "POST /api/results") ?? Promise.reject(new Error("not yet")),
    );
    expect(saved.body.sets).toEqual([{ set: 1, sides: [{ side: null, reps: 3, seconds: 0 }] }]);
  });

  it("one side only: no switching sides", async () => {
    realBackend();
    const user = userEvent.setup();
    await start("/session/balance_hold");
    await passSafetyCheck(user);
    const bar = await screen.findByText(/Left side/, {}, T);
    expect(bar).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Start" }));
    await user.click(await screen.findByRole("button", { name: "I put my foot down" }, T));
    expect(await screen.findByRole("button", { name: /Finish/ }, T)).toBeInTheDocument();
    expect(screen.queryByText(/right side/i)).toBeNull();
  });
});

describe("plan editor", () => {
  it("edits sets, rest, side, position and days, previews them, and saves them", async () => {
    const calls = realBackend("clinician");
    const user = userEvent.setup();
    await start("/clinician/patients/p1/plan");
    await screen.findByRole("heading", { level: 1, name: "Change Ada’s plan" }, T);
    // The saved prescription is shown as it is.
    expect(screen.getByLabelText("Sets")).toHaveValue(2);
    expect(screen.getByLabelText("Rest between sets (s)")).toHaveValue(45);
    expect(screen.getByLabelText("Marching on Tuesdays")).not.toBeChecked();
    expect(screen.queryByLabelText("Side")).toBeNull(); // marching raises aren't done on each side
    expect(screen.queryByLabelText(/Use/)).toBeNull(); // nor do they take a load
    await user.selectOptions(screen.getByLabelText("Position"), "standing");
    await user.click(screen.getByLabelText("Marching on Tuesdays"));
    // Add a balance hold on the left only.
    await user.click(screen.getByRole("button", { name: "Add an exercise" }));
    const added = within(screen.getByRole("group", { name: "Exercises, in order" }))
      .getAllByRole("listitem")
      .at(-1);
    await user.selectOptions(within(added).getByLabelText("Exercise"), "balance_hold");
    await user.type(within(added).getByLabelText(/^Target/), "15");
    await user.selectOptions(within(added).getByLabelText("Side"), "left");
    const preview = screen.getByRole("region", { name: /What Ada will see/ });
    expect(
      within(preview)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "Marching · 2 sets of 10 times · Standing, no support · about 2 minutes (Mondays, Tuesdays, Wednesdays and Fridays only)",
      "Balance hold · 15 seconds · Left leg only · about 2 minutes",
    ]);
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    const put = await vi.waitFor(
      () => calls.find((c) => c.key === "PUT /api/patients/p1/plan") ?? Promise.reject(new Error("not yet")),
    );
    expect(put.body.items).toEqual([
      {
        exerciseId: "marching",
        target: { reps: 10 },
        minutes: 2,
        sets: 2,
        side: null,
        position: "standing",
        load: null,
        restSeconds: 45,
        daysOfWeek: ["mon", "tue", "wed", "fri"],
      },
      {
        exerciseId: "balance_hold",
        target: { seconds: 15 },
        minutes: 2,
        sets: 1,
        side: "left",
        position: null,
        load: null,
        restSeconds: null,
        daysOfWeek: null,
      },
    ]);
  });

  it("checks sets, rest and days before saving", async () => {
    const calls = realBackend("clinician");
    const user = userEvent.setup();
    await start("/clinician/patients/p1/plan");
    await screen.findByRole("heading", { level: 1, name: "Change Ada’s plan" }, T);
    await user.clear(screen.getByLabelText("Sets"));
    await user.type(screen.getByLabelText("Sets"), "6");
    for (const day of ["Mondays", "Wednesdays", "Fridays"])
      await user.click(screen.getByLabelText(`Marching on ${day}`));
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    expect(await screen.findByRole("alert", {}, T)).toHaveTextContent("Fix 2 things below");
    expect(screen.getByText("Marching: Enter 1 to 5 sets.")).toBeInTheDocument();
    expect(screen.getByText("Marching: Choose at least one day.")).toBeInTheDocument();
    expect(calls.some((c) => c.key === "PUT /api/patients/p1/plan")).toBe(false);
  });

  it("leaves out an exercise that's no longer offered, says so, and saves without it", async () => {
    const retired = { ...DETAIL.plan.current[0], id: 6, exerciseId: "calf_raise", order: 1 };
    const calls = realBackend("clinician", {
      ...DETAIL,
      plan: { ...DETAIL.plan, current: [...DETAIL.plan.current, retired] },
    });
    const user = userEvent.setup();
    await start("/clinician/patients/p1/plan");
    await screen.findByRole("heading", { level: 1, name: "Change Ada’s plan" }, T);
    expect(screen.getByRole("note")).toHaveTextContent("No longer offered, so left out of this plan: calf_raise.");
    expect(screen.getAllByLabelText(/^Target/)).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    const put = await vi.waitFor(
      () => calls.find((c) => c.key === "PUT /api/patients/p1/plan") ?? Promise.reject(new Error("not yet")),
    );
    expect(put.body.items.map((item) => item.exerciseId)).toEqual(["marching"]);
  });

  it("the patient page shows each prescription", async () => {
    realBackend("clinician");
    await start("/clinician/patients/p1");
    expect(await screen.findByText("2 sets of 10 times · Mon, Wed, Fri · 45 s rest", {}, T)).toBeInTheDocument();
  });
});

describe("accessibility", () => {
  // As in a11y.test.jsx: jsdom has no CSS, so hide the wide-screen nav like a phone would.
  const style = document.createElement("style");
  style.textContent = ".hidden { display: none; }";
  document.head.append(style);
  const problems = async (container) =>
    (
      await axe.run(container, { rules: { "color-contrast": { enabled: false } }, resultTypes: ["violations"] })
    ).violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);

  it("the rest screen and a plan with every field have no axe problems", async () => {
    realBackend();
    const user = userEvent.setup();
    await start("/session/marching");
    await passSafetyCheck(user);
    for (let i = 0; i < 3; i += 1) await user.click(await screen.findByRole("button", { name: "I did one" }, T));
    await user.click(screen.getByRole("button", { name: /Next: set 2/ }));
    await screen.findByText(/seconds of rest|Ready when you are/, {}, T);
    expect(await problems(document.body)).toEqual([]);
  });

  it("the plan editor with errors showing", async () => {
    realBackend("clinician");
    const user = userEvent.setup();
    await start("/clinician/patients/p1/plan");
    await screen.findByRole("heading", { level: 1, name: "Change Ada’s plan" }, T);
    for (const day of ["Mondays", "Wednesdays", "Fridays"])
      await user.click(screen.getByLabelText(`Marching on ${day}`));
    await user.click(screen.getByRole("button", { name: "Save plan" }));
    await screen.findByRole("alert", {}, T);
    expect(await problems(document.body)).toEqual([]);
  });
});
