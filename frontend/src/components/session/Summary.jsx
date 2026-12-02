import { useEffect, useRef, useState } from "react";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import Pictogram from "@/components/ui/Pictogram.jsx";
import {
  ArrowIcon,
  CheckIcon,
  FeelEasyIcon,
  FeelHardIcon,
  FeelRightIcon,
  MinusIcon,
  PlusIcon,
} from "@/components/ui/Icons.jsx";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import { BACK_TO_TODAY } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

const FEELINGS = [
  { id: "easy", label: "Easy", Icon: FeelEasyIcon },
  { id: "just_right", label: "Just right", Icon: FeelRightIcon },
  { id: "hard", label: "Hard", Icon: FeelHardIcon },
];

const SIDE_NAMES = { left: "Left side", right: "Right side" };

/** True when the patient did any of the exercise; an empty result is not saved. */
export function didAny(result) {
  return result.sides.some((side) => side.reps > 0 || side.seconds > 0);
}

function minutesBetween(start, end) {
  const minutes = Math.round((new Date(end) - new Date(start)) / 60000);
  return minutes < 1 ? "under a minute" : `${minutes} minute${minutes === 1 ? "" : "s"}`;
}

/**
 * One more or one less on a side, for when the count was wrong. The change goes on the last set that has
 * that side (one less: the last one with any), and the side's total follows. A camera session's own count
 * stays in its live summary, so the clinician can still see what the camera counted.
 */
export function adjustCount(result, side, delta) {
  const sets = result.sets?.map((entry) => ({ ...entry, sides: entry.sides.map((part) => ({ ...part })) }));
  for (let i = (sets?.length ?? 0) - 1; i >= 0; i -= 1) {
    const part = sets[i].sides.find((p) => p.side === side);
    if (!part || (delta < 0 && part.reps === 0)) continue;
    part.reps = Math.max(0, part.reps + delta);
    break;
  }
  const sides = result.sides.map((total) =>
    total.side === side ? { ...total, reps: Math.max(0, total.reps + delta) } : total,
  );
  return { ...result, sets, sides };
}

