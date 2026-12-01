import { Fragment, useId, useState } from "react";
import { formatDateTime } from "@/lib/format.js";
import { exerciseName } from "@/components/clinician/patient-detail/shared.jsx";

const FEELINGS = { easy: "Easy", just_right: "Just right", hard: "Hard" };

/** One saved exercise; a camera one can open its session summary underneath. */
export function ResultRow({ result: r }) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const summary = r.liveSummary;
  return (
    <Fragment>
      <tr className={`align-top ${open ? "" : "border-b border-ink/10"}`}>
        <td className="px-3 py-2">{formatDateTime(r.savedAt)}</td>
        <td className="px-3 py-2">{exerciseName(r.exerciseId)}</td>
        <td className="tabular px-3 py-2">
          {amount(r)}
          {r.stoppedEarly && <span className="block text-ink-soft">stopped early</span>}
        </td>
        <td className="px-3 py-2">{FEELINGS[r.feeling] ?? "—"}</td>
        <td className="px-3 py-2">{r.mode === "live" ? "Camera" : "Patient tapped"}</td>
        {/* No vertical padding: the 44px button's label then lines up with the other cells' first line. */}
        <td className="px-3 text-right">
          {summary && (
            <button
              type="button"
              aria-expanded={open}
              aria-controls={detailsId}
              onClick={() => setOpen((o) => !o)}
              className="inline-flex min-h-11 items-center gap-1 whitespace-nowrap text-sm font-bold text-mint underline underline-offset-4"
            >
              {open ? "Hide session" : "Show session"}
              <span aria-hidden="true" className="no-underline">
                {open ? "▴" : "▾"}
              </span>
            </button>
          )}
        </td>
      </tr>
      {summary && open && (
        <tr id={detailsId} className="border-b border-ink/15">
          <td colSpan={6} className="px-3 pb-4">
            <SessionSummary summary={summary} uploaded={Boolean(r.sessionId)} />
          </td>
        </tr>
      )}
    </Fragment>
  );
}

const clock = (ms) => {
  const seconds = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

const TONES = { good: "Good", adjust: "Adjust", stop: "Stop" };

// What the form heuristics found (form-analysis-heuristic/form_heuristics/sit_to_stand.py RESPONSES).
const ISSUES = {
  extension: "Didn't stand fully",
  depth: "Didn't sit back far enough",
  trunk_lean: "Leaned forward",
  asymmetry: "Uneven legs",
  excessive_depth: "Sat too low",
  feet_too_narrow: "Feet too close",
  feet_too_wide: "Feet too wide",
  knee_valgus: "Knees falling inward",
  lateral_lean: "Leaned to the side",
  heel_lift: "Heels lifted",
  fast_descent: "Sat down too fast",
};

const issueLabel = (issue) => ISSUES[issue] ?? issue.replaceAll("_", " ");

/** What the browser counted and told the patient, from the session's start (after the standing check). */
function SessionSummary({ summary, uploaded }) {
  const start = summary.calibrationMs ?? 0;
  const since = (ms) => clock(ms - start);
  const lost = summary.feedback.filter((f) => f.text.startsWith("I can’t see you")).length;
  const times = summary.reps.map((r) => r.durationMs / 1000);
  const average = times.length ? times.reduce((a, b) => a + b, 0) / times.length : null;
  return (
    <div className="grid gap-4 rounded-control bg-ground-deep p-4 md:grid-cols-2">
      <div>
        <h3 className="font-bold">Reps, as counted live</h3>
        {summary.reps.length === 0 ? (
          <p className="text-ink-soft">None counted.</p>
        ) : (
          <>
            <p className="text-ink-soft">
              {summary.reps.length} reps · about {average.toFixed(1)} s each
              {times.length > 1 &&
                ` (fastest ${Math.min(...times).toFixed(1)} s, slowest ${Math.max(...times).toFixed(1)} s)`}
            </p>
            <table className="mt-2 border-collapse text-left">
              <caption className="sr-only">Each rep</caption>
              <thead>
                <tr className="border-b border-ink">
                  <th scope="col" className="py-1 pr-4">
                    Rep
                  </th>
                  <th scope="col" className="py-1 pr-4">
                    At
                  </th>
                  <th scope="col" className="py-1">
                    Took
                  </th>
                </tr>
              </thead>
              <tbody className="tabular">
                {summary.reps.map((rep) => (
                  <tr key={rep.rep}>
                    <td className="py-0.5 pr-4">{rep.rep}</td>
                    <td className="py-0.5 pr-4">{since(rep.atMs)}</td>
                    <td className="py-0.5">{(rep.durationMs / 1000).toFixed(1)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
      <div>
        <h3 className="font-bold">What the patient was told</h3>
        {lost > 0 && (
          <p className="text-ink-soft">
            Lost sight of them {lost === 1 ? "once" : `${lost} times`}; counting paused until they were back.
          </p>
        )}
        <ol className="mt-2 flex flex-col gap-1">
          {summary.feedback.map((f) => (
            <li key={`${f.atMs}-${f.text}`} className="flex gap-3">
              <span className="tabular w-12 shrink-0 text-ink-soft">{since(f.atMs)}</span>
              <span className="w-16 shrink-0 font-bold">{TONES[f.tone] ?? f.tone}</span>
              <span>{f.text}</span>
            </li>
          ))}
        </ol>
      </div>
      {/* Sessions saved before this list existed don't have it. */}
      {summary.incomplete && <IncompleteReps entries={summary.incomplete} since={since} />}
      <p className="text-ink-soft md:col-span-2">
        {uploaded
          ? "Joint positions were uploaded for measuring."
          : "Joint positions haven’t arrived yet, so this session hasn’t been measured."}{" "}
        Times are from when counting started.
      </p>
    </div>
  );
}

/** Attempts the form check didn't count, with what the coach said: where the patient may be struggling. */
function IncompleteReps({ entries, since }) {
  return (
    <div className="md:col-span-2">
      <h3 className="font-bold">Reps not counted</h3>
      {entries.length === 0 ? (
        <p className="text-ink-soft">None. Every checked attempt counted.</p>
      ) : (
        <>
          <p className="text-ink-soft">
            {entries.length === 1 ? "1 attempt" : `${entries.length} attempts`} didn’t pass the form check.
          </p>
          <ol className="mt-2 flex flex-col gap-1">
            {entries.map((entry) => (
              <li key={entry.repIndex} className="flex gap-3">
                <span className="tabular w-12 shrink-0 text-ink-soft">{since(entry.atMs)}</span>
                <span className="w-48 shrink-0 font-bold">
                  {entry.issue ? issueLabel(entry.issue) : "Form not counted"}
                </span>
                <span>
                  {entry.cue ? `Coach: “${entry.cue}”` : <span className="text-ink-soft">No spoken cue</span>}
                </span>
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}

function amount(result) {
  const parts = result.sides.map((s) => {
    const value = result.kind === "hold" ? `${Math.round(s.seconds)} s` : `${s.reps}`;
    return s.side ? `${s.side} ${value}` : value;
  });
  return `${parts.join(", ")}${result.kind === "hold" ? "" : " reps"}`;
}
