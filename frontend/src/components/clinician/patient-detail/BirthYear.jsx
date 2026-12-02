import { useId, useState } from "react";
import { setPatientBirthYear } from "@/api/index.js";
import { useAction } from "@/hooks/useAction.js";

/**
 * Age from the year of birth ("About 78, born 1948"), with Add or Change: for patients who joined before
 * it was asked, or to fix a mistake. Saved on the patient's record and audit-logged.
 */
export function BirthYear({ patient, onSaved, canEdit = true }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [invalid, setInvalid] = useState(false);
  const saveYear = useAction((year) => setPatientBirthYear(patient.id, year));
  const busy = saveYear.busy;
  const error = invalid
    ? "Enter a year with 4 numbers, like 1948."
    : saveYear.error
      ? saveYear.error.message || "Couldn’t save it. Try again."
      : "";
  const clearError = () => (setInvalid(false), saveYear.reset());
  const id = useId();
  const known = patient.birthYear !== null && patient.birthYear !== undefined;

  async function save(event) {
    event.preventDefault();
    const bad = !/^\d{4}$/.test(draft.trim());
    setInvalid(bad);
    if (bad) return;
    const saved = await saveYear.run(Number(draft.trim()));
    if (!saved.ok) return;
    onSaved(saved.value);
    setEditing(false);
  }

  if (!editing) {
    return (
      <span className="inline-flex flex-wrap items-center gap-x-2">
        {known ? (
          <span>
            <span className="font-bold text-ink">About {patient.age}</span> (born {patient.birthYear})
          </span>
        ) : (
          <span>Year of birth not given</span>
        )}
        {canEdit && (
          <button
            type="button"
            onClick={() => (setDraft(known ? String(patient.birthYear) : ""), clearError(), setEditing(true))}
            aria-label={
              known ? `Change ${patient.firstName}’s year of birth` : `Add ${patient.firstName}’s year of birth`
            }
            className="min-h-6 font-bold text-mint underline underline-offset-4"
          >
            {known ? "Change" : "Add"}
          </button>
        )}
      </span>
    );
  }
  // Edited in place on the header line: same height as the text around it, Save and Cancel beside the field.
  return (
    <form onSubmit={save} noValidate className="inline-flex flex-wrap items-center gap-2 text-ink">
      <label htmlFor={id} className="font-bold">
        Year of birth
      </label>
      <input
        id={id}
        type="text"
        inputMode="numeric"
        maxLength={4}
        autoFocus
        value={draft}
        placeholder="1948"
        onChange={(event) => setDraft(event.target.value)}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onKeyDown={(event) => event.key === "Escape" && setEditing(false)}
        className={`tabular h-9 w-20 rounded-md border-2 border-ink/40 bg-ground px-2 text-base`}
      />
      <button
        type="submit"
        disabled={busy}
        className="h-9 rounded-md bg-mint px-3 font-bold text-ground hover:bg-mint-deep disabled:cursor-not-allowed disabled:opacity-60"
      >
        {busy ? "Saving…" : "Save"}
      </button>
      <button
        type="button"
        onClick={() => setEditing(false)}
        className="h-9 rounded-md border border-ink/30 px-3 font-bold hover:bg-ground-deep"
      >
        Cancel
      </button>
      {error && (
        <span id={`${id}-error`} role="alert" className="font-bold text-vermilion">
          {error}
        </span>
      )}
    </form>
  );
}
