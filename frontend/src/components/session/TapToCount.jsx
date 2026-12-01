import { useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import SessionBar from "@/components/session/SessionBar.jsx";
import SoundToggle from "@/components/session/SoundToggle.jsx";
import { useFullScreenLayout } from "@/components/layout/AppShell.jsx";
import { AlertIcon, ArrowIcon, ChairIcon, CheckIcon, MinusIcon, PauseIcon, PlayIcon, PlusIcon, StopIcon } from "@/components/ui/Icons.jsx";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import { CARRY_ON, FOOT_DOWN, HOLD, HOLD_DONE, HOLD_DONE_LAST, PAUSED, instructionsLine, repCue } from "@/lib/speech/spokenLines.js";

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
 * onBack (optional): back to the step before; offered only until a rep or second has been counted.
 */
export default function TapToCount({ exercise, target, part, partLabel, nextLabel, isLast, stepLabel, onFinish, onUnwell, onBack }) {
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
      speak(CARRY_ON);
    } else {
      setPaused(true);
      speak(PAUSED);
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
        helpStep="manual"
        onHelp={() => setPaused(true)}
        onStop={askStop}
        onUnwell={() => {
          stopSpeaking();
          onUnwell(soFar());
        }}
        onBack={
          onBack && !current.reps && !current.seconds
            ? () => {
                stopSpeaking();
                onBack();
              }
            : undefined
        }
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

function RepsPanel({ exercise, target, side, result, onChange, nextLabel, onNext }) {
  const total = target?.reps ?? exercise.defaultTarget?.reps ?? 10;
  const reps = result.reps;
  const done = reps >= total;

  const add = () => {
    if (done) return;
    const count = reps + 1;
    onChange({ reps: count });
    speak(repCue(count, total), { urgent: true });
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
    speak(instructionsLine(exercise, side));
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
    speak(instructionsLine(exercise, side));
  }, [exercise, side]);

  useEffect(() => {
    if (phase === "done") primaryRef.current?.focus();
  }, [phase]);

  useEffect(() => {
    if (phase === "countIn") {
      let n = COUNT_IN_FROM;
      setCountIn(n);
      speak(String(n), { urgent: true });
      const timer = setInterval(() => {
        n -= 1;
        if (n > 0) {
          setCountIn(n);
          speak(String(n), { urgent: true });
        } else {
          clearInterval(timer);
          speak(HOLD, { urgent: true });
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
          if (whole > 0 && whole <= 3) speak(String(whole), { urgent: true });
        }
        if (left <= 0) {
          clearInterval(timer);
          onChangeRef.current({ seconds: total });
          speak(isLast ? HOLD_DONE_LAST : HOLD_DONE);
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
    speak(FOOT_DOWN);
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
  const tips = [
    { Icon: ChairIcon, title: "Rest", text: "Sit down if you need to. There is no rush." },
    kind === "hold"
      ? { Icon: ArrowIcon, title: "A fresh start", text: "When you carry on, this side starts again." }
      : { Icon: CheckIcon, title: "Your count is kept", text: "Nothing is lost while you rest." },
    { Icon: AlertIcon, title: "Not feeling well?", text: "Press “I feel unwell” at the top of the screen." },
  ];
  return (
    // Fills the space under the session bar: a calm panel with what to do now, and one big way back.
    <div className="flex min-h-0 flex-1 flex-col gap-6 rounded-control bg-ground-deep p-6 sm:p-10">
      <div className="flex flex-1 flex-col justify-center gap-8">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-4">
          <span aria-hidden="true" className="grid size-24 shrink-0 place-items-center rounded-full bg-mint-pale text-mint sm:size-28">
            <PauseIcon className="size-12 sm:size-14" />
          </span>
          <div>
            <p aria-live="polite" className="text-signage font-bold tracking-[-0.03em]">
              Paused
            </p>
            <p className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">Take your time. Carry on when you feel ready.</p>
          </div>
        </header>

        <ul className="grid gap-4 md:grid-cols-3">
          {tips.map(({ Icon, title, text }) => (
            <li key={title} className="flex items-start gap-4 rounded-control border-4 border-ink/15 bg-ground p-5">
              <Icon aria-hidden="true" className="size-10 shrink-0 text-mint" />
              <div>
                <p className="text-lead font-bold">{title}</p>
                <p className="mt-1 text-body text-ink-soft [text-wrap:pretty]">{text}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <Button ref={ref} size="hero" onClick={onCarryOn} className="w-full">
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
    // Same calm panel as Paused: the question, what each answer means, and two equal-sized choices.
    <div
      role="alertdialog"
      aria-labelledby="stop-title"
      aria-describedby="stop-text"
      className="flex min-h-0 flex-1 flex-col gap-6 rounded-control bg-ground-deep p-6 sm:p-10"
    >
      <div className="flex flex-1 flex-col justify-center gap-8">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-4">
          <span aria-hidden="true" className="grid size-24 shrink-0 place-items-center rounded-full bg-ground text-vermilion sm:size-28">
            <StopIcon className="size-12 sm:size-14" />
          </span>
          <div>
            <p id="stop-title" className="text-signage font-bold tracking-[-0.03em]">
              Stop this exercise?
            </p>
            <p id="stop-text" className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">
              What you have done so far is saved.
            </p>
          </div>
        </header>

      </div>

      {/* Each choice once: the button, with one line under it saying what happens. */}
      <div className="grid gap-6 sm:grid-cols-2">
        <div className="flex flex-col gap-3">
          <Button ref={ref} variant="secondary" size="hero" onClick={onKeepGoing} aria-describedby="keep-going-text" className="w-full">
            <PlayIcon className="size-9 shrink-0" />
            Keep going
          </Button>
          <p id="keep-going-text" className="text-body text-ink-soft [text-wrap:pretty]">
            Go back to where you left off.
          </p>
        </div>
        <div className="flex flex-col gap-3">
          <Button variant="danger" size="hero" onClick={onStop} aria-describedby="yes-stop-text" className="w-full">
            <StopIcon className="size-8" />
            Yes, stop
          </Button>
          <p id="yes-stop-text" className="text-body text-ink-soft [text-wrap:pretty]">
            See a summary of what you did.
          </p>
        </div>
      </div>
    </div>
  );
}
