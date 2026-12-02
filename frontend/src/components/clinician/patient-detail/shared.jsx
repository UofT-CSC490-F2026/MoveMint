// Pieces the patient detail sections share: a titled panel, the table header row, exercise names.
import { getExercise } from "@/data/exercises.js";
import Card from "@/components/ui/Card.jsx";

export const exerciseName = (id) => getExercise(id)?.name ?? id;

// One visual language for every block on the page: a quiet card, a bold heading with its action on the
// right, and any caveats as a small footnote rather than a paragraph in the way.
export const HEAD_ROW = "border-b border-ink/25";

// Recent exercises and Notes sit side by side at this height on wide screens; their lists scroll inside.
export const PAIRED = "xl:h-[36rem]";

export function Panel({ id, title, action, footnote, className = "", children }) {
  return (
    <Card as="section" aria-labelledby={id} className={`flex min-h-0 flex-col gap-4 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={id} className="text-lg font-bold">
          {title}
        </h2>
        {action}
      </div>
      {children}
      {footnote && <p className="text-sm text-ink-soft">{footnote}</p>}
    </Card>
  );
}
