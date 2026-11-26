import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import SessionBar from "./SessionBar.jsx";
import SoundToggle from "./SoundToggle.jsx";
import { useFullScreenLayout } from "../AppShell.jsx";
import { ArrowIcon, MinusIcon, PlayIcon, PlusIcon, StopIcon } from "../Icons.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";

const SIDE_NAMES = { left: "Left side", right: "Right side" };
const COUNT_IN_FROM = 3;
const TICK_MS = 100;

// Readable from across the room; at least the 72px signage size, bigger when the window allows.
const BIG_NUMBER = "tabular text-[clamp(4.5rem,18vh,10rem)] font-bold leading-none tracking-[-0.03em]";

/**
 * The exercise screen without a camera, for one part of the session: one set, on one side (or both
 * feet, for exercises that aren't done on each side). Reps: the patient (or a helper) taps, or presses
 * the space bar, once per repetition. Holds: a count-in, then a timer. The session page goes through
 * the parts in order (lib/prescription.js sessionParts), with a rest between sets. Used for exercises
 * with no camera counter, and when the camera cannot be used.
 *
 * part: { set, side }. partLabel: "Set 1 of 2 · Left side" (empty with one set and no side).
 * nextLabel: the button when this part is done ("Next: right side", "Next: set 2", "Finish").
 * onFinish(result, stoppedEarly): result is { side, reps, seconds, startedAt, endedAt } for this part.
 * onUnwell(result): the same, so far.
 */
export default function TapToCount({ exercise, target, part, partLabel, nextLabel, isLast, stepLabel, onFinish, onUnwell }) {
  useFullScreenLayout();
  const side = part.side;
  const [current, setResult] = useState({ side, reps: 0, seconds: 0 });
  const [paused, setPaused] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const startedAt = useRef(new Date().toISOString());
  const headingRef = useRef(null);

  useEffect(() => headingRef.current?.focus(), []);
  useEffect(() => stopSpeaking, []);

  const setCurrent = (change) => setResult((result) => ({ ...result, ...change }));
  const soFar = () => ({ ...current, startedAt: startedAt.current, endedAt: new Date().toISOString() });

  const finish = (stoppedEarly) => {
    stopSpeaking();
    onFinish(soFar(), stoppedEarly);
  };

  const togglePause = () => {
    setConfirmingStop(false);
    if (paused) {
      setPaused(false);
      speak("Carry on when you are ready.");
    } else {
      setPaused(true);
      speak("Paused. Take your time.");
    }
  };

  const askStop = () => {
    setPaused(true);
    setConfirmingStop(true);
  };

  const subtitle = [partLabel, stepLabel].filter(Boolean).join(" · ");
  const Panel = exercise.kind === "hold" ? HoldPanel : RepsPanel;

  return (
    <section aria-labelledby="exercise-heading" className="flex min-h-0 flex-1 flex-col gap-6">
      <SessionBar
        exercise={exercise}
        subtitle={subtitle}
        headingRef={headingRef}
        paused={paused}
        onPause={togglePause}
        onStop={askStop}
        onUnwell={() => {
          stopSpeaking();
          onUnwell(soFar());
        }}
      />

      {confirmingStop ? (
        <ConfirmStop
          onStop={() => finish(true)}
          onKeepGoing={() => {
            setConfirmingStop(false);
            setPaused(false);
          }}
        />
      ) : paused ? (
        <Paused kind={exercise.kind} onCarryOn={togglePause} />
      ) : (
        <Panel
          exercise={exercise}
          target={target}
          side={side}
          result={current}
          onChange={setCurrent}
          isLast={isLast}
          nextLabel={nextLabel}
          onNext={() => finish(false)}
        />
      )}
    </section>
  );
}

/** Spoken after each counted rep: the number, with a little encouragement at the right moments. */
function repCue(count, total) {
  if (count === total) return `${count}. That’s all ${total}. Well done.`;
  if (count === total - 1) return `${count}. One more.`;
  if (total >= 6 && count === Math.ceil(total / 2)) return `${count}. Halfway there.`;
  return String(count);
}

