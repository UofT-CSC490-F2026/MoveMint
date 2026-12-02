// The full-screen camera screens and what goes with them: words on screen in Settings (never hidden
// while sound is off), correcting a miscount on the summary, "I'm ready" by raising a hand after a rest,
// and the one-time tip that the exercise screen can be changed in Settings.
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/auth/AuthContext.jsx";
import DisplaySettings from "@/components/settings/DisplaySettings.jsx";
import CameraSetup from "@/components/session/CameraSetup.jsx";
import RestBetweenSets from "@/components/session/RestBetweenSets.jsx";
import Summary, { adjustCount } from "@/components/session/Summary.jsx";
import { effectiveCaptions } from "@/lib/display.js";
import { pose } from "./poses.js";

const EXERCISE = {
  id: "sit_to_stand",
  kind: "reps",
  name: "Sit to stand",
  pictogram: "sit_to_stand",
  defaultTarget: { reps: 10 },
};

function fakeCamera() {
  const listeners = new Set();
  let t = 0;
  return {
    status: "ready",
    attach() {},
    subscribe: (fn) => (listeners.add(fn), () => listeners.delete(fn)),
    videoRef: { current: null },
    stop() {},
    start() {},
    preload: () => Promise.resolve(),
    feed(ms, make) {
      act(() => {
        for (const end = t + ms; t < end; t += 1000 / 30) for (const fn of listeners) fn(make(), t, {});
      });
    },
  };
}

describe("words on screen", () => {
  it("are hidden only when chosen and the sound is on", () => {
    expect(effectiveCaptions({ captions: null }, true)).toBe(true);
    expect(effectiveCaptions({ captions: false }, true)).toBe(false);
    expect(effectiveCaptions({ captions: false }, false)).toBe(true);
  });

  it("Settings: Hide can't be chosen while sound is off", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AuthProvider>
          <DisplaySettings camera />
        </AuthProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("radiogroup", { name: "Words on screen" })).toBeInTheDocument();
    expect(
      within(screen.getByRole("radiogroup", { name: "Words on screen" })).getByRole("radio", { name: /^Show/ }),
    ).toBeChecked();
    await user.click(
      within(screen.getByRole("radiogroup", { name: "Words on screen" })).getByRole("radio", { name: /^Hide/ }),
    );
    expect(JSON.parse(localStorage.getItem("movemint.display")).captions).toBe(false);
    await user.click(screen.getByRole("radio", { name: /^Sound off/ }));
    expect(
      within(screen.getByRole("radiogroup", { name: "Words on screen" })).getByRole("radio", { name: /^Hide/ }),
    ).toBeDisabled();
    expect(
      within(screen.getByRole("radiogroup", { name: "Words on screen" })).getByRole("radio", { name: /^Show/ }),
    ).toBeChecked(); // shown again while the sound is off
    expect(screen.getByText("Words on screen stay on while sound is off.")).toBeInTheDocument();
  });
});

describe("correcting the count on the summary", () => {
  const result = {
    exerciseId: "sit_to_stand",
    kind: "reps",
    mode: "live",
    target: { reps: 10 },
    stoppedEarly: false,
    sets: [
      { set: 1, sides: [{ side: null, reps: 10, seconds: 0 }] },
      { set: 2, sides: [{ side: null, reps: 9, seconds: 0 }] },
    ],
    sides: [{ side: null, reps: 19, seconds: 0 }],
    setsPlanned: 2,
    startedAt: "2026-11-27T10:00:00Z",
    endedAt: "2026-11-27T10:05:00Z",
  };

  it("changes the last set and the total, never below zero", () => {
    const up = adjustCount(result, null, 1);
    expect(up.sides[0].reps).toBe(20);
    expect(up.sets[1].sides[0].reps).toBe(10);
    let down = result;
    for (let i = 0; i < 25; i += 1) down = adjustCount(down, null, -1);
    expect(down.sides[0].reps).toBe(0);
    expect(down.sets.map((s) => s.sides[0].reps)).toEqual([0, 0]);
  });

  it("saves the corrected count", async () => {
    const onSave = vi.fn(() => Promise.resolve());
    render(
      <MemoryRouter>
        <Summary exercise={EXERCISE} result={result} stepLabel="Step 4 of 4" onSave={onSave} onLeave={() => {}} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: "One more" }));
    expect(screen.getByText("20")).toBeInTheDocument();
    expect(screen.getByText("Count corrected. It is saved when you press Save.")).toBeInTheDocument();
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save and go to Today" })));
    expect(onSave.mock.calls[0][1].sides[0].reps).toBe(20);
  });
});

describe("after a rest, on camera", () => {
  it("raising one hand means I'm ready", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const onReady = vi.fn();
    render(
      <MemoryRouter>
        <RestBetweenSets
          exercise={EXERCISE}
          seconds={30}
          nextLabel="Set 2 of 2"
          subtitle="Rest"
          camera={camera}
          onReady={onReady}
          onStop={() => {}}
          onUnwell={() => {}}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText(/raise one hand, or press/)).toBeInTheDocument();
    camera.feed(1000, () => pose());
    expect(onReady).not.toHaveBeenCalled();
    camera.feed(2000, () => pose({ hand: true }));
    expect(onReady).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});

describe("the settings tip on Find your spot", () => {
  it("shows the first time they are seen in place, and not again", () => {
    const tip = "You can change how this screen looks in Settings.";
    for (const expected of [true, false]) {
      vi.useFakeTimers();
      const camera = fakeCamera();
      const { unmount } = render(
        <MemoryRouter>
          <CameraSetup
            exercise={EXERCISE}
            stepLabel="Step 2 of 4"
            camera={camera}
            onReady={() => {}}
            onManual={() => {}}
          />
        </MemoryRouter>,
      );
      camera.feed(2500, () => pose());
      expect(screen.getByText("I can see you. Stand still.")).toBeInTheDocument();
      expect(screen.queryByText("3")).not.toBeInTheDocument();
      expect(Boolean(screen.queryByText(tip))).toBe(expected);
      unmount();
      vi.useRealTimers();
    }
  });
});
