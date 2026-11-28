import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import Pictogram from "../Pictogram.jsx";
import { ArrowIcon, CheckIcon, FeelEasyIcon, FeelHardIcon, FeelRightIcon } from "../Icons.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";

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

/** What they did, as one big line per side: "10 times", "6 of 10", "10 seconds". */
function Achievement({ result }) {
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
          </li>
        );
      })}
    </ul>
  );
}

/**
 * The end of a session: what they did, in big plain numbers, and "How did that feel?" for the
 * clinician. Saving marks today's stop done and returns to Today, where the new segment draws in.
 */
export default function Summary({ exercise, result, stepLabel, onSave, onLeave }) {
  const did = didAny(result);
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

  const save = async () => {
    setSaving("saving");
    try {
      await onSave(feeling);
    } catch {
      setSaving("error");
    }
  };

  return (
    <section aria-labelledby="summary-heading" className="flex flex-col gap-6 md:gap-8">
      <div className="flex flex-wrap items-center justify-between gap-x-10 gap-y-6">
        <header>
          <h1
            id="summary-heading"
            ref={headingRef}
            tabIndex={-1}
            className="text-display font-bold tracking-[-0.02em] text-mint outline-none"
          >
            {headline}
          </h1>
          <p className="mt-2 max-w-2xl text-lead [text-wrap:pretty]">{message}</p>
          <p className="mt-1 text-body text-ink-soft">
            {[exercise.name, result.setsPlanned > 1 && `${result.sets?.length ?? 0} of ${result.setsPlanned} sets`, stepLabel,
              minutesBetween(result.startedAt, result.endedAt)].filter(Boolean).join(" · ")}
          </p>
        </header>
        {did && <Achievement result={result} />}
        {!did && <Pictogram name={exercise.pictogram} className="size-24 text-mint" />}
      </div>

      {did && (
        <fieldset>
          <legend className="text-title font-bold">How did that feel?</legend>
          <p className="mt-1 text-body text-ink-soft">Your clinician uses this to adjust your plan.</p>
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
      )}

      <div className="flex flex-col gap-3">
        {saving === "error" && (
          <p role="alert" className="text-lead font-bold">
            We could not save this. Check that your internet is on, then try again.
          </p>
        )}
        {did ? (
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
        ) : (
          <Button size="hero" onClick={onLeave} className="justify-between! self-stretch sm:self-start sm:min-w-[26rem]">
            <span>Back to Today</span>
            <ArrowIcon className="size-10 shrink-0" />
          </Button>
        )}
      </div>
    </section>
  );
}