/** What they did, as one big line per side: "10 times", "6 of 10", "10 seconds". onAdjust: − and + (reps only). */
function Achievement({ result, onAdjust }) {
  const hold = result.kind === "hold";
  const perSet = hold ? result.target?.seconds : result.target?.reps;
  const goal = perSet ? perSet * (result.setsPlanned ?? 1) : perSet; // over every set
  return (
    <ul className="flex flex-col gap-2">
      {result.sides.map(({ side, reps, seconds }) => {
        const value = hold ? seconds : reps;
        const unit = hold ? "seconds" : "times";
        const words = value >= goal || !goal ? unit : `of ${goal} ${unit}`;
        return (
          <li key={side ?? "both"} className="flex flex-wrap items-baseline gap-x-4">
            {side && <span className="w-full text-lead font-bold text-ink-soft">{SIDE_NAMES[side]}</span>}
            {value > 0 ? (
              <>
                <span className="tabular text-signage font-bold tracking-[-0.03em] text-mint">{value}</span>
                <span className="text-title font-bold">{words}</span>
              </>
            ) : (
              <span className="text-title font-bold">Not done this time</span>
            )}
            {onAdjust && (
              <span className="flex gap-2 self-center">
                <button
                  type="button"
                  onClick={() => onAdjust(side, -1)}
                  disabled={reps === 0}
                  aria-label={`One less${side ? `, ${SIDE_NAMES[side].toLowerCase()}` : ""}`}
                  className="flex size-14 items-center justify-center rounded-control border-4 border-ink bg-ground hover:bg-ground-deep disabled:opacity-60"
                >
                  <MinusIcon className="size-7" />
                </button>
                <button
                  type="button"
                  onClick={() => onAdjust(side, 1)}
                  aria-label={`One more${side ? `, ${SIDE_NAMES[side].toLowerCase()}` : ""}`}
                  className="flex size-14 items-center justify-center rounded-control border-4 border-ink bg-ground hover:bg-ground-deep"
                >
                  <PlusIcon className="size-7" />
                </button>
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * Stopped before anything was counted. Nothing is saved. A calm, full screen: the exercise's picture,
 * plain reassurance, and the three things they might want next — go back to Today (the one primary
 * action), try again now, or say they feel unwell.
 */
function NothingDone({ exercise, message, headingRef, details, onLeave, onTryAgain, onUnwell }) {
  return (
    <section aria-labelledby="summary-heading" className="flex max-w-4xl flex-col gap-8">
      <p className="text-body text-ink-soft">{[exercise.name, details].filter(Boolean).join(" · ")}</p>

      <div className="flex flex-col items-start gap-6 rounded-control border-4 border-mint bg-mint-pale p-6 sm:flex-row sm:items-center sm:gap-8 md:p-8">
        <span className="flex size-32 shrink-0 items-center justify-center rounded-full bg-ground md:size-40">
          <Pictogram name={exercise.pictogram} className="size-20 text-mint md:size-28" />
        </span>
        <header>
          <PageTitle id="summary-heading" ref={headingRef} tabIndex={-1} className="text-mint">
            That’s OK
          </PageTitle>
          <p className="mt-2 text-lead [text-wrap:pretty]">{message}</p>
        </header>
      </div>

      <ul className="flex flex-col gap-4">
        {[
          "Stopping when you need to is the right thing to do.",
          "Nothing was counted, so nothing is saved.",
          `${exercise.name} is still on your plan for today.`,
        ].map((line) => (
          <li key={line} className="flex items-start gap-4 text-lead [text-wrap:pretty]">
            <CheckIcon className="mt-0.5 size-8 shrink-0 text-mint" />
            <span>{line}</span>
          </li>
        ))}
      </ul>

      <div className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-center">
        <Button size="hero" onClick={onLeave} className="justify-between! self-stretch sm:min-w-[24rem]">
          <span>{BACK_TO_TODAY}</span>
          <ArrowIcon className="size-10 shrink-0" />
        </Button>
        {onTryAgain && (
          <Button variant="secondary" onClick={onTryAgain} className="self-stretch sm:self-auto">
            Try again now
          </Button>
        )}
      </div>

      {onUnwell && (
        <div className="flex flex-col gap-3 border-t-4 border-ground-deep pt-6 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-lead font-bold">Did you stop because you feel unwell?</p>
          <Button variant="secondary" onClick={onUnwell} className="self-stretch sm:self-auto">
            I feel unwell
          </Button>
        </div>
      )}
    </section>
  );
}

/**
 * The end of a session: what they did, in big plain numbers, and "How did that feel?" for the
 * clinician. Saving marks today's stop done and returns to Today, where the new segment draws in.
 */
export default function Summary({ exercise, result: counted, stepLabel, onSave, onLeave, onTryAgain, onUnwell }) {
  // What they did, with any correction they make here (− and +). Saved as corrected.
  const [result, setResult] = useState(counted);
  const hasCareTeam = useHasCareTeam();
  const [fixed, setFixed] = useState(false);
  const did = didAny(counted);
  const complete = did && !result.stoppedEarly;
  const [feeling, setFeeling] = useState(null);
  const [saving, setSaving] = useState("idle"); // idle | saving | error
  const headingRef = useRef(null);

  const headline = complete ? "Well done" : did ? "Good effort" : "That’s OK";
  const message = complete
    ? `You finished ${exercise.name.toLowerCase()}.`
    : did
      ? "Every bit counts. Stopping when you need to is the right thing to do."
      : "You can try again later, or another day.";

  useEffect(() => {
    headingRef.current?.focus();
    speak(did ? `${headline}. How did that feel?` : `${headline}. ${message}`);
    return stopSpeaking;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, when the summary appears

  if (!did) {
    return (
      <NothingDone
        exercise={exercise}
        message={message}
        headingRef={headingRef}
        details={stepLabel}
        onLeave={onLeave}
        onTryAgain={onTryAgain}
        onUnwell={onUnwell}
      />
    );
  }

  const save = async () => {
    setSaving("saving");
    try {
      await onSave(feeling, result);
    } catch {
      setSaving("error");
    }
  };

  return (
    <section aria-labelledby="summary-heading" className="flex flex-col gap-6 md:gap-8">
      <div className="flex flex-wrap items-center justify-between gap-x-10 gap-y-6">
        <header>
          <PageTitle id="summary-heading" ref={headingRef} tabIndex={-1} className="text-mint">
            {headline}
          </PageTitle>
          <p className="mt-2 max-w-2xl text-lead [text-wrap:pretty]">{message}</p>
          <p className="mt-1 text-body text-ink-soft">
            {[
              exercise.name,
              result.setsPlanned > 1 && `${result.sets?.length ?? 0} of ${result.setsPlanned} sets`,
              stepLabel,
              minutesBetween(result.startedAt, result.endedAt),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </header>
        <div className="flex flex-col gap-2">
          <Achievement
            result={result}
            onAdjust={
              result.kind === "reps"
                ? (side, delta) => {
                    setResult((current) => adjustCount(current, side, delta));
                    setFixed(true);
                  }
                : null
            }
          />
          {result.kind === "reps" && (
            <p aria-live="polite" className="text-body text-ink-soft">
              {fixed ? "Count corrected. It is saved when you press Save." : "Wrong count? Use − and + to fix it."}
            </p>
          )}
        </div>
      </div>

      <fieldset>
        <legend className="text-title font-bold">How did that feel?</legend>
        <p className="mt-1 text-body text-ink-soft">
          {hasCareTeam ? "Your clinician uses this to adjust your plan." : "Your answer is saved with this exercise."}
        </p>
        <div className="mt-4 grid gap-4 sm:grid-cols-3">
          {FEELINGS.map(({ id, label, Icon }) => {
            const chosen = feeling === id;
            return (
              <label
                key={id}
                className={[
                  "relative flex min-h-24 cursor-pointer items-center gap-4 rounded-control border-4 px-5 py-3",
                  "transition-[background-color] duration-150",
                  "has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink",
                  chosen ? "border-mint bg-mint text-ground" : "border-ink bg-ground text-ink hover:bg-ground-deep",
                ].join(" ")}
              >
                <input
                  type="radio"
                  name="feeling"
                  value={id}
                  checked={chosen}
                  onChange={() => setFeeling(id)}
                  className="sr-only"
                />
                <Icon className="size-14 shrink-0" />
                <span className="flex-1 text-title font-bold">{label}</span>
                {chosen && <CheckIcon className="size-9 shrink-0" />}
              </label>
            );
          })}
        </div>
      </fieldset>

      <div className="flex flex-col gap-3">
        {saving === "error" && (
          <p role="alert" className="text-lead font-bold">
            We could not save this. Check that your internet is on, then try again.
          </p>
        )}
        <Button
          size="hero"
          onClick={save}
          disabled={saving === "saving"}
          className="justify-between! self-stretch sm:self-start sm:min-w-[26rem]"
        >
          <span aria-live="polite">
            {saving === "saving" ? "Saving…" : saving === "error" ? "Try again" : "Save and go to Today"}
          </span>
          <ArrowIcon className="size-10 shrink-0" />
        </Button>
      </div>
    </section>
  );
}
