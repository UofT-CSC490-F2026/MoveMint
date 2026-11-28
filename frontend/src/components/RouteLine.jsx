import Pictogram from "./Pictogram.jsx";
import Button from "./Button.jsx";
import { CheckIcon, LockIcon } from "./Icons.jsx";
import { getExercise } from "../data/exercises.js";
import { describeAmount } from "../lib/prescription.js";

const STATUS_TEXT = { done: "Done", next: "Next", later: "Later", locked: "In clinic first" };

const STOP_STYLES = {
  done: "bg-mint text-ground border-mint",
  next: "bg-mint-pale text-mint border-mint outline-4 outline-offset-4 outline-mint",
  later: "bg-ground text-ink-soft border-ink-soft",
  locked: "bg-ground text-ink-soft border-ink-soft border-dashed",
};

/**
 * Today's plan drawn as a transit route: each exercise is a stop with its pictogram.
 * Done stops are solid, the next stop is ringed, later stops are open, and stops waiting for the care
 * team (locked) are dashed with a lock. Status is always also written in words, so nothing depends on colour.
 */
export default function RouteLine({ plan, justCompleted = null }) {
  const count = plan.length;
  const reached = Math.max(
    plan.findIndex((item) => item.status === "next"),
    plan.findLastIndex((item) => item.status === "done"),
  );
  const center = (index) => ((index + 0.5) / count) * 100;
  const trackStart = center(0);
  const trackEnd = center(count - 1);
  const allDone = count > 0 && plan.every((item) => item.status === "done");
  // When every stop is done, the line runs on past the last stop to an end bar (the terminus).
  const terminus = Math.min(100, center(count - 1) + (100 / count) * 0.36);
  const doneEnd = allDone ? terminus : reached >= 0 ? center(reached) : trackStart;
  // The stop finished in the session just ended: track up to it is drawn already, the rest draws in.
  const earnedFrom =
    Number.isInteger(justCompleted) && plan[justCompleted]?.status === "done" ? center(justCompleted) : null;
  const staticEnd = earnedFrom !== null && earnedFrom < doneEnd ? earnedFrom : doneEnd;

  return (
    <div className="relative">
      {count > 1 && (
        <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-10 h-4 -translate-y-1/2 sm:top-14">
          {/* track still to travel: dashed */}
          <div
            className="absolute top-1/2 h-1.5 -translate-y-1/2"
            style={{
              left: `${trackStart}%`,
              right: `${100 - trackEnd}%`,
              backgroundImage:
                "repeating-linear-gradient(90deg, var(--color-ink-soft) 0 14px, transparent 14px 26px)",
            }}
          />
          {/* track already travelled: solid mint, drawn from the first paint */}
          {staticEnd > trackStart && (
            <div
              className="absolute top-1/2 h-4 -translate-y-1/2 rounded-full bg-mint"
              style={{ left: `${trackStart}%`, right: `${100 - staticEnd}%` }}
            >
              {allDone && staticEnd === doneEnd && <Terminus />}
            </div>
          )}
          {/* the segment just earned: the one authored motion */}
          {doneEnd > staticEnd && (
            <div
              className="route-done-track absolute top-1/2 h-4 -translate-y-1/2 rounded-full bg-mint"
              style={{ left: `${staticEnd}%`, right: `${100 - doneEnd}%` }}
            >
              {allDone && <Terminus />}
            </div>
          )}
        </div>
      )}

      <ol aria-label="Today's exercises" className="relative grid gap-x-3" style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` }}>
        {plan.map((item, index) => {
          const exercise = getExercise(item.exerciseId);
          if (!exercise) return null;
          return (
            <li key={`${item.exerciseId}-${index}`} className="flex flex-col items-center text-center">
              <span
                className={`relative grid size-20 place-items-center rounded-full border-[5px] sm:size-28 ${STOP_STYLES[item.status]}`}
              >
                <Pictogram name={exercise.pictogram} className="size-12 sm:size-16" />
                {item.status === "done" && (
                  <span className="absolute -right-1 -top-1 grid size-9 place-items-center rounded-full border-[3px] border-mint bg-ground text-mint sm:size-10">
                    <CheckIcon className="size-6" />
                  </span>
                )}
              </span>

              <span className="mt-5 text-lead font-bold leading-tight text-ink [text-wrap:balance]">
                {exercise.name}
              </span>
              <span className="mt-1 text-body text-ink-soft">{describeAmount(exercise, item)}</span>
              <StatusLabel status={item.status} />
              {item.status === "done" && (
                <Button to={`/session/${exercise.id}`} variant="secondary" className="mt-3"
                  aria-label={`Do again: ${exercise.name}`}>
                  Do again
                </Button>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** The end of the line: a solid vertical bar where the finished route stops. */
function Terminus() {
  return <span className="absolute -right-1 top-1/2 h-16 w-4 -translate-y-1/2 rounded-full bg-mint sm:h-20" />;
}

function StatusLabel({ status }) {
  if (status === "done") {
    return (
      <span className="mt-2 inline-flex items-center gap-1.5 text-body font-bold text-mint">
        <CheckIcon className="size-6" />
        Done
      </span>
    );
  }
  if (status === "next") {
    return (
      <span className="mt-2 rounded-full bg-mint px-4 py-0.5 text-body font-bold text-ground">Next</span>
    );
  }
  if (status === "locked") {
    return (
      <span className="mt-2 inline-flex items-center gap-1.5 text-body font-bold text-ink-soft">
        <LockIcon className="size-5" />
        {STATUS_TEXT.locked}
      </span>
    );
  }
  return <span className="mt-2 text-body font-bold text-ink-soft">{STATUS_TEXT[status]}</span>;
}
