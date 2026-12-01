import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { createFallDetector } from "@/lib/pose/fallDetection.js";
import FallCheckIn, { FALL_CHECK_IN_MS } from "@/components/session/FallCheckIn.jsx";
import { answerFrom } from "@/lib/speech/voiceAnswer.js";
import { speak } from "@/lib/speech/speech.js";
import { createFallDebugLog } from "@/components/session/FallDebug.jsx";
import { pose, nobody } from "./poses.js";

vi.mock("@/lib/speech/speech.js", () => ({ speak: vi.fn(), stopSpeaking: vi.fn() }));

function fallen() {
  const result = pose({ hipY: 0.8 });
  for (const i of [11, 12]) {
    result.landmarks[0][i].x += 0.2;
    result.landmarks[0][i].y = 0.78;
  }
  return result;
}
// Hips at hipY, torso `len` long (0.25 as in pose()), leaning `deg` from upright in the 16:9 picture.
function tilted(deg, hipY = 0.5, len = 0.25) {
  const result = pose({ hipY });
  const rad = (deg * Math.PI) / 180;
  for (const [i, side] of [
    [11, -0.06],
    [12, 0.06],
  ]) {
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
    for (const invalid of [
      nobody,
      () => ({ landmarks: [pose().landmarks[0], pose().landmarks[0]] }),
      () => {
        const p = fallen();
        p.landmarks[0][11].visibility = 0.2;
        return p;
      },
    ]) {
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
      expect(feed(d, 1050, 1600, fallen)).toEqual([
        { type: "suspected_fall", trigger: "fast_drop", detectedAtMs: 1550 },
      ]);
    }
  });
  it("still catches a fall while tracking flickers between nobody and two people on the floor", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    const flicker = (t) =>
      [fallen(), fallen(), nobody(), fallen(), { landmarks: [pose().landmarks[0], pose().landmarks[0]] }][(t / 50) % 5];
    expect(feed(d, 550, 4000, flicker)).toHaveLength(1);
  });
  it("flags a slow, slumping fall whose descent is too gradual for the fast-drop rule", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    // Three seconds to tip over and sink, then lying.
    expect(feed(d, 550, 3500, (t) => tilted(((t - 500) / 3000) * 85, 0.5 + ((t - 500) / 3000) * 0.3))).toEqual([]);
    const events = feed(d, 3550, 9000, () => tilted(85, 0.8));
    expect(events).toHaveLength(1);
    expect(events[0].trigger).toBe("lying_after_upright");
  });
  it("measures the hips against standing, not a kneel or sit just before lying down", () => {
    // Your mat test: stand, kneel (upright, hips already low), then lie with the hips a little higher.
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    feed(d, 550, 4500, () => tilted(0, 0.85));
    const events = feed(d, 4550, 9000, () => tilted(77, 0.8));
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
    const events = feed(d, 7550, 15000, wobble);
    expect(events).toHaveLength(1);
    expect(events[0].trigger).toBe("lying_after_upright");
  });
  it("keeps the lying count through a few seconds unseen, and confirms only if still lying when seen again", () => {
    // Your fourth mat test: lying, then about 3 s of no person / two people, then lying again.
    const lie = () => tilted(150, 0.8, 0.1);
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    expect(feed(d, 550, 1500, lie)).toEqual([]);
    expect(feed(d, 1550, 4500, nobody)).toEqual([]);
    expect(feed(d, 4550, 4600, lie)).toEqual([
      { type: "suspected_fall", trigger: "lying_after_upright", detectedAtMs: 4550 },
    ]);

    const up = createFallDetector();
    feed(up, 0, 500, () => pose());
    feed(up, 550, 1500, lie);
    feed(up, 1550, 4500, nobody);
    expect(feed(up, 4550, 8000, () => pose())).toEqual([]); // back on their feet: no question
  });
  it("needs 2 s clearly tipped over, or 3 s foreshortened, so a quick bend or reach doesn't count", () => {
    // Kneel first (upright, hips low) so only the lying rule is measured, not a fast drop.
    const start = () => {
      const d = createFallDetector();
      feed(d, 0, 500, () => pose());
      feed(d, 550, 2500, () => tilted(0, 0.85));
      return d;
    };
    const tipped = start();
    expect(feed(tipped, 2550, 4500, () => tilted(95, 0.85))).toEqual([]);
    expect(feed(tipped, 4550, 4600, () => tilted(95, 0.85))).toHaveLength(1);

    const short = start();
    expect(feed(short, 2550, 5500, () => tilted(45, 0.85, 0.15))).toEqual([]);
    expect(feed(short, 5550, 5600, () => tilted(45, 0.85, 0.15))).toHaveLength(1);

    const bend = start(); // bent to the floor for under 2 s, then back up
    expect(feed(bend, 2550, 4450, () => tilted(150, 0.9, 0.1))).toEqual([]);
    expect(feed(bend, 4550, 10000, () => pose())).toEqual([]);
  });
  it("catches lying straight toward the camera, barely tilted but much shorter, after 3 s", () => {
    // Live session: torso 0.26 standing, 0.13 on the floor, tilt 15-22 degrees throughout.
    const down = (t) => tilted([17, 19, 21, 18][(t / 50) % 4], 0.85, 0.12);
    const quick = createFallDetector();
    feed(quick, 0, 500, () => pose());
    expect(feed(quick, 550, 2500, down)).toEqual([]);
    expect(feed(quick, 2550, 4000, () => pose())).toEqual([]);
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    const events = feed(d, 550, 4000, down);
    expect(events).toHaveLength(1);
    expect(events[0]).toMatchObject({ trigger: "lying_after_upright" });
    expect(events[0].detectedAtMs).toBeGreaterThanOrEqual(3550);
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

describe("going down, then out of view", () => {
  const blurred = () => {
    const p = fallen();
    for (const i of [11, 12, 23, 24]) p.landmarks[0][i].visibility = 0.2;
    return p;
  };
  const goDown = (d, end = 2000) => feed(d, 550, end, () => tilted(31, 0.75, 0.12)); // your third mat test

  it("asks after 10 s unseen when the last view was going down, even through a mistaken giant detection", () => {
    const d = createFallDetector();
    feed(d, 0, 500, () => pose());
    goDown(d);
    expect(d.inspect().wentDown).toBe(true);
    expect(feed(d, 2050, 6000, blurred)).toEqual([]);
    d.update(tilted(10, 0.5, 0.74), 6050); // oversized "person": not a sighting
    expect(d.inspect().reason).toBe("implausible_size");
    expect(feed(d, 6100, 11950, blurred)).toEqual([]);
    expect(feed(d, 12000, 12100, nobody)).toEqual([
      { type: "suspected_fall", trigger: "lost_after_going_down", detectedAtMs: 12000 },
    ]);
  });
  it("never asks for someone who walks out of view standing, sits out of view, or got up before leaving", () => {
    const walked = createFallDetector();
    feed(walked, 0, 500, () => pose());
    expect(feed(walked, 550, 20000, nobody)).toEqual([]);

    const seated = createFallDetector(); // hips low but torso upright and full length: sitting in the chair
    feed(seated, 0, 500, () => pose());
    feed(seated, 550, 2000, () => tilted(5, 0.75, 0.24));
    expect(seated.inspect().wentDown).toBe(false);
    expect(feed(seated, 2050, 20000, blurred)).toEqual([]);

    const recovered = createFallDetector();
    feed(recovered, 0, 500, () => pose());
    goDown(recovered);
    feed(recovered, 2050, 3000, () => pose()); // stood up again
    expect(feed(recovered, 3050, 20000, nobody)).toEqual([]);
  });
  it("accepts visibility down to 0.5, like the rest of the app", () => {
    const d = createFallDetector();
    const dim = pose();
    for (const i of [11, 12, 23, 24]) dim.landmarks[0][i].visibility = 0.55;
    d.update(dim, 0);
    expect(d.inspect().reason).not.toBe("low_visibility");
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
    for (let t = 0; t <= 500; t += 50) {
      d.update(t ? pose() : fallen(), t);
      debug.push(null, d.inspect(), t);
    }
    debug.push("calibrating", null, 550);
    const s = debug.summary();
    expect(s.latest.gate).toBe("calibrating");
    expect(s.reasons).toMatchObject({
      no_upright_frame: expect.any(Number),
      tilt_too_low: expect.any(Number),
      calibrating: 1,
    });
    expect(s.peaks.tilt).toBeGreaterThan(65);
    expect(log.mock.calls.map((c) => c[1])).toEqual(["no_upright_frame", "tilt_too_low", "calibrating"]);
  });
});

describe("fall check-in", () => {
  afterEach(() => vi.useRealTimers());
  it("reports an unanswered check-in once after 90 seconds, asking again every 30 seconds", () => {
    vi.useFakeTimers();
    vi.mocked(speak).mockClear();
    const onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={vi.fn()} notifyContact={false} />);
    expect(FALL_CHECK_IN_MS).toBe(90000);
    expect(screen.getByRole("timer")).toHaveTextContent("90 seconds to answer");
    act(() => vi.advanceTimersByTime(89999));
    expect(onHelp).not.toHaveBeenCalled();
    // The first question, then again at 30 and 60 seconds (the last saying what happens next); always spoken.
    const said = vi.mocked(speak).mock.calls.map((c) => c[0]);
    expect(said.map((text) => text.startsWith("Are you okay?"))).toEqual([false, true, true]);
    expect(said[1]).not.toMatch(/care team/);
    expect(said[2]).toMatch(/care team/);
    expect(vi.mocked(speak).mock.calls.every((c) => c[1].force)).toBe(true);
    act(() => vi.advanceTimersByTime(10001));
    expect(onHelp).toHaveBeenCalledExactlyOnceWith("unanswered");
  });
  it("cancels escalation when the person says they are okay", () => {
    vi.useFakeTimers();
    const onOkay = vi.fn(),
      onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={onOkay} />);
    fireEvent.click(screen.getByRole("button", { name: /I'm okay/ }));
    act(() => vi.advanceTimersByTime(100000));
    expect(onOkay).toHaveBeenCalledTimes(1);
    expect(onHelp).not.toHaveBeenCalled();
  });
  it("says how the emergency contact will be told", () => {
    const { unmount } = render(<FallCheckIn onHelp={vi.fn()} onOkay={vi.fn()} notifyContact />);
    expect(
      screen.getByText(/we will try to tell your care team and email your emergency contact\./),
    ).toBeInTheDocument();
    unmount();
    render(<FallCheckIn onHelp={vi.fn()} onOkay={vi.fn()} notifyContact contactBy="text" />);
    expect(screen.getByText(/and text your emergency contact\./)).toBeInTheDocument();
  });
  it("allows help immediately and does not send again at the deadline", () => {
    vi.useFakeTimers();
    const onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={vi.fn()} notifyContact />);
    fireEvent.click(screen.getByRole("button", { name: "I need help" }));
    act(() => vi.advanceTimersByTime(100000));
    expect(onHelp).toHaveBeenCalledExactlyOnceWith("requested_help");
  });
});

// A stand-in for the browser's speech recognition: say() delivers what was "heard".
function fakeRecognition() {
  const made = [];
  class FakeRecognition {
    constructor() {
      made.push(this);
      this.running = false;
    }
    start() {
      this.running = true;
    }
    abort() {
      this.running = false;
    }
    say(text) {
      if (!this.running) return;
      this.onresult?.({ resultIndex: 0, results: [[{ transcript: text }]] });
    }
  }
  vi.stubGlobal("webkitSpeechRecognition", FakeRecognition);
  return { latest: () => made.at(-1), made };
}

describe("answering the fall check-in by voice", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.mocked(speak).mockReset();
  });
  const speakAndFinish = () => vi.mocked(speak).mockImplementation((text, options) => options?.onEnd?.());

  it("understands okay and help, and treats 'not okay' as help", () => {
    expect(answerFrom("I'm okay")).toBe("okay");
    expect(answerFrom("I’m fine")).toBe("okay");
    expect(answerFrom("yes I am alright")).toBe("okay");
    expect(answerFrom("help")).toBe("help");
    expect(answerFrom("I'm not okay")).toBe("help");
    expect(answerFrom("I can't get up")).toBe("help");
    expect(answerFrom("the weather is nice")).toBe(null);
  });
  it("listens once the question has been spoken, and 'I'm okay' ends the check-in", () => {
    vi.useFakeTimers();
    speakAndFinish();
    const mic = fakeRecognition();
    const onOkay = vi.fn(),
      onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={onOkay} />);
    act(() => vi.advanceTimersByTime(500));
    expect(screen.getByText(/Listening. Say/)).toBeInTheDocument();
    act(() => mic.latest().say("I'm okay"));
    expect(onOkay).toHaveBeenCalledTimes(1);
    act(() => vi.advanceTimersByTime(100000));
    expect(onHelp).not.toHaveBeenCalled();
  });
  it("logs what it hears to the console with ?debugFall=1, and nothing without it", async () => {
    const { listenForAnswer } = await import("@/lib/speech/voiceAnswer.js");
    vi.useFakeTimers();
    const mic = fakeRecognition();
    const log = vi.fn();
    const onAnswer = vi.fn();
    const listen = listenForAnswer({ onAnswer, log });
    listen.resume();
    act(() => vi.advanceTimersByTime(500));
    mic.latest().say("the weather");
    mic.latest().say("I'm okay");
    const lines = log.mock.calls.map((c) => c.join(" "));
    expect(lines).toContain('[voice] heard interim "the weather" -> no answer');
    expect(lines).toContain('[voice] heard interim "I\'m okay" -> okay');
    expect(onAnswer).toHaveBeenCalledExactlyOnceWith("okay");
    listen.stop();
    const quiet = vi.spyOn(console, "log");
    speakAndFinish();
    render(<FallCheckIn onHelp={vi.fn()} onOkay={vi.fn()} />);
    act(() => vi.advanceTimersByTime(500));
    act(() => mic.latest().say("hello"));
    expect(quiet.mock.calls.filter((c) => c[0] === "[voice]")).toEqual([]);
  });
  it("waits before asking again while it hears someone talking", () => {
    vi.useFakeTimers();
    speakAndFinish();
    const mic = fakeRecognition();
    render(<FallCheckIn onHelp={vi.fn()} onOkay={vi.fn()} />);
    act(() => vi.advanceTimersByTime(25000));
    act(() => mic.latest().say("where is my phone")); // talking, but not an answer
    act(() => vi.advanceTimersByTime(7000)); // 32 s: would have asked at 30 s
    expect(vi.mocked(speak)).toHaveBeenCalledTimes(1);
    act(() => vi.advanceTimersByTime(1500)); // 8 s after the talking
    expect(vi.mocked(speak)).toHaveBeenCalledTimes(2);
  });
  it("saying help sends the report straight away", () => {
    vi.useFakeTimers();
    speakAndFinish();
    const mic = fakeRecognition();
    const onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={vi.fn()} />);
    act(() => vi.advanceTimersByTime(500));
    act(() => mic.latest().say("help me"));
    expect(onHelp).toHaveBeenCalledExactlyOnceWith("requested_help");
  });
  it("does not listen while the app is talking, so it can't answer itself", () => {
    vi.useFakeTimers();
    vi.mocked(speak).mockImplementation(() => {}); // still talking: onEnd not called yet
    const mic = fakeRecognition();
    const onOkay = vi.fn();
    render(<FallCheckIn onHelp={vi.fn()} onOkay={onOkay} />);
    act(() => vi.advanceTimersByTime(1000));
    expect(mic.made.every((r) => !r.running)).toBe(true);
    mic.made.forEach((r) => r.say("say I'm okay"));
    expect(onOkay).not.toHaveBeenCalled();
    expect(screen.queryByText(/Listening. Say/)).not.toBeInTheDocument();
  });
  it("still works by button and timer where the browser has no speech recognition", () => {
    vi.useFakeTimers();
    speakAndFinish();
    const onHelp = vi.fn();
    render(<FallCheckIn onHelp={onHelp} onOkay={vi.fn()} />);
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.queryByText(/Listening. Say/)).not.toBeInTheDocument();
    act(() => vi.advanceTimersByTime(90000));
    expect(onHelp).toHaveBeenCalledExactlyOnceWith("unanswered");
  });
});
