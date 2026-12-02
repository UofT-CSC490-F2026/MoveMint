// Where to stand and how the laptop is angled (lib/pose/framing.js), the outline, and the raised-hand stop.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import CameraSetup from "@/components/session/CameraSetup.jsx";
import { bodyOutline, outlineCentre } from "@/lib/pose/bodyOutline.js";
import { cameraTilt, checkFraming } from "@/lib/pose/framing.js";
import { HAND_HOLD_MS, createHandStop, handRaised, bothHandsRaised } from "@/lib/pose/handStop.js";
import { nobody, pose } from "./poses.js";
import { stopSpeaking } from "@/lib/speech/speech.js";

/** The test pose moved and scaled in the picture: nose and ankle heights are chosen, hips at image x. */
function placed({ hipX = 0.5, nose = 0.15, ankles = 0.85, hidden = [], tilt = 0, roll = 0 } = {}) {
  const result = pose({ hipX });
  const scale = (ankles - nose) / 0.7;
  result.landmarks[0] = result.landmarks[0].map((p, i) => ({
    ...p,
    y: nose + (p.y - 0.15) * scale,
    visibility: hidden.includes(i) ? 0.1 : 1,
  }));
  const [a, b] = [tilt, roll].map((d) => (d * Math.PI) / 180);
  const world = result.worldLandmarks[0];
  const along = (up, x) => ({
    x: x + up * Math.sin(b),
    y: -up * Math.cos(a) * Math.cos(b),
    z: up * Math.sin(a),
    visibility: 1,
  });
  for (const [left, right, up, x] of [
    [11, 12, 0.5, 0.2],
    [23, 24, 0, 0.1],
    [25, 26, -0.45, 0.1],
    [27, 28, -0.9, 0.1],
  ]) {
    world[left] = along(up, -x);
    world[right] = along(up, x);
  }
  return result;
}
const code = (options) => checkFraming(placed(options)).code;

describe("where to stand", () => {
  it("asks for the middle of the picture, clear of the corner cards", () => {
    for (const hipX of [0.36, 0.5, 0.64]) expect(code({ hipX })).toBe("ok");
    for (const hipX of [0.06, 0.2, 0.3]) expect(code({ hipX })).toBe("left"); // the camera's left is the patient's right, so: step left
    for (const hipX of [0.7, 0.8, 0.94]) expect(code({ hipX })).toBe("right");
    expect(checkFraming(placed({ hipX: 0.25 })).message).toBe("Take a small step to your left, to the middle");
  });

  it("gives one instruction at a time", () => {
    expect(checkFraming(nobody()).code).toBe("none");
    expect(checkFraming({ landmarks: [[], []], worldLandmarks: [[], []] }).code).toBe("many");
    expect(code({ hidden: [0] })).toBe("head");
    expect(code({ hidden: [27] })).toBe("feet");
    expect(code({ hidden: [25] })).toBe("feet");
    expect(code({ nose: 0.1, ankles: 1.0 })).toBe("close");
    expect(code({ nose: 0.4, ankles: 0.7 })).toBe("far");
  });
});

describe("laptop angle", () => {
  it("suggests a tilt when the body would fit but is cut off at the top or bottom", () => {
    expect(checkFraming(placed({ nose: 0.4, ankles: 1.0 })).message).toBe("Tilt the laptop screen forward a little");
    expect(checkFraming(placed({ nose: 0.03, ankles: 0.7 })).message).toBe("Tilt the laptop screen back a little");
  });

  it("suggests a change when the camera looks too far up, down or sideways", () => {
    expect(cameraTilt(placed({ tilt: 25 }).worldLandmarks[0]).pitch).toBeCloseTo(25);
    expect(code({ tilt: 25 })).toBe("tilt_forward");
    expect(code({ tilt: -25 })).toBe("tilt_back");
    expect(code({ roll: 25 })).toBe("level");
    expect(code({ tilt: 10 })).toBe("ok");
  });
});

describe("the outline", () => {
  it("follows the person, stays in the picture, and is centred when nobody is there", () => {
    expect(outlineCentre(nobody())).toBe(0.5);
    expect(outlineCentre(pose({ hipX: 0.3 }))).toBeCloseTo(0.3);
    expect(outlineCentre(pose({ hipX: 0.99 }))).toBe(0.9);
    const a = bodyOutline(0.3, 1280, 720);
    const b = bodyOutline(0.7, 1280, 720);
    expect(b.head.x - a.head.x).toBeCloseTo(0.4 * 1280);
    for (const [, y] of [...a.body, ...b.body]) expect(y > 0 && y < 720).toBe(true);
  });
});

