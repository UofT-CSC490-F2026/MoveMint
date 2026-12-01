import { useState } from "react";
import { getPatientAudit } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";
import { formatDateTime } from "@/lib/format.js";

/**
 * Who viewed or changed this patient's data, newest first. Loaded only when asked for: opening it is
 * itself recorded in the log.
 */
export default function AccessHistory({ patientId }) {
  const [state, setState] = useState({ status: "closed", events: [] });

  async function open() {
    setState({ status: "loading", events: [] });
    try {
      setState({ status: "ready", events: await getPatientAudit(patientId) });
    } catch {
      setState({ status: "error", events: [] });
    }
  }

  return (
    <section aria-labelledby="access-heading" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="access-heading" className="text-xl font-bold">
          Access history
        </h2>
        {state.status === "closed" || state.status === "error" ? (
          <SmallButton onClick={open}>Show access history</SmallButton>
        ) : (
          <SmallButton onClick={() => setState({ status: "closed", events: [] })}>Hide</SmallButton>
        )}
      </div>
      <p className="text-ink-soft">
        Everyone who opened or changed this patient’s information, kept for privacy law. Opening this list is recorded
        too.
      </p>
      {state.status === "loading" && <p aria-live="polite">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="font-bold">
          Couldn’t load the access history. Try again.
        </p>
      )}
      {state.status === "ready" && (
        <div className="max-h-96 overflow-auto">
          <table className="w-full min-w-[36rem] border-collapse text-left">
            <caption className="sr-only">Access history, newest first</caption>
            <thead className="sticky top-0 bg-ground">
              <tr className="border-b-2 border-ink">
                <th scope="col" className="px-3 py-2">
                  When
                </th>
                <th scope="col" className="px-3 py-2">
                  Who
                </th>
                <th scope="col" className="px-3 py-2">
                  What
                </th>
              </tr>
            </thead>
            <tbody>
              {state.events.map((event) => (
                <tr key={event.id} className="border-b border-ink/15">
                  <td className="whitespace-nowrap px-3 py-2">{formatDateTime(event.at)}</td>
                  <td className="px-3 py-2">{who(event.actor)}</td>
                  <td className="px-3 py-2">{event.what}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function who(actor) {
  if (actor.role === "system") return "MoveMint admin";
  const name = actor.firstName ?? "A deleted account";
  return `${name} (${actor.role})`;
}
