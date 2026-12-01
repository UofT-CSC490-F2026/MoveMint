// Today's exercises as a route of stops, with how many are done.
import { useState } from "react";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";
import { useLocation } from "react-router-dom";
import { getExercise } from "@/data/exercises.js";
import { describePrescription } from "@/lib/prescription.js";
import Button from "@/components/ui/Button.jsx";
import Pictogram from "@/components/ui/Pictogram.jsx";
import RouteLine from "@/components/ui/RouteLine.jsx";
import { ArrowIcon, LockIcon } from "@/components/ui/Icons.jsx";

/** Index of the exercise finished in the session the patient just came back from, if any. */
function useJustCompleted() {
  const location = useLocation();
  const [index] = useState(() => {
    const fromSession = location.state?.justCompleted;
    if (Number.isInteger(fromSession)) return fromSession;
    const preview = new URLSearchParams(location.search).get("just"); // ?just=<index> previews it
    return preview === null ? null : Number(preview);
  });
  return index;
}

/** "1 of 3 done", or "3 exercises today" before anything is done (a big 0 reads like "none"). */
export function Count({ done, total, size }) {
  const [number, words] = done === 0 ? [total, `exercise${total === 1 ? "" : "s"} today`] : [done, `of ${total} done`];
  if (size === "inline") {
    return (
      <p className="tabular mt-1 text-lead font-bold text-ink">
        {number} {words}
      </p>
    );
  }
  return (
    <p className="tabular flex items-baseline gap-3 text-ink">
      <span className="text-signage font-bold tracking-[-0.03em]">{number}</span>
      <span className="text-lead font-bold">{words}</span>
    </p>
  );
}

export function Plan({ plan, done, open, name }) {
  const justCompleted = useJustCompleted();
  const hasCareTeam = useHasCareTeam();
  if (plan.length === 0) {
    return (
      <section aria-labelledby="rest-heading" className="max-w-2xl">
        <h2 id="rest-heading" className="text-title font-bold">
          No exercises today
        </h2>
        <p className="mt-3 text-lead text-ink-soft">Rest is part of your plan. Your next exercises will show here.</p>
        <Button to="/progress" variant="secondary" className="mt-8">
          See my progress
        </Button>
      </section>
    );
  }

  const next = plan.find((item) => item.status === "next");
  const nextExercise = next ? getExercise(next.exerciseId) : null;
  const locked = plan.filter((item) => item.status === "locked");
  const allDone = open > 0 && done === open;

  // "Exercise 2 of 3": where the next one sits among the ones that can be done today.
  const position = next ? plan.slice(0, plan.indexOf(next)).filter((item) => item.status !== "locked").length + 1 : 0;

  return (
    <div className="flex flex-col gap-10">
      <section aria-labelledby="plan-heading" className="flex flex-col gap-6 sm:gap-8">
        <h2 id="plan-heading" className="text-lead font-bold sm:text-title">
          Today’s exercises
        </h2>
        {/* Which ones wait for the care team: said up front, under the heading, before the list. */}
        {open > 0 && locked.length > 0 && <LockedNote items={locked} />}
        <RouteLine plan={plan} justCompleted={justCompleted} />
      </section>

      <div>
        {open === 0 ? (
          <WaitingForCareTeam count={locked.length} />
        ) : allDone ? (
          <div>
            <p className="max-w-4xl text-title font-bold text-mint [text-wrap:balance] sm:text-display sm:tracking-[-0.02em]">
              Well done{name ? `, ${name}` : ""}. You finished{" "}
              {locked.length ? "everything you can do today" : "every exercise today"}.
            </p>
            <p className="mt-3 text-lead text-ink-soft">
              {hasCareTeam ? "Your clinician will see today’s session." : "It’s saved in your progress."}
            </p>
            <Button to="/progress" variant="secondary" className="mt-6">
              See my progress
            </Button>
          </div>
        ) : (
          nextExercise && (
            <section
              aria-labelledby="next-heading"
              className="flex flex-col gap-4 rounded-control bg-ground-deep p-5 sm:p-8"
            >
              <h2 id="next-heading" className="text-lead font-bold text-mint">
                Up next · exercise {position} of {open}
              </h2>
              {/* Say what to do before the button, so it reads as the thing to press. */}
              <p className="max-w-3xl text-lead text-ink [text-wrap:pretty]">
                When you are ready, press <strong>Start</strong>.
              </p>
              <Button
                to={`/session/${nextExercise.id}`}
                size="hero"
                className="mt-1 w-full justify-between! px-6! py-4 text-left shadow-[0_6px_0_var(--color-mint-deep)] active:translate-y-1 active:shadow-[0_2px_0_var(--color-mint-deep)] sm:px-8!"
              >
                <span className="flex items-center gap-5">
                  <Pictogram name={nextExercise.pictogram} className="hidden size-14 shrink-0 sm:block" />
                  <span>Start: {nextExercise.name}</span>
                </span>
                <ArrowIcon className="size-8 shrink-0 sm:size-10" />
              </Button>
              <p className="max-w-3xl text-body text-ink-soft">
                {describePrescription(nextExercise, next).join(" · ")}. We begin with a short safety check.
              </p>
            </section>
          )
        )}
      </div>
    </div>
  );
}

/** Nothing can be done at home yet: every exercise today is waiting to be introduced in clinic. */
function WaitingForCareTeam({ count }) {
  return (
    <div className="flex max-w-3xl flex-col gap-3">
      <p className="flex items-start gap-4 text-title font-bold [text-wrap:balance]">
        <LockIcon className="mt-1 size-10 shrink-0 text-ink-soft" />
        Your care team will show you {count === 1 ? "this exercise" : "these exercises"} first
      </p>
      <p className="text-lead [text-wrap:pretty]">
        At your next visit, your clinician will do {count === 1 ? "it" : "each one"} with you. After that,{" "}
        {count === 1 ? "it will be" : "they will be"} ready to start here.
      </p>
      <p className="text-body text-ink-soft">There is nothing you need to do at home until then.</p>
    </div>
  );
}

/** Some exercises are ready, some wait for the care team: say which, and why, in words. */
function LockedNote({ items }) {
  const names = items.map((item) => getExercise(item.exerciseId)?.name ?? item.exerciseId);
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  return (
    <p className="-mt-2 flex max-w-3xl items-start gap-3 text-body text-ink-soft [text-wrap:pretty] sm:-mt-4">
      <LockIcon className="mt-0.5 size-6 shrink-0" />
      <span>
        {list} {names.length === 1 ? "is" : "are"} not ready yet. Your care team will show{" "}
        {names.length === 1 ? "it" : "them"} to you first, at your next visit.
      </span>
    </p>
  );
}
