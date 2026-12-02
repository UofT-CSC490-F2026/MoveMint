import Pictogram from "@/components/ui/Pictogram.jsx";
import Button from "@/components/ui/Button.jsx";
import { ArrowIcon, CheckIcon, LockIcon } from "@/components/ui/Icons.jsx";
import { getExercise } from "@/data/exercises.js";
import { describeAmount } from "@/lib/prescription.js";

const STATUS_TEXT = { done: "Done", next: "Next", later: "Later", locked: "In clinic first" };

const STOP_STYLES = {
  done: "bg-mint text-ground border-mint",
  next: "bg-mint-pale text-mint border-mint outline-4 outline-offset-4 outline-mint",
  later: "bg-ground text-ink-soft border-ink-soft",
  locked: "bg-ground text-ink-soft border-ink-soft border-dashed",
};

/** The most stops the route shows at once: the one before, the current one and the one after. */
const WINDOW = 3;

/**
 * Today's plan drawn as a transit route: each exercise is a stop with its pictogram.
 * Done stops are solid, the next stop is ringed, later stops are open, and stops waiting for the care
 * team (locked) are dashed with a lock. Status is always also written in words, so nothing depends on colour.
 *
 * It shows at most three stops: the one just done, the current one and the one after it. When the plan has
 * more, "…" and "2 more" at that end of the line say so. The header count ("2 of 5 done") and "exercise 3
 * of 5" on Today still give the whole plan.
 *
 * Phones: the stops go down the page, each a row. Wider screens: side by side along a line.
 */
