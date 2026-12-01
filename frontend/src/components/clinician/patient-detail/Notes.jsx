import { useId, useState } from "react";
import { addNote } from "@/api/index.js";
import { SCROLL_FOCUS, SmallButton } from "@/components/clinician/common.jsx";
import { formatDateTime } from "@/lib/format.js";
import Card from "@/components/ui/Card.jsx";
import { PAIRED } from "@/components/clinician/patient-detail/shared.jsx";
import { useAction } from "@/hooks/useAction.js";

const NOTE_MAX = 2000;

/** Clinicians' notes, newest first. Add-only, so the record can be trusted. */
export function Notes({ patientId, firstName, notes, onAdded, canAdd = true }) {
  const [body, setBody] = useState("");
  const [empty, setEmpty] = useState(false);
  const [saved, setSaved] = useState("");
  const add = useAction((text) => addNote(patientId, text));
  const saving = add.busy;
  const error = empty
    ? "Write something first."
    : add.error
      ? "Couldn’t save the note. Your text is still here; try again."
      : "";
  const id = useId();

  async function save(event) {
    event.preventDefault();
    setSaved("");
    setEmpty(!body.trim());
    if (!body.trim()) return;
    const added = await add.run(body.trim());
    if (!added.ok) return;
    onAdded(added.value);
    setBody("");
    setSaved("Note saved.");
  }

  return (
    <Card as="section" aria-labelledby="notes-heading" className={`flex min-h-0 flex-col gap-4 ${PAIRED}`}>
      <h2 id="notes-heading" className="text-lg font-bold">
        Notes
      </h2>
      {!canAdd && <p className="text-sm text-ink-soft">Join {firstName}’s care team to add notes.</p>}
      {canAdd && (
        <form onSubmit={save} noValidate className="flex max-w-3xl shrink-0 flex-col gap-2">
          <label htmlFor={`${id}-body`} className="text-sm font-bold">
            Add a note about {firstName}
          </label>
          <textarea
            id={`${id}-body`}
            rows={3}
            maxLength={NOTE_MAX}
            value={body}
            onChange={(event) => setBody(event.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={`${id}-hint ${id}-count${error ? ` ${id}-error` : ""}`}
            className={`rounded-lg border-2 border-ink/40 bg-ground p-3`}
          />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <SmallButton type="submit" variant="primary" disabled={saving}>
              {saving ? "Saving…" : "Save note"}
            </SmallButton>
            <span id={`${id}-count`} className="tabular text-sm text-ink-soft">
              {body.length} of {NOTE_MAX} characters
            </span>
          </div>
          <p id={`${id}-hint`} className="text-sm text-ink-soft">
            Notes can’t be edited or deleted. To correct one, add a new note.
          </p>
          {error && (
            <p id={`${id}-error`} role="alert" className="font-bold">
              {error}
            </p>
          )}
          <p aria-live="polite" className="text-sm font-bold empty:hidden">
            {saved}
          </p>
        </form>
      )}
      {notes.length === 0 ? (
        <p className="text-ink-soft">No notes yet.</p>
      ) : (
        <ol
          aria-label="Notes, newest first"
          tabIndex={0}
          className={`-mx-5 flex max-h-[24rem] min-h-0 max-w-3xl flex-1 flex-col divide-y divide-ink/15 overflow-y-auto border-t border-ink/15 px-5 xl:max-h-none ${SCROLL_FOCUS}`}
        >
          {notes.map((note) => (
            <li key={note.id} className="py-3">
              <p className="text-sm text-ink-soft">
                <span className="font-bold text-ink">{note.author?.firstName ?? "A former clinician"}</span> ·{" "}
                {formatDateTime(note.createdAt)}
              </p>
              <p className="mt-1 whitespace-pre-wrap [overflow-wrap:anywhere]">{note.body}</p>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
