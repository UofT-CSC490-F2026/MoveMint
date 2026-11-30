import { useCallback, useEffect, useState } from "react";
import { getProgress } from "../api/index.js";
import { getExercise } from "../data/exercises.js";
import Button from "../components/Button.jsx";
import Pictogram from "../components/Pictogram.jsx";
import { CalendarIcon, CheckIcon, ProgressIcon, TodayIcon, TrendUpIcon } from "../components/Icons.jsx";

const DAYS = 28;

// Dates arrive as "YYYY-MM-DD" in the patient's own calendar; read them at noon UTC so no time zone
// shifts them to the day before.
const asDate = (iso) => new Date(`${iso}T12:00:00Z`);
const longDay = (iso) => asDate(iso).toLocaleDateString("en-CA", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" });
const shortDay = (iso) => asDate(iso).toLocaleDateString("en-CA", { weekday: "short", timeZone: "UTC" });
const monthDay = (iso) => asDate(iso).toLocaleDateString("en-CA", { month: "long", day: "numeric", timeZone: "UTC" });
const monthDayYear = (iso) => asDate(iso).toLocaleDateString("en-CA", { month: "long", day: "numeric", year: "numeric", timeZone: "UTC" });

/** What a day's stop says, in words (never colour alone). */
function dayStatus(day, isToday) {
  if (day.planned === 0) return { kind: "rest", short: "Rest", long: "rest day" };
  if (day.done >= day.planned) return { kind: "done", short: "Done", long: `all ${day.planned} done` };
  if (day.done > 0) return { kind: "part", short: `${day.done} of ${day.planned}`, long: `${day.done} of ${day.planned} done` };
  if (isToday) return { kind: "today", short: "Today", long: `${day.planned} planned today` };
  return { kind: "none", short: "Not done", long: `none of ${day.planned} done` };
}

/**
 * The days that count: from the first day anything was planned or done. A new account gets 28 days back
 * from the server, but the days before they joined are empty, so showing them as weeks makes no sense.
 */
function sinceStart(days) {
  const first = days.findIndex((day) => day.planned > 0 || day.done > 0 || day.extra > 0);
  return first === -1 ? [] : days.slice(first);
}

/** "The last 4 weeks", "Since November 20" or "You started today", so the page never claims weeks they did not have. */
function periodText(tracked, today) {
  if (tracked.length === 0) return null;
  if (tracked.length >= DAYS) return "The last 4 weeks";
  if (tracked[0].date === today) return "You started today";
  return `Since you started on ${monthDay(tracked[0].date)}`;
}

export default function Progress() {
  const [state, setState] = useState({ status: "loading", data: null });
  const load = useCallback(() => {
    setState({ status: "loading", data: null });
    getProgress(DAYS)
      .then((data) => setState({ status: "ready", data }))
      .catch(() => setState({ status: "error", data: null }));
  }, []);
  useEffect(load, [load]);

  const tracked = state.status === "ready" ? sinceStart(state.data.days) : [];
  const period = state.status === "ready" ? periodText(tracked, state.data.to) : null;

  return (
    <div className="flex flex-col gap-8 md:gap-10">
      <header>
        <h1 className="text-display font-bold tracking-[-0.02em]">My progress</h1>
        {period && <p className="mt-2 text-lead text-ink-soft">{period}</p>}
      </header>
      {state.status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting your progress…
        </p>
      )}
      {state.status === "error" && (
        <section role="alert" className="max-w-2xl">
          <h2 className="text-title font-bold">We could not load your progress</h2>
          <p className="mt-3 text-lead text-ink-soft">Check that your internet is on, then try again.</p>
          <Button variant="secondary" className="mt-8" onClick={load}>
            Try again
          </Button>
        </section>
      )}
      {state.status === "ready" && <ProgressBody data={state.data} tracked={tracked} />}
    </div>
  );
}

