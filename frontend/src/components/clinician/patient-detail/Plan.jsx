import { getExercise } from "@/data/exercises.js";
import { describeForClinician } from "@/lib/prescription.js";
import { formatDateTime, formatDay } from "@/lib/format.js";
import { Th } from "@/components/ui/Table.jsx";
import { HEAD_ROW, exerciseName } from "@/components/clinician/patient-detail/shared.jsx";

export function PlanTable({ items, empty, showStart }) {
  if (!items.length) return <p className="text-ink-soft">{empty}</p>;
  return (
    <table className="w-full border-collapse text-left">
      <thead>
        <tr className={HEAD_ROW}>
          <Th scope="col">#</Th>
          <Th scope="col">Exercise</Th>
          <Th scope="col">Prescription</Th>
          <Th scope="col">Min</Th>
          {showStart && <Th scope="col">Starts</Th>}
        </tr>
      </thead>
      <tbody>
        {items.map((item, index) => (
          <tr key={item.id} className="border-b border-ink/10 last:border-b-0">
            <td className="tabular px-3 py-2 text-ink-soft">{index + 1}</td>
            <td className="px-3 py-2">{exerciseName(item.exerciseId)}</td>
            <td className="px-3 py-2">
              {describeForClinician(getExercise(item.exerciseId), item) || JSON.stringify(item.target)}
            </td>
            <td className="tabular px-3 py-2">{item.minutes}</td>
            {showStart && <td className="px-3 py-2">{formatDay(item.startDate)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Who changed the plan, when, from which day, and to what. */
export function PlanHistory({ changes }) {
  if (!changes.length) return <p className="text-sm text-ink-soft">No plan changes recorded yet.</p>;
  return (
    <details>
      <summary className="cursor-pointer py-1 text-sm font-bold text-mint">Plan history ({changes.length})</summary>
      <ol className="mt-1 flex max-w-3xl flex-col divide-y divide-ink/15">
        {changes.map((change) => (
          <li key={change.id} className="py-2 text-sm">
            <p>
              <span className="font-bold">{formatDateTime(change.createdAt)}</span> ·{" "}
              {change.author?.firstName ??
                (change.starter ? "Starter plan from their sign-up answers" : "A former clinician")}{" "}
              · from {formatDay(change.startDate)}
            </p>
            <p className="text-ink-soft">
              {change.items.length === 0
                ? "No exercises (rest days)"
                : change.items
                    .map(
                      (item) =>
                        `${exerciseName(item.exerciseId)}: ${describeForClinician(getExercise(item.exerciseId), item)}, ${item.minutes} min`,
                    )
                    .join(" · ")}
            </p>
          </li>
        ))}
      </ol>
    </details>
  );
}
