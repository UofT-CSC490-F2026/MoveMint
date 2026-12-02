import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { approveBaseline } from "@/api/index.js";
import { AlertIcon, CheckIcon } from "@/components/ui/Icons.jsx";
import { SmallButton } from "@/components/clinician/common.jsx";
import { formatDate } from "@/lib/format.js";
import { exerciseName } from "@/components/clinician/patient-detail/shared.jsx";
import { useAction } from "@/hooks/useAction.js";

const HOW = {
  camera: (b) => `Practised with the camera, ${b.usableReps} clear reps`,
  in_person: () => "Done together in clinic",
  carried_over: () => "Already doing it before first sessions were recorded",
  self_guided: () => "Doing it on their own before joining you (MoveMint starter plan)",
};

/**
 * Introduced in clinic: each plan exercise must be shown to the patient (and, with the camera, recorded as
 * their baseline) before they can do it at home.
 */
export function Baselines({ patientId, firstName, baselines, onApproved, canEdit = true }) {
  const needed = baselines.filter((b) => b.status === "needed").length;
  return (
    <section aria-labelledby="baselines-heading" className="flex flex-col gap-3">
      <h2 id="baselines-heading" className="text-lg font-bold">
        First session in clinic
      </h2>
      <p className="max-w-3xl">
        {needed
          ? `${firstName} can’t do ${needed === 1 ? "1 exercise" : `${needed} exercises`} at home until you’ve introduced ${needed === 1 ? "it" : "them"} in clinic.`
          : `Every exercise has been introduced, so ${firstName} can do them all at home.`}{" "}
        For exercises the camera can count, practise together in front of the camera and approve once they’ve done 3
        careful reps safely.
      </p>
      <ul className="flex max-w-3xl flex-col divide-y divide-ink/15 border-y border-ink/15">
        {baselines.map((entry) => (
          <BaselineRow
            key={entry.exerciseId}
            patientId={patientId}
            entry={entry}
            onApproved={onApproved}
            canEdit={canEdit}
          />
        ))}
      </ul>
    </section>
  );
}

function BaselineRow({ patientId, entry, onApproved, canEdit }) {
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState("");
  const approve = useAction((body) => approveBaseline(patientId, body));
  const saving = approve.busy;
  const error = approve.error ? "Couldn’t save that. Try again." : "";
  const noteId = useId();
  const { exerciseId, camera, status, baseline } = entry;
  const approved = status === "approved";

  async function markDone() {
    const done = await approve.run({ exerciseId, note: note.trim() || undefined });
    if (!done.ok) return;
    onApproved(done.value);
    setConfirming(false);
  }

  return (
    <li className="flex flex-col gap-2 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-bold">{exerciseName(exerciseId)}</p>
          <p className="flex items-center gap-1.5">
            {approved ? (
              <>
                <CheckIcon className="size-5 shrink-0 text-mint" /> Introduced
                <span className="text-ink-soft">
                  {" "}
                  · {HOW[baseline.method]?.(baseline) ?? baseline.method} · {formatDate(baseline.approvedAt)}
                  {baseline.approvedBy && ` by ${baseline.approvedBy.firstName}`}
                </span>
              </>
            ) : (
              <>
                <AlertIcon className="size-5 shrink-0" /> Not introduced yet: locked at home
              </>
            )}
          </p>
          {baseline?.note && <p className="text-ink-soft">“{baseline.note}”</p>}
        </div>
        {!canEdit ? null : camera ? (
          <Link
            to={`/clinician/patients/${patientId}/baseline/${exerciseId}`}
            className={[
              "inline-flex min-h-11 items-center rounded-control border-2 px-4 font-bold no-underline",
              approved
                ? "border-ink text-ink hover:bg-ground-deep"
                : "border-mint bg-mint text-ground hover:bg-mint-deep",
            ].join(" ")}
          >
            {approved ? "Practise again" : "Practise with camera"}
          </Link>
        ) : (
          !approved &&
          !confirming && (
            <SmallButton variant="primary" onClick={() => setConfirming(true)}>
              Mark as done together
            </SmallButton>
          )
        )}
      </div>
      {confirming && (
        <div className="flex max-w-xl flex-col gap-2 rounded-control border-2 border-ink p-3">
          <p>Only mark this once you’ve done the exercise with the patient and they can do it safely on their own.</p>
          <label htmlFor={noteId} className="font-bold">
            Note (optional)
          </label>
          <input
            id={noteId}
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
            className={`min-h-11 rounded-lg border-2 border-ink/40 bg-ground px-3`}
          />
          {error && (
            <p role="alert" className="font-bold">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <SmallButton variant="primary" onClick={markDone} disabled={saving}>
              {saving ? "Saving…" : "Yes, done together in clinic"}
            </SmallButton>
            <SmallButton onClick={() => setConfirming(false)} disabled={saving}>
              Cancel
            </SmallButton>
          </div>
        </div>
      )}
    </li>
  );
}
