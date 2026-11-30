import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getMyBirthYear, getToday } from "../api/index.js";
import { retryPendingUploads } from "../lib/pendingUploads.js";
import { useAuth } from "../auth/AuthContext.jsx";
import { getExercise } from "../data/exercises.js";
import { describePrescription } from "../lib/prescription.js";
import Button from "../components/Button.jsx";
import Pictogram from "../components/Pictogram.jsx";
import RouteLine from "../components/RouteLine.jsx";
import { ArrowIcon, LockIcon } from "../components/Icons.jsx";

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
  useEffect(() => {
    retryPendingUploads(); // recordings that didn't upload after an earlier session
  }, []);

  // Patients who joined before the year of birth was asked are invited, once it's known, to add it.
  const [missingYear, setMissingYear] = useState(false);
  useEffect(() => {
    let current = true;
    getMyBirthYear()
      .then((data) => current && setMissingYear(!data?.birthYear))
      .catch(() => {}); // only an invitation: never an error on Today
    return () => {
      current = false;
    };
  }, []);

  const { user } = useAuth();
  // The signed-in name wins over the (still mocked) plan's.
  const name = user?.firstName ?? state.data?.patient.firstName;
  const plan = state.data?.plan ?? [];
  const done = plan.filter((item) => item.status === "done").length;
  // Exercises waiting for the care team aren't counted as today's to-do: they can't be done yet.
  const open = plan.filter((item) => item.status !== "locked").length;

  return (
    <div className="flex flex-col gap-6 md:gap-10">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <h1 className="text-[2.25rem] leading-[1.15] font-bold sm:text-display tracking-[-0.02em] [text-wrap:balance]">
            {greeting(now)}
            {name ? `, ${name}` : ""}
          </h1>
          <p className="mt-2 text-lead text-ink-soft">{formatDate(now)}</p>
          {open > 0 && (
            <div className="md:hidden">
              <Count done={done} total={open} size="inline" />
            </div>
          )}
        </header>
        {open > 0 && (
          <div className="hidden md:block">
            <Count done={done} total={open} />
          </div>
        )}
      </div>

      {state.status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting today’s exercises…
        </p>
      )}
      {state.status === "error" && <LoadError onRetry={load} />}
      {state.status === "ready" && state.data.programme && <ProgrammeMessage programme={state.data.programme} />}
      {state.status === "ready" && !state.data.programme && state.data.planChange && (
        <PlanChanged change={state.data.planChange} />
      )}
      {state.status === "ready" && !state.data.programme && <Plan plan={plan} done={done} open={open} name={name} />}
      {state.status === "ready" && missingYear && <AddBirthYear />}
    </div>
  );
}

function Plan({ plan, done, open, name }) {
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
          <p className="mt-3 text-lead text-ink-soft">Your clinician will see today’s session.</p>
          <Button to="/progress" variant="secondary" className="mt-6">
            See my progress
          </Button>
        </div>
      ) : (
        nextExercise && (
          <section aria-labelledby="next-heading"
            className="flex flex-col gap-4 rounded-control bg-ground-deep p-5 sm:p-8">
            <h2 id="next-heading" className="text-lead font-bold text-mint">
              Up next · exercise {position} of {open}
            </h2>
            {/* Say what to do before the button, so it reads as the thing to press. */}
            <p className="max-w-3xl text-lead text-ink [text-wrap:pretty]">
              When you are ready, press <strong>Start</strong>.
            </p>
            <Button to={`/session/${nextExercise.id}`} size="hero"
              className="mt-1 w-full justify-between! px-6! py-4 text-left shadow-[0_6px_0_var(--color-mint-deep)] active:translate-y-1 active:shadow-[0_2px_0_var(--color-mint-deep)] sm:px-8!">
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

/** Paused or discharged by the care team: no exercises, and a calm word about why (from the server). */
function ProgrammeMessage({ programme }) {
  return (
    <section aria-labelledby="programme-heading" className="flex max-w-3xl flex-col gap-4">
      <h2 id="programme-heading" className="text-title font-bold [text-wrap:balance]">
        {programme.status === "paused" ? "Your programme is paused" : "You have finished your programme"}
      </h2>
      <p className="text-lead [text-wrap:pretty]">{programme.message}</p>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        If you have questions, call your care team. Help has the number of your emergency contact.
      </p>
      <Button to="/progress" variant="secondary" className="self-start">
        See my progress
      </Button>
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

/** A calm invitation, below the plan, for patients who joined before the year of birth was asked. */
function AddBirthYear() {
  return (
    <section aria-labelledby="birth-year-invite" className="flex max-w-3xl flex-col items-start gap-3 border-t-2 border-ink/15 pt-6">
      <h2 id="birth-year-invite" className="text-title font-bold">
        Add your year of birth
      </h2>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        Your care team uses your age to choose exercises that suit you. It takes a moment, in Settings.
      </p>
      <Button to="/settings#birth-year" variant="secondary">
        Add my year of birth
      </Button>
    </section>
  );
}

const SEEN_KEY = "movemint.planChangeSeen";

function seenChange() {
  try {
    return localStorage.getItem(SEEN_KEY);
  } catch {
    return null;
  }
}

/** "The new plan started today" / "on Monday, November 24". */
function startedWhen(startDate) {
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  if (startDate === today) return "today";
  const day = new Date(`${startDate}T12:00:00`);
  return `on ${day.toLocaleDateString("en-CA", { weekday: "long", month: "long", day: "numeric" })}`;
}

/**
 * When the care team changed the plan (or set up the first one), Today says so above the plan until the
 * patient presses "Got it". Remembered on this device only; the server shows it for a week after it starts.
 */
function PlanChanged({ change }) {
  const [hidden, setHidden] = useState(() => seenChange() === String(change.id));
  if (hidden) return null;
  const who = change.by?.firstName ? `${change.by.firstName}, your clinician,` : "Your care team";
  const dismiss = () => {
    try {
      localStorage.setItem(SEEN_KEY, String(change.id));
    } catch {
      // not remembered: it shows again next time
    }
    setHidden(true);
  };
  return (
    <section aria-labelledby="plan-changed-heading"
      className="flex max-w-4xl flex-col items-start gap-3 rounded-control border-4 border-mint bg-mint-pale p-5 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h2 id="plan-changed-heading" className="text-title font-bold">
          {change.first ? "Your exercises are ready" : "Your plan has changed"}
        </h2>
        <p className="mt-1 text-lead [text-wrap:pretty]">
          {change.first
            ? `${who} set up your exercises. They started ${startedWhen(change.startDate)}.`
            : `${who} updated your exercises. The new plan started ${startedWhen(change.startDate)}. Some days may have different exercises.`}
        </p>
      </div>
      <Button variant="secondary" onClick={dismiss} className="shrink-0">
        Got it
      </Button>
    </section>
  );
}
