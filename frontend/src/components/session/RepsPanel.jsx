// Tap-to-count for an exercise counted in repetitions: a big count and one big button per rep.
import { useEffect, useRef } from "react";
import Button from "@/components/ui/Button.jsx";
import SoundToggle from "@/components/session/SoundToggle.jsx";
import { ArrowIcon, MinusIcon, PlusIcon } from "@/components/ui/Icons.jsx";
import { speak } from "@/lib/speech/speech.js";
import { instructionsLine, repCue } from "@/lib/speech/spokenLines.js";
import BigNumber from "@/components/ui/BigNumber.jsx";

export function RepsPanel({ exercise, target, side, result, onChange, nextLabel, onNext }) {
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
              <BigNumber>{total}</BigNumber>
              <span className="text-display font-bold">times to do</span>
            </>
          ) : (
            <>
              <BigNumber key={reps} className={`count-pulse ${done ? "text-mint" : ""}`}>
                {reps}
              </BigNumber>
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