function ProgressBody({ data, tracked }) {
  const { totals, byExercise, lastActivityAt } = data;
  const back = (
    <Button to="/" variant="secondary" className="self-start">
      Back to Today
    </Button>
  );

  if (tracked.length === 0) {
    return (
      <>
        <section aria-label="Summary" className="flex max-w-3xl gap-4">
          <ProgressIcon className="mt-1 size-10 shrink-0 text-ink-soft" />
          <div>
            <p className="text-lead font-bold [text-wrap:pretty]">You do not have any exercises yet.</p>
            <p className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">
              Your healthcare professional will add them. Your progress will show here once you start.
            </p>
          </div>
        </section>
        {back}
      </>
    );
  }

  // Weeks end on today, newest first: this week is shown large, earlier weeks are folded away. The oldest
  // week can be short: it starts on the day they started.
  const weeks = [];
  for (let end = tracked.length; end > 0; end -= 7) weeks.push(tracked.slice(Math.max(0, end - 7), end));
  const [thisWeek, ...earlier] = weeks;
  const newToday = tracked.length === 1;

  return (
    <>
      <Summary totals={totals} lastActivityAt={lastActivityAt} newToday={newToday} />
      <section aria-labelledby="days-heading" className="flex flex-col gap-6">
        <h2 id="days-heading" className="flex items-center gap-3 text-title font-bold">
          {newToday ? <TodayIcon className="size-9 shrink-0 text-mint" /> : <CalendarIcon className="size-9 shrink-0 text-mint" />}
          {newToday ? "Today" : "This week"}
        </h2>
        <Week week={thisWeek} today={data.to} label={newToday ? "Today" : "This week"} big />
        {newToday && (
          <p className="max-w-3xl text-lead text-ink-soft [text-wrap:pretty]">
            Each day you exercise will be added here.
          </p>
        )}
        {earlier.length > 0 && (
          <details className="group rounded-control border-4 border-ink/15">
            <summary className="flex min-h-16 cursor-pointer list-none items-center gap-3 px-5 text-lead font-bold [&::-webkit-details-marker]:hidden">
              <span aria-hidden="true" className="inline-block transition-transform motion-reduce:transition-none group-open:rotate-90">▸</span>
              <CalendarIcon className="size-8 shrink-0 text-ink-soft" />
              Earlier weeks
            </summary>
            <div className="flex flex-col gap-6 px-5 pb-5">
              {earlier.map((week) => (
                <Week key={week[0].date} week={week} today={data.to} />
              ))}
            </div>
          </details>
        )}
      </section>
      {byExercise.length > 0 && <ByExercise entries={byExercise} />}
      {back}
    </>
  );
}

/** The headline. Never a big zero: before anything is done, say what is planned. */
function Summary({ totals, lastActivityAt, newToday }) {
  return (
    <section aria-label="Summary" className="flex flex-col gap-3">
      {totals.done > 0 ? (
        <p className="tabular flex flex-wrap items-baseline gap-x-3 text-ink">
          <span className="text-signage font-bold tracking-[-0.03em]">{totals.done}</span>
          <span className="text-lead font-bold">of {totals.planned} planned exercises done</span>
        </p>
      ) : (
        <p className="max-w-3xl text-lead font-bold [text-wrap:pretty]">
          {newToday
            ? `You have ${totals.planned} ${totals.planned === 1 ? "exercise" : "exercises"} planned today. Start when you are ready.`
            : `${totals.planned} exercises were planned. Today is a good day to start.`}
        </p>
      )}
      {totals.activeDays > 0 && (
        <p className="flex max-w-3xl gap-3 text-lead text-ink-soft [text-wrap:pretty]">
          <CheckIcon className="mt-0.5 size-8 shrink-0 text-mint" />
          <span>
            You exercised on {totals.activeDays} {totals.activeDays === 1 ? "day" : "days"}.
            {lastActivityAt && ` Your last exercise was on ${longDay(lastActivityAt.slice(0, 10))}.`}
          </span>
        </p>
      )}
    </section>
  );
}

