// Tap-to-count for an exercise held for a time: a count-in, then the seconds held.
import { useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import SoundToggle from "@/components/session/SoundToggle.jsx";
import { ArrowIcon, PlayIcon } from "@/components/ui/Icons.jsx";
import { speak } from "@/lib/speech/speech.js";
import { FOOT_DOWN, HOLD, HOLD_DONE, HOLD_DONE_LAST, instructionsLine } from "@/lib/speech/spokenLines.js";
import BigNumber from "@/components/ui/BigNumber.jsx";

const COUNT_IN_FROM = 3;

const TICK_MS = 100;

export function HoldPanel({ exercise, target, side, result, onChange, isLast, nextLabel, onNext }) {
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
              <BigNumber
                key={phase === "countIn" ? countIn : phase}
                className={`${phase === "done" ? "text-mint" : ""}`}
              >
                {number}
              </BigNumber>
              <span className="text-display font-bold">{words}</span>
            </>
          ) : (
            <span className="text-display font-bold">Not held this time. That’s OK.</span>
          )}
        </p>
        <div className="flex flex-col gap-4">
          <p className="text-lead [text-wrap:pretty]">{exercise.instructions}</p>
          <p className="text-body text-ink-soft [text-wrap:pretty]">
            {phase === "ready" && "Hold your support. Press Start, and we count you in."}
            {phase === "countIn" && "Get into position."}
            {phase === "holding" && "Keep holding your support. If you need to, put your foot down."}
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
