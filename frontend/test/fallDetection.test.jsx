import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { createFallDetector } from "../src/lib/fallDetection.js";
import FallCheckIn from "../src/components/session/FallCheckIn.jsx";
import { createFallDebugLog } from "../src/components/session/FallDebug.jsx";
import { pose, nobody } from "./poses.js";

vi.mock("../src/lib/speech.js", () => ({ speak: vi.fn(), stopSpeaking: vi.fn() }));

function fallen() {
  const result = pose({ hipY: 0.8 });
  for (const i of [11, 12]) { result.landmarks[0][i].x += 0.2; result.landmarks[0][i].y = 0.78; }
  return result;
}
// Hips at hipY, torso `len` long (0.25 as in pose()), leaning `deg` from upright in the 16:9 picture.
function tilted(deg, hipY = 0.5, len = 0.25) {
  const result = pose({ hipY });
  const rad = (deg * Math.PI) / 180;
  for (const [i, side] of [[11, -0.06], [12, 0.06]]) {
    result.landmarks[0][i].x = 0.5 + side + (len * Math.sin(rad)) / (16 / 9);
    result.landmarks[0][i].y = hipY - len * Math.cos(rad);
  }
  return result;
}
function feed(detector, start, end, make) {
  const events = [];
  for (let t = start; t <= end; t += 50) {
    const event = detector.update(make(t), t);
    if (event) events.push(event);
  }
  return events;
}

describe("camera fall detection", () => {
  it("requires descent followed by persistent fallen posture, emits once, and resets", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    expect(feed(d, 550, 1200, fallen)).toEqual([]);
    expect(feed(d, 1250, 2500, fallen)).toHaveLength(1);
    expect(feed(d, 2550, 3000, fallen)).toEqual([]);
    d.reset();
    feed(d, 3100, 3600, () => pose());
    expect(feed(d, 3650, 5000, fallen)).toHaveLength(1);
  });
  it("does not confuse ordinary sitting, forward lean or a brief tracking flip with a fall", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    expect(feed(d, 550, 2000, () => pose({ hipY: 0.7, knee: 90 }))).toEqual([]);
    feed(d, 2050, 2600, () => pose());
    expect(feed(d, 2650, 2800, fallen)).toEqual([]);
    expect(feed(d, 2850, 4500, () => pose())).toEqual([]);
  });
  it("never infers a fall from missing, multiple, low-confidence or stale poses alone", () => {
    for (const invalid of [nobody, () => ({ landmarks: [pose().landmarks[0], pose().landmarks[0]] }),
      () => { const p = fallen(); p.landmarks[0][11].visibility = 0.2; return p; }]) {
      const d = createFallDetector();
      feed(d, 0, 500, () => pose());
      expect(feed(d, 550, 5000, invalid)).toEqual([]);
    }
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    expect(feed(d, 2000, 4000, fallen)).toEqual([]);
  });
  it("does not flag someone already lying down without a tracked descent", () => {
    expect(feed(createFallDetector(), 0, 4000, fallen)).toEqual([]);
  });
});

describe("fall detection through tracking flicker and slow falls", () => {
  it("skips a brief dropout during a fall instead of starting over", () => {
    for (const invalid of [nobody, () => ({ landmarks: [fallen().landmarks[0], fallen().landmarks[0]] })]) {
      const d = createFallDetector();
      feed(d, 0, 500, () => pose());
      feed(d, 550, 950, fallen);
      d.update(invalid(), 1000);
      expect(d.inspect()).toMatchObject({ tolerated: true, historyCleared: false });
      expect(feed(d, 1050, 1600, fallen)).toEqual([{ type: "suspected_fall", trigger: "fast_drop", detectedAtMs: 1550 }]);
    }
  });
  it("still catches a fall while tracking flickers between nobody and two people on the floor", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    const flicker = (t) => [fallen(), fallen(), nobody(), fallen(), { landmarks: [pose().landmarks[0], pose().landmarks[0]] }][(t / 50) % 5];
    expect(feed(d, 550, 4000, flicker)).toHaveLength(1);
  });
  it("forgets the motion after a long dropout, so the fallen posture must be seen again for long enough", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    feed(d, 550, 700, fallen);
    feed(d, 750, 1500, nobody);
    expect(feed(d, 1550, 3500, fallen)).toEqual([]);
    expect(feed(d, 3550, 3600, fallen)).toEqual([{ type: "suspected_fall", trigger: "lying_after_upright", detectedAtMs: 3550 }]);
  });
  it("flags a slow, slumping fall whose descent is too gradual for the fast-drop rule", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    // Three seconds to tip over and sink, then lying.
    expect(feed(d, 550, 3500, (t) => tilted(((t - 500) / 3000) * 85, 0.5 + ((t - 500) / 3000) * 0.3))).toEqual([]);
    const events = feed(d, 3550, 6000, () => tilted(85, 0.8));
    expect(events).toHaveLength(1);
    expect(events[0].trigger).toBe("lying_after_upright");
  });
  it("measures the hips against standing, not a kneel or sit just before lying down", () => {
    // Your mat test: stand, kneel (upright, hips already low), then lie with the hips a little higher.
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    feed(d, 550, 4500, () => tilted(0, 0.85));
    const events = feed(d, 4550, 7000, () => tilted(77, 0.8));
    expect(events).toHaveLength(1);
    expect(events[0].trigger).toBe("lying_after_upright");
  });
  it("forgets standing after the standing window, then needs upright again", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    feed(d, 550, 16000, () => tilted(0, 0.85)); // kneeling for over 15 s: standing is forgotten
    expect(feed(d, 16050, 19000, () => tilted(77, 0.8))).toEqual([]);
    expect(d.inspect().reason).toBe("drop_too_small");
  });
  it("catches lying partly toward the camera: lower tilt, shorter torso, slow get-down, tracking flicker", () => {
    // Your second mat test: about 7 s from standing to the floor, then lying at 44-62° with the torso
    // looking about half its standing length, and nobody seen every few frames.
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    feed(d, 550, 7500, (t) => tilted(20 + ((t - 550) / 7000) * 25, 0.5 + ((t - 550) / 7000) * 0.3, 0.2));
    const wobble = (t) => ((t / 50) % 6 === 5 ? nobody() : tilted([44, 52, 58, 62, 50][(t / 50) % 5], 0.8, 0.12));
    const events = feed(d, 7550, 11000, wobble);
    expect(events).toHaveLength(1);
    expect(events[0].trigger).toBe("lying_after_upright");
  });
  it("does not treat a forward lean (short, not tilted) or sideways lean (tilted, full length) in the chair as lying", () => {
    for (const lean of [() => tilted(15, 0.75, 0.15), () => tilted(50, 0.75, 0.25)]) {
      const d = createFallDetector();
      feed(d, 0, 500, () => pose());
      expect(feed(d, 550, 6000, lean)).toEqual([]);
    }
  });
  it("does not flag leaning over without the hips going lower, or lying long after last being upright", () => {
    const lean = createFallDetector();
    feed(lean, 0, 500, () => pose());
    expect(feed(lean, 550, 5000, () => tilted(80, 0.5))).toEqual([]);
    expect(lean.inspect().reason).toBe("drop_too_small");
    const late = createFallDetector();
    feed(late, 0, 500, () => pose());
    feed(late, 550, 11000, () => tilted(50, 0.7));
    expect(feed(late, 11050, 15000, () => tilted(85, 0.8))).toEqual([]);
    expect(late.inspect().reason).toBe("no_upright_frame");
  });
});

