import { useState } from "react";
import Button from "@/components/ui/Button.jsx";
import { KEYS, getItem, setItem } from "@/lib/storage.js";
import { LONG_DAY, formatDay, localDay } from "@/lib/format.js";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";

/** "The new plan started today" / "on Monday, November 24". */
function startedWhen(startDate) {
  return startDate === localDay() ? "today" : `on ${formatDay(startDate, LONG_DAY)}`;
}

/**
 * When the care team changed the plan (or set up the first one), Today says so above the plan until the
 * patient presses "Got it". A free account's first plan is the starter plan, chosen from their answers. Remembered on this device only; the server shows it for a week after it starts.
 */
export function PlanChanged({ change }) {
  const [hidden, setHidden] = useState(() => getItem(KEYS.planChangeSeen) === String(change.id));
  const hasCareTeam = useHasCareTeam();
  if (hidden) return null;
  const who = change.by?.firstName
    ? `${change.by.firstName}, your clinician,`
    : hasCareTeam
      ? "Your care team"
      : "MoveMint";
  const set = hasCareTeam ? "set up your exercises" : "chose your exercises from your answers";
  const dismiss = () => {
    setItem(KEYS.planChangeSeen, String(change.id)); // not remembered: it shows again next time
    setHidden(true);
  };
  return (
    <section
      aria-labelledby="plan-changed-heading"
      className="flex max-w-4xl flex-col items-start gap-3 rounded-control border-4 border-mint bg-mint-pale p-5 sm:flex-row sm:items-center sm:justify-between"
    >
      <div>
        <h2 id="plan-changed-heading" className="text-title font-bold">
          {change.first ? "Your exercises are ready" : "Your plan has changed"}
        </h2>
        <p className="mt-1 text-lead [text-wrap:pretty]">
          {change.first
            ? `${who} ${set}. They started ${startedWhen(change.startDate)}.`
            : `${who} updated your exercises. The new plan started ${startedWhen(change.startDate)}. Some days may have different exercises.`}
        </p>
      </div>
      <Button variant="secondary" onClick={dismiss} className="shrink-0">
        Got it
      </Button>
    </section>
  );
}
