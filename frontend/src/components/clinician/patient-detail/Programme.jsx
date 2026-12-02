import { useEffect, useId, useState } from "react";
import { useNavigate } from "react-router-dom";
import { listClinicians, setPatientStatus, transferPatient } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";
import { formatDateTime } from "@/lib/format.js";

const STATUS_WORDS = {
  active: "Active: doing their exercises at home.",
  paused: "Paused: no exercises or reminders until you resume.",
  discharged: "Discharged: finished the programme.",
};

/**
 * Where the patient is in the programme, and the actions that change it: pause / resume / discharge,
 * and moving them to another clinician. Each asks first; pausing and discharging take an optional reason.
 */
export default function Programme({ patient, onChanged, canEdit = true, canHandOver = true }) {
  const navigate = useNavigate();
  const [asking, setAsking] = useState(null); // pause | discharge | resume | transfer
  const [reason, setReason] = useState("");
  const [clinicians, setClinicians] = useState(null);
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const reasonId = useId();
  const targetId = useId();
  const status = patient.status ?? "active";

  useEffect(() => {
    if (asking !== "transfer" || clinicians) return;
    listClinicians()
      .then((list) => {
        setClinicians(list);
        setTarget(list[0]?.id ?? "");
      })
      .catch(() => setError("Couldn’t load the other clinicians. Try again."));
  }, [asking, clinicians]);

  const ask = (action) => {
    setAsking(action);
    setReason("");
    setError("");
  };

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      if (asking === "transfer") {
        const moved = await transferPatient(patient.id, target);
        navigate("/clinician/patients", {
          state: {
            notice: `${patient.firstName} is now ${moved.clinician?.firstName ?? "another clinician"}’s patient.`,
          },
        });
        return;
      }
      onChanged(await setPatientStatus(patient.id, asking, reason));
      setAsking(null);
    } catch {
      setError("Couldn’t save that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const QUESTIONS = {
    pause: `Pause ${patient.firstName}’s programme? They won’t see exercises or get reminders until you resume it. “I feel unwell” still works.`,
    discharge: `Discharge ${patient.firstName}? Their programme ends; you can resume it later if needed.`,
    resume: `Resume ${patient.firstName}’s programme? Their plan shows again from today.`,
    transfer: `Move ${patient.firstName} to another clinician? You will no longer see them.`,
  };

  return (
    <section aria-labelledby="programme-heading" className="flex flex-col gap-3">
      <h2 id="programme-heading" className="text-xl font-bold">
        Programme
      </h2>
      <p>
        <span className="font-bold">{STATUS_WORDS[status]}</span>
        {patient.statusChangedAt && (
          <span className="text-ink-soft"> Since {formatDateTime(patient.statusChangedAt)}.</span>
        )}
        {patient.statusReason && <span className="text-ink-soft"> Reason: “{patient.statusReason}”</span>}
      </p>
      {!asking && (
        <div className="flex flex-wrap gap-2">
          {status === "active" && (
            <SmallButton onClick={() => ask("pause")} disabled={!canEdit}>
              Pause programme
            </SmallButton>
          )}
          {status !== "active" && (
            <SmallButton onClick={() => ask("resume")} disabled={!canEdit}>
              Resume programme
            </SmallButton>
          )}
          {status !== "discharged" && (
            <SmallButton onClick={() => ask("discharge")} disabled={!canEdit}>
              Discharge
            </SmallButton>
          )}
          {/* Only the main clinician hands a patient over; heads change care teams in the Care team panel. */}
          {canHandOver && <SmallButton onClick={() => ask("transfer")}>Move to another clinician</SmallButton>}
        </div>
      )}
      {asking && (
        <div
          role="group"
          aria-labelledby="programme-question"
          className="flex max-w-xl flex-col gap-3 rounded-control border-2 border-ink p-4"
        >
          <p id="programme-question" className="font-bold">
            {QUESTIONS[asking]}
          </p>
          {(asking === "pause" || asking === "discharge") && (
            <>
              <label htmlFor={reasonId} className="font-bold">
                Reason (optional, the patient doesn’t see it)
              </label>
              <input
                id={reasonId}
                value={reason}
                maxLength={500}
                onChange={(e) => setReason(e.target.value)}
                className={`min-h-11 rounded-lg border-2 border-ink/40 bg-ground px-3`}
              />
            </>
          )}
          {asking === "transfer" && clinicians?.length === 0 && <p>There are no other clinicians to move them to.</p>}
          {asking === "transfer" && clinicians?.length > 0 && (
            <>
              <label htmlFor={targetId} className="font-bold">
                Move to
              </label>
              <select
                id={targetId}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                className={`min-h-11 w-fit rounded-lg border-2 border-ink/40 bg-ground px-3`}
              >
                {clinicians.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.firstName}
                  </option>
                ))}
              </select>
            </>
          )}
          {error && (
            <p role="alert" className="font-bold">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <SmallButton variant="primary" onClick={confirm} disabled={busy || (asking === "transfer" && !target)}>
              {busy
                ? "Saving…"
                : { pause: "Yes, pause", discharge: "Yes, discharge", resume: "Yes, resume", transfer: "Yes, move" }[
                    asking
                  ]}
            </SmallButton>
            <SmallButton onClick={() => setAsking(null)} disabled={busy}>
              Cancel
            </SmallButton>
          </div>
        </div>
      )}
    </section>
  );
}
