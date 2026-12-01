import { useEffect, useState } from "react";
import { getMyBirthYear, getToday } from "@/api/index.js";
import { retryPendingUploads } from "@/lib/session/pendingUploads.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { useLoad } from "@/hooks/useLoad.js";
import { formatLongDate } from "@/lib/format.js";
import { Count, Plan } from "@/components/today/Plan.jsx";
import { PlanChanged } from "@/components/today/PlanChanged.jsx";

function greeting(date) {
  const hour = date.getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export default function Today() {
  const state = useLoad((signal) => getToday({ signal }), []);
  const now = new Date();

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
          <p className="mt-2 text-lead text-ink-soft">{formatLongDate(now)}</p>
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
      {state.status === "error" && <LoadError onRetry={state.reload} />}
      {state.status === "ready" && state.data.programme && <ProgrammeMessage programme={state.data.programme} />}
      {state.status === "ready" && !state.data.programme && state.data.planChange && (
        <PlanChanged change={state.data.planChange} />
      )}
      {state.status === "ready" && !state.data.programme && <Plan plan={plan} done={done} open={open} name={name} />}
      {state.status === "ready" && missingYear && <AddBirthYear />}
    </div>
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
    <section
      aria-labelledby="birth-year-invite"
      className="flex max-w-3xl flex-col items-start gap-3 border-t-2 border-ink/15 pt-6"
    >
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