const STOP = {
  done: "border-mint bg-mint text-ground",
  part: "border-mint bg-mint-pale text-mint",
  today: "border-mint bg-ground text-mint outline outline-4 outline-offset-4 outline-mint",
  none: "border-ink-soft bg-ground text-ink-soft",
};

/**
 * Up to seven days as stops. big: this week, with larger stops, named by the section heading above it.
 * label: replaces "Week of <date>".
 */
function Week({ week, today, label: given, big = false }) {
  const label = given ?? `Week of ${monthDay(week[0].date)}`;
  return (
    <div>
      {!big && <h3 className="text-lead font-bold">{label}</h3>}
      <ol aria-label={label} className={`${big ? "" : "mt-3 "}grid grid-cols-7 ${big ? "gap-2 sm:gap-4" : "gap-1 sm:gap-3"}`}>
        {week.map((day) => {
          const status = dayStatus(day, day.date === today);
          return (
            <li key={day.date} className="flex flex-col items-center gap-2 text-center">
              <span className="sr-only">
                {longDay(day.date)}: {status.long}.
              </span>
              <span aria-hidden="true" className="text-body font-bold">
                {shortDay(day.date)}
              </span>
              <span aria-hidden="true" className={`flex items-center justify-center ${big ? "size-14 sm:size-20" : "size-11 sm:size-14"}`}>
                {status.kind === "rest" ? (
                  <span className="h-1.5 w-6 rounded-full bg-ink-soft/40" />
                ) : (
                  <span
                    className={`flex size-full items-center justify-center rounded-full border-4 ${STOP[status.kind]}`}
                  >
                    {status.kind === "done" && <CheckIcon className={big ? "size-10" : "size-7"} />}
                  </span>
                )}
              </span>
              <span aria-hidden="true" className="text-body leading-tight text-ink-soft [overflow-wrap:anywhere]">
                {status.short}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/**
 * "Most in one go: 6 times when you started (October 1, 2026). 12 times now." Plain words, no streaks or badges. Shown only
 * when there is a first and a later result to compare; never framed as a loss if it went down.
 */
function Growth({ first, latest }) {
  if (!first || !latest) return null;
  const unit = (value) => (latest.unit === "seconds" ? `${value} seconds` : `${value} ${value === 1 ? "time" : "times"}`);
  return (
    <p className="mt-3 flex gap-3 text-lead font-bold text-ink [text-wrap:pretty]">
      <TrendUpIcon className="mt-0.5 size-8 shrink-0 text-mint" />
      <span>
      {latest.unit === "seconds" ? "Longest hold" : "Most in one go"}: {unit(first.value)} when you started (
      {monthDayYear(first.at.slice(0, 10))}). {unit(latest.value)} now.
      </span>
    </p>
  );
}

function ByExercise({ entries }) {
  return (
    <section aria-labelledby="exercise-heading" className="flex flex-col gap-4">
      <h2 id="exercise-heading" className="flex items-center gap-3 text-title font-bold">
        <ProgressIcon className="size-9 shrink-0 text-mint" />
        Your exercises
      </h2>
      <ul className="flex flex-col gap-3">
        {entries.map((entry) => {
          const exercise = getExercise(entry.exerciseId);
          const amount =
            entry.totalSeconds > 0 && entry.totalReps === 0
              ? `${Math.round(entry.totalSeconds)} seconds of holding in all`
              : `${entry.totalReps} repetitions in all`;
          return (
            <li key={entry.exerciseId} className="flex gap-4 rounded-control border-4 border-ink/15 p-5 sm:gap-6">
              <Pictogram name={exercise?.pictogram ?? entry.exerciseId} className="size-14 shrink-0 text-mint sm:size-20" />
              <div className="min-w-0">
                <p className="text-lead font-bold">{exercise?.name ?? entry.exerciseId}</p>
                <p className="mt-1 text-lead text-ink-soft">
                  You did it {entry.times} {entry.times === 1 ? "time" : "times"}, {amount}.
                </p>
                <Growth first={entry.firstBest} latest={entry.latestBest} />
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