function RepsPanel({ exercise, target, side, result, onChange, nextLabel, onNext }) {
  const total = target?.reps ?? exercise.defaultTarget?.reps ?? 10;
  const reps = result.reps;
  const done = reps >= total;

  const add = () => {
    if (done) return;
    const count = reps + 1;
    onChange({ reps: count });
    speak(repCue(count, total));
  };
  const takeOff = () => {
    if (reps === 0) return;
    onChange({ reps: reps - 1 });
    speak(`Taken off. ${reps - 1} so far.`);
  };

  // The space bar counts one too, unless a button already has focus (it would press that button).
  const addLatest = useRef(add);
  addLatest.current = add;
  useEffect(() => {
    const onKey = (event) => {
      if (event.code !== "Space" || event.repeat) return;
      if (event.target instanceof HTMLElement && event.target.closest("button, a, input, label")) return;
      event.preventDefault();
      addLatest.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    speak(side ? `${SIDE_NAMES[side]}. ${exercise.instructions}` : exercise.instructions);
  }, [exercise, side]);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-6">
      <div className="grid flex-1 items-center gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <p aria-live="polite" className="flex flex-wrap items-baseline gap-x-5 text-ink">
          {/* Never lead with a big zero: before the first one, show how many to do. */}
          {reps === 0 ? (
            <>
              <span className={BIG_NUMBER}>{total}</span>
              <span className="text-display font-bold">times to do</span>
            </>
          ) : (
            <>
              <span key={reps} className={`${BIG_NUMBER} count-pulse ${done ? "text-mint" : ""}`}>
                {reps}
              </span>
              <span className="text-display font-bold">of {total}</span>
            </>
          )}
        </p>
        <div className="flex flex-col gap-4">
          <p className="text-lead [text-wrap:pretty]">{exercise.instructions}</p>
          <p className="text-body text-ink-soft [text-wrap:pretty]">
            {done
              ? "You did them all. Take a short rest."
              : "Tap the big button each time you finish one, or press the space bar."}
          </p>
        </div>
      </div>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {done ? (
          <Button size="hero" onClick={onNext} className="justify-between! sm:min-w-[24rem]">
            <span>{nextLabel}</span>
            <ArrowIcon className="size-10 shrink-0" />
          </Button>
        ) : (
          <Button size="hero" onClick={add} className="justify-start! sm:min-w-[24rem]">
            <PlusIcon className="size-10 shrink-0" />
            <span>I did one</span>
          </Button>
        )}
        <div className="flex flex-wrap gap-3">
          <SoundToggle />
          {reps > 0 && (
            <Button variant="secondary" onClick={takeOff}>
              <MinusIcon className="size-7" />
              Take one off
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

function HoldPanel({ exercise, target, side, result, onChange, isLast, nextLabel, onNext }) {
  const total = target?.seconds ?? exercise.defaultTarget?.seconds ?? 10;
  // ready → countIn (3, 2, 1) → holding → done
  const [phase, setPhase] = useState("ready");
  const [countIn, setCountIn] = useState(COUNT_IN_FROM);
  const [remaining, setRemaining] = useState(total);
  const elapsedMs = useRef(0);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const primaryRef = useRef(null);

  useEffect(() => {
    speak(side ? `${SIDE_NAMES[side]}. ${exercise.instructions}` : exercise.instructions);
  }, [exercise, side]);

  useEffect(() => {
    if (phase === "done") primaryRef.current?.focus();
  }, [phase]);

  useEffect(() => {
    if (phase === "countIn") {
      let n = COUNT_IN_FROM;
      setCountIn(n);
      speak(String(n));
      const timer = setInterval(() => {
        n -= 1;
        if (n > 0) {
          setCountIn(n);
          speak(String(n));
        } else {
          clearInterval(timer);
          speak("Hold.");
          setPhase("holding");
        }
      }, 1000);
      return () => clearInterval(timer);
    }
    if (phase === "holding") {
      let last = performance.now();
      let lastWhole = Math.ceil(total - elapsedMs.current / 1000);
      const timer = setInterval(() => {
        const now = performance.now();
        elapsedMs.current += now - last;
        last = now;
        const left = Math.max(0, total - elapsedMs.current / 1000);
        setRemaining(left);
        const whole = Math.ceil(left);
        if (whole !== lastWhole) {
          lastWhole = whole;
          if (whole > 0 && whole <= 3) speak(String(whole));
        }
        if (left <= 0) {
          clearInterval(timer);
          onChangeRef.current({ seconds: total });
          speak(isLast ? "Done. Well done." : "Done. Rest for a moment.");
          setPhase("done");
        }
      }, TICK_MS);
      return () => clearInterval(timer);
    }
    return undefined;
  }, [phase, total, isLast]);

  const footDown = () => {
    const held = Math.floor(elapsedMs.current / 1000);
    onChange({ seconds: held });
    speak("That’s fine. Well done for trying.");
    setPhase("done");
  };

  const held = result.seconds;
  let number;
  let words;
  if (phase === "ready") [number, words] = [total, "seconds"];
  else if (phase === "countIn") [number, words] = [countIn, "Get ready"];
  else if (phase === "holding") [number, words] = [Math.ceil(remaining), "seconds to go"];
  else [number, words] = held > 0 ? [held, held === total ? "seconds. Well done!" : "seconds held"] : [null, null];

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-6">
      <div className="grid flex-1 items-center gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <p aria-live="polite" className="flex flex-wrap items-baseline gap-x-5 text-ink">
          {number !== null ? (
            <>
              <span key={phase === "countIn" ? countIn : phase} className={`${BIG_NUMBER} ${phase === "done" ? "text-mint" : ""}`}>
                {number}
              </span>
              <span className="text-display font-bold">{words}</span>
            </>
          ) : (
            <span className="text-display font-bold">Not held this time. That’s OK.</span>
          )}
        </p>
        <div className="flex flex-col gap-4">
          <p className="text-lead [text-wrap:pretty]">{exercise.instructions}</p>
          <p className="text-body text-ink-soft [text-wrap:pretty]">
            {phase === "ready" && "Hold the chair. Press Start, and we count you in."}
            {phase === "countIn" && "Get into position."}
            {phase === "holding" && "Keep holding the chair. If you need to, put your foot down."}
            {phase === "done" && (isLast ? "That’s the last one." : `Rest for a moment, then press “${nextLabel}”.`)}
          </p>
        </div>
      </div>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {phase === "ready" && (
          <Button size="hero" onClick={() => setPhase("countIn")} className="justify-start! sm:min-w-[24rem]">
            <PlayIcon className="size-9 shrink-0" />
            <span>Start</span>
          </Button>
        )}
        {(phase === "countIn" || phase === "holding") && (
          <Button variant="secondary" size="hero" onClick={footDown} className="sm:min-w-[24rem]">
            I put my foot down
          </Button>
        )}
        {phase === "done" && (
          <Button ref={primaryRef} size="hero" onClick={onNext} className="justify-between! sm:min-w-[24rem]">
            <span>{nextLabel}</span>
            <ArrowIcon className="size-10 shrink-0" />
          </Button>
        )}
        <SoundToggle />
      </div>
    </div>
  );
}

export function Paused({ kind, onCarryOn }) {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div className="flex flex-1 flex-col justify-center gap-6">
      <p aria-live="polite" className="text-display font-bold tracking-[-0.02em]">
        Paused
      </p>
      <p className="max-w-2xl text-lead text-ink-soft [text-wrap:pretty]">
        Take your time. Sit down if you need to.{" "}
        {kind === "hold" ? "When you carry on, this side starts again." : "Your count is kept."}
      </p>
      <Button ref={ref} size="hero" onClick={onCarryOn} className="justify-start! self-start sm:min-w-[24rem]">
        <PlayIcon className="size-9 shrink-0" />
        <span>Carry on</span>
      </Button>
    </div>
  );
}

export function ConfirmStop({ onStop, onKeepGoing }) {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div role="alertdialog" aria-labelledby="stop-title" aria-describedby="stop-text" className="flex flex-1 flex-col justify-center gap-6">
      <p id="stop-title" className="text-display font-bold tracking-[-0.02em]">
        Stop this exercise?
      </p>
      <p id="stop-text" className="max-w-2xl text-lead text-ink-soft [text-wrap:pretty]">
        What you have done so far is saved.
      </p>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
        <Button ref={ref} variant="secondary" size="hero" onClick={onKeepGoing} className="sm:min-w-[20rem]">
          Keep going
        </Button>
        <Button variant="danger" size="hero" onClick={onStop} className="sm:min-w-[20rem]">
          <StopIcon className="size-8" />
          Yes, stop
        </Button>
      </div>
    </div>
  );
}
