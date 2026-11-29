import { useEffect, useRef, useState } from "react";
import { getMyAudit } from "../api/index.js";
import Button from "../components/Button.jsx";

// What each recorded action means, in words for the patient. Anything else uses the server's words.
const PHRASES = {
  "patient.viewed": "looked at your exercises and progress",
  "notes.viewed": "read your care notes",
  "note.added": "added a care note",
  "plan.changed": "changed your exercise plan",
  "plan_history.viewed": "looked at your past plans",
  "trends.viewed": "looked at how each exercise is going",
  "baselines.viewed": "looked at your first sessions",
  "baseline.approved": "approved a first session with you",
  "baseline.recorded": "recorded a first session with you",
  "unwell.acknowledged": "saw that you felt unwell",
  "audit.viewed": "looked at this list",
  "patient.paused": "paused your programme",
  "patient.resumed": "started your programme again",
  "patient.discharged": "finished your programme",
  "patient.transferred": "moved you to another clinician",
  "unwell.reported": "said you felt unwell",
  "contact.changed": "changed your emergency contact",
  "contact.removed": "removed your emergency contact",
  "timezone.changed": "changed your time zone",
  "birth_year.changed": "changed your year of birth",
  "reminder.changed": "changed your daily reminder",
  "display.changed": "changed the text size or colours",
  "data.exported": "downloaded your information",
  "account.created": "joined MoveMint",
  "care_team.added": "added someone to your care team",
  "care_team.removed": "took someone off your care team",
  "care_team.access_changed": "changed what someone on your care team can do",
  "care_team.main_changed": "changed your main clinician",
};

const when = (iso) =>
  new Date(iso).toLocaleString("en-CA", { weekday: "long", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });

/** Settings > Who has seen your information: every look or change, newest first, in plain words. */
export default function MyHistory() {
  const [state, setState] = useState({ status: "loading", events: [] });
  const headingRef = useRef(null);

  const load = () => {
    setState({ status: "loading", events: [] });
    getMyAudit()
      .then((events) => setState({ status: "ready", events }))
      .catch(() => setState({ status: "error", events: [] }));
  };
  useEffect(load, []);
  useEffect(() => headingRef.current?.focus(), []);

  return (
    <section aria-labelledby="history-heading" className="flex max-w-3xl flex-col gap-6">
      <header>
        <h1 ref={headingRef} tabIndex={-1} id="history-heading" className="text-display font-bold tracking-[-0.02em] outline-none">
          Who has seen your information
        </h1>
        <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
          Every time someone looks at or changes your information in MoveMint, it is written down here.
        </p>
      </header>

      {state.status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting the list…
        </p>
      )}
      {state.status === "error" && (
        <div role="alert">
          <p className="text-lead font-bold">We could not load the list. Check that your internet is on.</p>
          <Button variant="secondary" className="mt-4" onClick={load}>
            Try again
          </Button>
        </div>
      )}
      {state.status === "ready" && state.events.length === 0 && (
        <p className="text-lead">Nobody has looked at your information yet.</p>
      )}
      {state.status === "ready" && state.events.length > 0 && (
        <ol className="flex flex-col divide-y-2 divide-ink/15 border-y-2 border-ink/15">
          {state.events.map((event) => (
            <li key={event.id} className="py-4">
              <p className="text-lead">
                <span className="font-bold">{event.actor.role === "patient" ? "You" : name(event.actor)}</span>{" "}
                {PHRASES[event.action] ?? event.what.toLowerCase()}
              </p>
              <p className="text-body text-ink-soft">{when(event.at)}</p>
            </li>
          ))}
        </ol>
      )}

      <Button to="/settings" variant="secondary" className="self-start">
        Back to Settings
      </Button>
    </section>
  );
}

function name(actor) {
  if (actor.role === "system") return "The MoveMint team";
  const first = actor.firstName ?? "Someone who has left";
  return actor.role === "clinician" ? `${first}, your clinician,` : first;
}
