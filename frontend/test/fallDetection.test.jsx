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
  it("does not infer a fall from missing, multiple, low-confidence or stale poses", () => {
    for (const invalid of [nobody, () => ({ landmarks: [pose().landmarks[0], pose().landmarks[0]] }),
      () => { const p = fallen(); p.landmarks[0][11].visibility = 0.2; return p; }]) {
      const d = createFallDetector();
      feed(d, 0, 500, () => pose());
      feed(d, 550, 950, fallen);
      d.update(invalid(), 1000);
      expect(feed(d, 1050, 3000, fallen)).toEqual([]);
    }
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    expect(feed(d, 2000, 4000, fallen)).toEqual([]);
  });
  it("does not flag someone already lying down without a tracked descent", () => {
    expect(feed(createFallDetector(), 0, 4000, fallen)).toEqual([]);
  });
});

describe("fall detector diagnostics", () => {
  it("says which check blocked detection on each frame", () => {
    const d = createFallDetector();
    d.update(pose(), 0);
    expect(d.inspect().reason).toBe("no_upright_frame");
    feed(d, 50, 500, () => pose());
    expect(d.inspect()).toMatchObject({ reason: "tilt_too_low", upright: true });
    const blurred = fallen();
    blurred.landmarks[0][23].visibility = 0.3;
    d.update(blurred, 550);
    expect(d.inspect()).toMatchObject({ reason: "low_visibility", historyCleared: true });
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
    for (let t = 0; t <= 500; t += 50) { d.update(pose(), t); debug.push(null, d.inspect(), t); }
    debug.push("calibrating", null, 550);
    const s = debug.summary();
    expect(s.latest.gate).toBe("calibrating");
    expect(s.reasons).toMatchObject({ no_upright_frame: expect.any(Number), tilt_too_low: expect.any(Number), calibrating: 1 });
    expect(s.peaks.tilt).toBeLessThan(35);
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