export default function RouteLine({ plan, justCompleted = null }) {
  const total = plan.length;
  // Centre the three on the current exercise (or, when none is next, the last one done).
  const anchor = Math.max(
    plan.findIndex((item) => item.status === "next"),
    plan.findLastIndex((item) => item.status === "done"),
    0,
  );
  const start = Math.min(Math.max(anchor - 1, 0), Math.max(total - WINDOW, 0));
  const shown = plan.slice(start, start + WINDOW);
  const before = start;
  const after = total - start - shown.length;

  const count = shown.length;
  const reached = Math.max(
    shown.findIndex((item) => item.status === "next"),
    shown.findLastIndex((item) => item.status === "done"),
  );
  const center = (index) => ((index + 0.5) / count) * 100;
  // With more stops off the ends, the line runs on to the edge, where "…" sits.
  // (It stops just under the "…", so no end of line pokes out past it.)
  const trackStart = before ? 3 : center(0);
  const trackEnd = after ? 97 : center(count - 1);
  const allDone = total > 0 && plan.every((item) => item.status === "done");
  // When every stop is done, the line runs on past the last stop to an end bar (the terminus).
  const terminus = Math.min(100, center(count - 1) + (100 / count) * 0.36);
  const doneEnd = allDone ? terminus : reached >= 0 ? center(reached) : trackStart;
  // The stop finished in the session just ended: track up to it is drawn already, the rest draws in.
  const justShown = Number.isInteger(justCompleted) ? justCompleted - start : null;
  const earnedFrom = justShown !== null && shown[justShown]?.status === "done" ? center(justShown) : null;
  const staticEnd = earnedFrom !== null && earnedFrom < doneEnd ? earnedFrom : doneEnd;

  return (
    <div className="relative">
      {count > 1 && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-14 hidden h-4 -translate-y-1/2 sm:block"
        >
          {/* track still to travel: dashed */}
          <div
            className="absolute top-1/2 h-1.5 -translate-y-1/2"
            style={{
              left: `${trackStart}%`,
              right: `${100 - trackEnd}%`,
              backgroundImage: "repeating-linear-gradient(90deg, var(--color-ink-soft) 0 14px, transparent 14px 26px)",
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

      {before > 0 && <More count={before} side="before" travelled={reached >= 0} />}

      <ol
        aria-label="Today's exercises"
        className="relative flex flex-col sm:grid sm:gap-x-3"
        style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` }}
      >
        {shown.map((item, index) => {
          const exercise = getExercise(item.exerciseId);
          if (!exercise) return null;
          const last = index === count - 1 && !after;
          // Phones: the stretch of line down to the next stop, solid once travelled.
          const travelled = allDone || index + 1 <= reached;
          return (
            <li
              key={`${item.exerciseId}-${start + index}`}
              className={`relative flex items-start gap-5 text-left sm:flex-col sm:items-center sm:gap-0 sm:pb-0 sm:text-center ${last ? "" : "pb-7"}`}
            >
              {!last && (
                <span
                  aria-hidden="true"
                  className={`absolute left-10 top-20 bottom-0 -translate-x-1/2 sm:hidden ${travelled ? "w-3 rounded-full bg-mint" : "w-1.5"}`}
                  style={
                    travelled
                      ? undefined
                      : {
                          backgroundImage:
                            "repeating-linear-gradient(180deg, var(--color-ink-soft) 0 12px, transparent 12px 22px)",
                        }
                  }
                />
              )}
              <span
                className={`relative grid size-20 shrink-0 place-items-center rounded-full border-[5px] sm:size-28 ${STOP_STYLES[item.status]}`}
              >
                <Pictogram name={exercise.pictogram} className="size-12 sm:size-16" />
                {item.status === "done" && (
                  <span className="absolute -right-1 -top-1 grid size-9 place-items-center rounded-full border-[3px] border-mint bg-ground text-mint sm:size-10">
                    <CheckIcon className="size-6" />
                  </span>
                )}
              </span>

              <span className="flex min-w-0 flex-col items-start pt-1 sm:items-center sm:pt-0">
                <span className="text-lead font-bold leading-tight text-ink [text-wrap:balance] sm:mt-5">
                  {exercise.name}
                </span>
                <span className="mt-1 text-body text-ink-soft">{describeAmount(exercise, item)}</span>
                {/* Status, with "Do again" beside it on phones and under it on wider screens. */}
                <span className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-2 sm:flex-col sm:gap-3">
                  <StatusLabel status={item.status} />
                  {item.status === "done" && (
                    <Button
                      to={`/session/${exercise.id}`}
                      variant="secondary"
                      className="whitespace-nowrap"
                      aria-label={`Do again: ${exercise.name}`}
                    >
                      Do again
                    </Button>
                  )}
                </span>
              </span>
            </li>
          );
        })}
      </ol>

      {after > 0 && <More count={after} side="after" />}
    </div>
  );
}

/**
 * "…" and "2 more" where the plan runs on past the three stops shown: at the left or right end of the
 * line on wider screens, above or below the list on phones. Screen readers hear it in words.
 */
function More({ count, side, travelled = false }) {
  return (
    <p
      className={`flex items-center gap-5 sm:absolute sm:top-14 sm:z-10 sm:-translate-y-1/2 sm:flex-col sm:gap-1 ${
        side === "before" ? "pb-3 sm:left-0 sm:pb-0" : "pt-3 sm:right-0 sm:pt-0"
      }`}
    >
      <span
        aria-hidden="true"
        className={`flex h-10 w-20 shrink-0 items-center justify-center gap-1.5 rounded-full bg-ground sm:w-16 ${
          travelled ? "text-mint" : "text-ink-soft"
        }`}
      >
        {/* "…" drawn as three dots, larger than the text character would be */}
        <span className="size-2.5 rounded-full bg-current" />
        <span className="size-2.5 rounded-full bg-current" />
        <span className="size-2.5 rounded-full bg-current" />
      </span>
      <span
        aria-hidden="true"
        className="text-body font-bold text-ink-soft sm:absolute sm:top-full sm:mt-1 sm:whitespace-nowrap"
      >
        {count} more
      </span>
      <span className="sr-only">
        {count === 1 ? "1 more exercise" : `${count} more exercises`} {side === "before" ? "before" : "after"} these
      </span>
    </p>
  );
}

/** The end of the line: a solid vertical bar where the finished route stops. */
function Terminus() {
  return <span className="absolute -right-1 top-1/2 h-16 w-4 -translate-y-1/2 rounded-full bg-mint sm:h-20" />;
}

function StatusLabel({ status }) {
  if (status === "done") {
    return (
      <span className="inline-flex items-center gap-1.5 text-body font-bold text-mint">
        <CheckIcon className="size-6" />
        Done
      </span>
    );
  }
  if (status === "next") {
    return (
      // Plain text, like Done and Later: a filled pill here looked like a second Start button.
      <span className="inline-flex items-center gap-1.5 text-body font-bold text-mint">
        <ArrowIcon className="size-6" />
        Up next
      </span>
    );
  }
  if (status === "locked") {
    return (
      <span className="inline-flex items-center gap-1.5 text-body font-bold text-ink-soft">
        <LockIcon className="size-5" />
        {STATUS_TEXT.locked}
      </span>
    );
  }
  return <span className="text-body font-bold text-ink-soft">{STATUS_TEXT[status]}</span>;
}