describe("fall detector diagnostics", () => {
  it("says which check blocked detection on each frame", () => {
    const d = createFallDetector();
    d.update(fallen(), 0);
    expect(d.inspect().reason).toBe("no_upright_frame");
    feed(d, 50, 500, () => pose());
    expect(d.inspect()).toMatchObject({ reason: "tilt_too_low", upright: true });
    const blurred = fallen();
    blurred.landmarks[0][23].visibility = 0.3;
    d.update(blurred, 550);
    expect(d.inspect()).toMatchObject({ reason: "low_visibility", tolerated: true, historyCleared: false });
    expect(d.inspect().visibility[23]).toBe(0.3);
    d.update(pose(), 2000);
    expect(d.inspect()).toMatchObject({ reason: "frame_gap", frameGapMs: 1450 });
  });
  it("reports holding while the fallen posture lasts, then the fall", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    feed(d, 550, 600, fallen);
    expect(d.inspect().reason).toBe("holding");
    expect(feed(d, 650, 1550, fallen)).toHaveLength(1);
    expect(d.inspect().reason).toBe("fall");
    d.update(fallen(), 1600);
    expect(d.inspect().reason).toBe("already_triggered");
  });
  it("keeps recent peaks and counts and logs each change of reason once", () => {
    const log = vi.fn();
    const debug = createFallDebugLog({ log });
    const d = createFallDetector();
    for (let t = 0; t <= 500; t += 50) { d.update(t ? pose() : fallen(), t); debug.push(null, d.inspect(), t); }
    debug.push("calibrating", null, 550);
    const s = debug.summary();
    expect(s.latest.gate).toBe("calibrating");
    expect(s.reasons).toMatchObject({ no_upright_frame: expect.any(Number), tilt_too_low: expect.any(Number), calibrating: 1 });
    expect(s.peaks.tilt).toBeGreaterThan(65);
    expect(log.mock.calls.map((c) => c[1])).toEqual(["no_upright_frame", "tilt_too_low", "calibrating"]);
  });
});

describe("fall check-in", () => {
  afterEach(() => vi.useRealTimers());
  it("reports an unanswered check-in once after 30 seconds", () => {
    vi.useFakeTimers();
    const onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={vi.fn()} notifyContact={false} />);
    act(() => vi.advanceTimersByTime(29999));
    expect(onHelp).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(10001));
    expect(onHelp).toHaveBeenCalledExactlyOnceWith("unanswered");
  });
  it("cancels escalation when the person says they are okay", () => {
    vi.useFakeTimers();
    const onOkay = vi.fn(), onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={onOkay} />);
    fireEvent.click(screen.getByRole("button", { name: /I'm okay/ }));
    act(() => vi.advanceTimersByTime(40000));
    expect(onOkay).toHaveBeenCalledTimes(1);
    expect(onHelp).not.toHaveBeenCalled();
  });
  it("allows help immediately and does not send again at the deadline", () => {
    vi.useFakeTimers();
    const onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={vi.fn()} notifyContact />);
    fireEvent.click(screen.getByRole("button", { name: "I need help" }));
    act(() => vi.advanceTimersByTime(40000));
    expect(onHelp).toHaveBeenCalledExactlyOnceWith("requested_help");
  });
});