describe("raised hand", () => {
  const withWrist = (y, visibility = 1) => {
    const points = pose().landmarks[0];
    points[15] = { x: 0.6, y: 0.5, visibility: 1 };
    points[16] = { x: 0.4, y, visibility };
    return points;
  };

  it("is one visible wrist above the head: not at the sides, crossed, held forward or hidden", () => {
    expect(handRaised(withWrist(0.05))).toBe(true);
    for (const y of [0.5, 0.35, 0.25, 0.14]) expect(handRaised(withWrist(y))).toBe(false);
    expect(handRaised(withWrist(0.05, 0.1))).toBe(false);
    expect(handRaised(null)).toBe(false);
  });

  it("must be held; a short dropout is fine, waving is not", () => {
    const hold = (isUp) => {
      const hand = createHandStop();
      for (let t = 0; t < 8000; t += 33) if (hand.update(isUp(t), t).done) return t;
      return null;
    };
    expect(hold(() => true)).toBeGreaterThanOrEqual(HAND_HOLD_MS);
    expect(hold((t) => t < 500 || t > 650)).toBeLessThan(HAND_HOLD_MS + 100);
    expect(hold((t) => t % 1000 < 500)).toBeNull();
  });

  it("requires both visible wrists above the head to stop", () => {
    expect(bothHandsRaised(pose({ hands: true }).landmarks[0])).toBe(true);
    expect(bothHandsRaised(pose().landmarks[0])).toBe(false);
    expect(bothHandsRaised(null)).toBe(false);
    for (const wrist of [15, 16]) {
      const points = pose({ hands: true }).landmarks[0];
      points[wrist].y = 0.5;
      expect(bothHandsRaised(points)).toBe(false);
      points[wrist].y = 0.14; // Near the nose is not above the head.
      expect(bothHandsRaised(points)).toBe(false);
      points[wrist].y = 0.04;
      points[wrist].visibility = 0.1;
      expect(bothHandsRaised(points)).toBe(false);
    }
  });
});

describe("finding the spot", () => {
  it("continues after an unrelated interruption, but Help waits for a fresh confirmation", () => {
    const spoken = vi.spyOn(window.speechSynthesis, "speak");
    const { feed, onReady } = setup();
    feed(2000, () => pose());
    fireEvent.click(screen.getByRole("button", { name: "Help" }));
    act(() => vi.advanceTimersByTime(10_000));
    expect(onReady).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Back to finding my spot" }));
    expect(spoken.mock.calls.at(-1)[0].text).toBe("I can see you. Stand still.");
    expect(screen.queryByText("Position check in")).not.toBeInTheDocument();
    act(() => stopSpeaking()); // a non-lifecycle interruption should not strand the screen
    expect(screen.getByText("Position check in")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(3000));
    expect(onReady).toHaveBeenCalledOnce();
  });

  function setup() {
    vi.useFakeTimers();
    const listeners = new Set();
    let t = 0;
    const camera = {
      status: "ready",
      attach() {},
      subscribe: (fn) => (listeners.add(fn), () => listeners.delete(fn)),
      videoRef: { current: null },
      stop() {},
      start() {},
      preload: () => Promise.resolve(),
    };
    const onReady = vi.fn();
    render(
      <MemoryRouter>
        <CameraSetup
          exercise={{ name: "Sit to stand" }}
          stepLabel="Step 2 of 4"
          camera={camera}
          onReady={onReady}
          onManual={() => {}}
        />
      </MemoryRouter>,
    );
    const feed = (ms, make) =>
      act(() => {
        for (const start = t; t < start + ms; t += 1000 / 30) for (const fn of listeners) fn(make(t - start), t, {});
      });
    return { feed, onReady };
  }

  it("waits until they have stopped walking in, then moves on by itself", () => {
    const spoken = vi.spyOn(window.speechSynthesis, "speak");
    const { feed, onReady } = setup();
    feed(3000, (ms) => pose({ size: 0.7 + ms / 8500 })); // about one step closer every second
    expect(screen.queryByText("I can see you. Stand still.")).not.toBeInTheDocument();
    feed(1700, () => pose());
    expect(screen.getByText("I can see you. Stand still.")).toBeInTheDocument();
    expect(screen.queryByText("3")).not.toBeInTheDocument();
    expect(spoken.mock.calls.map(([line]) => line.text).join(" ")).not.toMatch(/get ready|\bbegin\b/i);
    act(() => vi.advanceTimersByTime(3000));
    expect(onReady).not.toHaveBeenCalled();
    act(() => spoken.mock.calls.at(-1)[0].onend());
    expect(screen.getByText("Position check in")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(3000));
    expect(onReady).toHaveBeenCalledTimes(1);
  });
});
