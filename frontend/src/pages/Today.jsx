import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getToday } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import { describeTarget, getExercise } from "../data/exercises.js";
import Button from "../components/Button.jsx";
import Pictogram from "../components/Pictogram.jsx";
import RouteLine from "../components/RouteLine.jsx";
import { ArrowIcon } from "../components/Icons.jsx";

function greeting(date) {
  const hour = date.getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

const formatDate = (date) =>
  date.toLocaleDateString("en-CA", { weekday: "long", month: "long", day: "numeric" });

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
function Count({ done, total, size }) {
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

export default function Today() {
  const [state, setState] = useState({ status: "loading", data: null });
  const now = new Date();

  const load = useCallback(() => {
    setState({ status: "loading", data: null });
    getToday()
      .then((data) => setState({ status: "ready", data }))
      .catch(() => setState({ status: "error", data: null }));
  }, []);

  useEffect(load, [load]);

  const { user } = useAuth();
  // The signed-in name wins over the (still mocked) plan's.
  const name = user?.firstName ?? state.data?.patient.firstName;
  const plan = state.data?.plan ?? [];
  const done = plan.filter((item) => item.status === "done").length;

  return (
    <div className="flex flex-col gap-6 md:gap-10">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <h1 className="text-display font-bold tracking-[-0.02em] [text-wrap:balance]">
            {greeting(now)}
            {name ? `, ${name}` : ""}
          </h1>
          <p className="mt-2 text-lead text-ink-soft">{formatDate(now)}</p>
          {plan.length > 0 && (
            <div className="md:hidden">
              <Count done={done} total={plan.length} size="inline" />
            </div>
          )}
        </header>
        {plan.length > 0 && (
          <div className="hidden md:block">
            <Count done={done} total={plan.length} />
          </div>
        )}
      </div>

      {state.status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting today’s exercises…
        </p>
      )}
      {state.status === "error" && <LoadError onRetry={load} />}
      {state.status === "ready" && <Plan plan={plan} done={done} name={name} />}
    </div>
  );
}

function Plan({ plan, done, name }) {
  const justCompleted = useJustCompleted();
  if (plan.length === 0) {
    return (
      <section aria-labelledby="rest-heading" className="max-w-2xl">
        <h2 id="rest-heading" className="text-title font-bold">No exercises today</h2>
        <p className="mt-3 text-lead text-ink-soft">
          Rest is part of your plan. Your next exercises will show here.
        </p>
        <Button to="/progress" variant="secondary" className="mt-8">
          See my progress
        </Button>
      </section>
    );
  }

  const next = plan.find((item) => item.status === "next");
  const nextExercise = next ? getExercise(next.exerciseId) : null;
  const allDone = done === plan.length;

  return (
    <section aria-labelledby="plan-heading" className="flex flex-col gap-8 md:gap-10">
      <h2 id="plan-heading" className="sr-only">
        Today’s exercises
      </h2>

      <RouteLine plan={plan} justCompleted={justCompleted} />

      {allDone ? (
        <div>
          <p className="max-w-4xl text-display font-bold tracking-[-0.02em] text-mint [text-wrap:balance]">
            Well done{name ? `, ${name}` : ""}. You finished every exercise today.
          </p>
          <p className="mt-3 text-lead text-ink-soft">Your clinician will see today’s session.</p>
          <Button to="/progress" variant="secondary" className="mt-8">
            See my progress
          </Button>
        </div>
      ) : (
        nextExercise && (
          <div className="flex flex-col gap-3">
            <Button to={`/session/${nextExercise.id}`} size="hero" className="w-full justify-between! text-left">
              <span className="flex items-center gap-5">
                <Pictogram name={nextExercise.pictogram} className="size-14 shrink-0" />
                <span>Start: {nextExercise.name}</span>
              </span>
              <ArrowIcon className="size-10 shrink-0" />
            </Button>
            <p className="max-w-3xl text-body text-ink-soft">
              {describeTarget(nextExercise, next.target)} · about {next.minutes} minutes. We start with a short safety
              check.
            </p>
          </div>
        )
      )}
    </section>
  );
}

function LoadError({ onRetry }) {
  return (
    <section role="alert" className="max-w-2xl">
      <h2 className="text-title font-bold">We could not load today’s exercises</h2>
      <p className="mt-3 text-lead text-ink-soft">Check that your internet is on, then try again.</p>
      <Button variant="secondary" className="mt-8" onClick={onRetry}>
        Try again
      </Button>
    </section>
  );
}
