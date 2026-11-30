import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { approveBaseline, getPatientDetail, uploadBaselineSession } from "../../api/index.js";
import { getExercise } from "../../data/exercises.js";
import { useCamera } from "../../lib/useCamera.js";
import CameraSetup from "../../components/session/CameraSetup.jsx";
import LiveSession from "../../components/session/LiveSession.jsx";
import { AlertIcon, CheckIcon } from "../../components/Icons.jsx";
import { LoadState, SmallButton } from "../../components/clinician/common.jsx";

const NEEDED = 3;
// The pipeline's reasons (data_pipeline/shared/gold_schema.py EXCLUSION_REASONS), in plain words.
const EXCLUSIONS = {
  too_short: "Too quick to measure",
  low_detection_rate: "Body not seen well enough",
  missing_joint: "Part of the body out of view",
  moved_from_spot: "Moved away from their spot",
};

/**
 * Record a patient's baseline for a camera exercise, in clinic, on the clinician's computer. The patient
 * does the exercise in front of the camera with the same screens as at home (camera setup, count-in,
 * standing calibration, live count) aiming for 3 good reps. The recording is processed like any session;
 * the clinician then sees each rep and either uses it as the baseline (needs 3 usable reps) or records again.
 *
 * Steps: intro → camera → live → checking → review → approved, or stopped (unwell, camera off, nothing recorded).
 */
export default function RecordBaseline() {
  const { patientId, exerciseId } = useParams();
  const navigate = useNavigate();
  const exercise = getExercise(exerciseId);
  const camera = useCamera();
  const [patient, setPatient] = useState({ status: "loading", data: null });
  const [step, setStep] = useState("intro");
  const [attempt, setAttempt] = useState(0);
  const [stopped, setStopped] = useState(null); // why the last attempt ended without a recording
  const [upload, setUpload] = useState({ status: "idle", payload: null, summary: null, error: "" });

  const load = useCallback(() => {
    setPatient({ status: "loading", data: null });
    getPatientDetail(patientId, 7)
      .then((data) => setPatient({ status: "ready", data }))
      .catch(() => setPatient({ status: "error", data: null }));
  }, [patientId]);
  useEffect(load, [load]);

  const { stop: stopCamera } = camera;
  useEffect(() => stopCamera, [stopCamera]); // the camera is off whenever this page isn't showing

  const send = useCallback(
    (payload) => {
      setStep("checking");
      setUpload({ status: "sending", payload, summary: null, error: "" });
      uploadBaselineSession(patientId, payload)
        .then((summary) => {
          setUpload({ status: "done", payload, summary, error: "" });
          setStep("review");
        })
        .catch((error) => {
          setUpload({ status: "failed", payload, summary: null, error: error.message || "The recording couldn’t be checked." });
          setStep("review");
        });
    },
    [patientId],
  );

  if (patient.status !== "ready") return <LoadState status={patient.status} what="this patient" onRetry={load} />;
  const { firstName } = patient.data.patient;
  const back = `/clinician/patients/${patientId}`;

  if (!exercise || exercise.tracking !== "live") {
    return (
      <section role="alert" className="flex max-w-2xl flex-col gap-3 text-base">
        <h1 className="text-[2rem] font-bold">The camera can’t record this exercise</h1>
        <p>Mark it as done together in clinic on {firstName}’s page instead.</p>
        <Link to={back} className="font-bold text-mint">
          ← Back to {firstName}
        </Link>
      </section>
    );
  }

  const leave = (reason) => {
    camera.stop();
    setStopped(reason);
    setStep("intro");
  };
  const recordAgain = () => {
    setStopped(null);
    setUpload({ status: "idle", payload: null, summary: null, error: "" });
    setAttempt((n) => n + 1);
    setStep("camera");
    camera.start();
  };

  switch (step) {
    case "camera":
      return (
        <CameraSetup
          exercise={exercise}
          stepLabel={`${firstName}’s baseline`}
          camera={camera}
          onReady={() => setStep("live")}
          onManual={() => leave("cancelled")}
          leaveLabel="Go back"
        />
      );
    case "live":
      return (
        <LiveSession
          key={attempt}
          exercise={exercise}
          target={{ reps: NEEDED }}
          side={exercise.perSide ? "left" : null}
          stepLabel={`${firstName}’s baseline: ${NEEDED} good ones`}
          camera={camera}
          leaveLabel="Go back"
          onManual={() => leave("cancelled")}
          onUnwell={() => leave("unwell")}
          onFinish={(result) => {
            camera.stop();
            if (result.recording?.payload) send(result.recording.payload);
            else leave("nothing");
          }}
        />
      );
    case "checking":
      return (
        <section className="flex max-w-2xl flex-col gap-3 text-base" aria-busy="true">
          <h1 className="text-[2rem] font-bold">Checking the recording…</h1>
          <p aria-live="polite" className="text-ink-soft">
            Each rep is measured to see if it can be used. This takes a few seconds.
          </p>
        </section>
      );
    case "review":
      return (
        <Review
          firstName={firstName}
          exercise={exercise}
          patientId={patientId}
          upload={upload}
          onRetryUpload={() => send(upload.payload)}
          onRecordAgain={recordAgain}
          onApproved={() =>
            navigate(back, { state: { notice: `${exercise.name} is now unlocked for ${firstName} at home.` } })
          }
          back={back}
        />
      );
    default:
      return (
        <Intro
          firstName={firstName}
          exercise={exercise}
          back={back}
          stopped={stopped}
          onStart={() => {
            setStopped(null);
            setStep("camera");
            camera.start();
          }}
        />
      );
  }
}

const STOPPED = {
  cancelled: "Recording stopped. Nothing was saved.",
  unwell: "Stopped because the patient felt unwell. Nothing was saved. Check on them before trying again.",
  nothing: "Nothing was recorded: the standing check didn’t finish. Try again when they’re ready.",
};

function Intro({ firstName, exercise, back, stopped, onStart }) {
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);
  return (
    <section aria-labelledby="baseline-heading" className="flex max-w-3xl flex-col gap-5 text-base">
      <div>
        <Link to={back} className="font-bold text-mint">
          ← {firstName}
        </Link>
        <h1 id="baseline-heading" ref={headingRef} tabIndex={-1} className="mt-3 text-[2rem] font-bold tracking-[-0.01em] outline-none">
          Record {firstName}’s baseline: {exercise.name}
        </h1>
        <p className="mt-1 text-ink-soft">
          Until you approve a baseline, {firstName} can’t do {exercise.name.toLowerCase()} at home. Their home sessions
          are compared with it.
        </p>
      </div>
      {stopped && (
        <p role="status" className="flex items-start gap-2 rounded-control border-2 border-ink p-3 font-bold">
          <AlertIcon className="size-6 shrink-0" />
          {STOPPED[stopped]}
        </p>
      )}
      <ol className="flex list-decimal flex-col gap-2 pl-6">
        <li>Put this computer on a table with the camera facing a clear space and a sturdy chair.</li>
        <li>{firstName} stands 2 to 3 big steps back, beside the chair. Stay close enough to help.</li>
        <li>
          The screen guides them: it finds them, counts in from 5, checks they’re standing still for 3 seconds, then counts.
        </li>
        <li>
          Ask for {NEEDED} of their best {exercise.name.toLowerCase()}{exercise.perSide ? ` using their left ${exercise.bodyArea === "upper" ? "arm" : "leg"}` : ""}, the way you want them done at home. You’ll see each rep before
          you approve it.
        </li>
      </ol>
      <p className="text-ink-soft">
        The video stays on this computer. Only joint positions are sent, saved as {firstName}’s.
      </p>
      <SmallButton variant="primary" onClick={onStart} className="self-start">
        Start camera
      </SmallButton>
    </section>
  );
}

function Review({ firstName, exercise, patientId, upload, onRetryUpload, onRecordAgain, onApproved, back }) {
  const headingRef = useRef(null);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const noteId = useId();
  useEffect(() => headingRef.current?.focus(), []);

  if (upload.status === "failed") {
    return (
      <section role="alert" className="flex max-w-2xl flex-col gap-3 text-base">
        <h1 ref={headingRef} tabIndex={-1} className="text-[2rem] font-bold outline-none">
          The recording couldn’t be checked
        </h1>
        <p>{upload.error}</p>
        <p className="text-ink-soft">It’s still on this page, so you can try sending it again.</p>
        <div className="flex flex-wrap gap-2">
          <SmallButton variant="primary" onClick={onRetryUpload}>
            Try again
          </SmallButton>
          <SmallButton onClick={onRecordAgain}>Record again</SmallButton>
        </div>
      </section>
    );
  }

  const { summary } = upload;
  const check = summary.baselineCheck;
  const reps = summary.reps ?? [];
  const calibrationFailed = summary.calibration?.calibration_status && summary.calibration.calibration_status !== "ok";

  async function approve() {
    setSaving(true);
    setError("");
    try {
      await approveBaseline(patientId, { exerciseId: exercise.id, sessionId: summary.session_id, note: note.trim() || undefined });
      onApproved();
    } catch (err) {
      setError(err.message || "Couldn’t save that. Try again.");
      setSaving(false);
    }
  }

  return (
    <section aria-labelledby="review-heading" className="flex max-w-4xl flex-col gap-5 text-base">
      <div>
        <Link to={back} className="font-bold text-mint">
          ← {firstName}
        </Link>
        <h1 id="review-heading" ref={headingRef} tabIndex={-1} className="mt-3 text-[2rem] font-bold tracking-[-0.01em] outline-none">
          {check.ok ? "Use this as the baseline?" : "Not enough usable reps"}
        </h1>
        <p className="mt-2 flex items-center gap-2 font-bold">
          {check.ok ? <CheckIcon className="size-6 shrink-0 text-mint" /> : <AlertIcon className="size-6 shrink-0" />}
          {check.usableReps} usable of {check.needed} needed
        </p>
        {!check.ok && calibrationFailed && (
          <p className="mt-1" role="alert">
            The standing camera check failed{summary.calibration.calibration_status === "not_still"
              ? " because the tracked joint positions were not stable enough" : ""}.
            These reps cannot be used as a baseline. Record again and hold still during the initial standing check.
          </p>
        )}
        {!check.ok && !calibrationFailed && (
          <p className="mt-1">
            A baseline needs {check.needed} reps the system could measure. Record again, and make sure {firstName}’s whole
            body stays in view.
          </p>
        )}
      </div>

      {reps.length > 0 && (
        <table className="w-full max-w-3xl border-collapse text-left">
          <caption className="mb-2 text-left font-bold">Each rep, as measured</caption>
          <thead>
            <tr className="border-b-2 border-ink">
              <th scope="col" className="px-3 py-2">Rep</th>
              <th scope="col" className="px-3 py-2">Time</th>
              <th scope="col" className="px-3 py-2">Knee bend</th>
              <th scope="col" className="px-3 py-2">Forward lean</th>
              <th scope="col" className="px-3 py-2">Usable?</th>
            </tr>
          </thead>
          <tbody>
            {reps.map((rep) => (
              <tr key={rep.rep_index} className="border-b border-ink/15">
                <td className="tabular px-3 py-2">{rep.rep_index + 1}</td>
                <td className="tabular px-3 py-2">{measure(rep.rep_duration_ms, (v) => `${(v / 1000).toFixed(1)} s`)}</td>
                <td className="tabular px-3 py-2">{measure(rep.knee_rom_deg, (v) => `${Math.round(v)}°`)}</td>
                <td className="tabular px-3 py-2">{measure(rep.trunk_lean_max_deg, (v) => `${Math.round(v)}°`)}</td>
                <td className="px-3 py-2">
                  {calibrationFailed ? "No: standing camera check failed" : rep.is_usable ? "Yes" : `No: ${EXCLUSIONS[rep.exclusion_reason] ?? rep.exclusion_reason ?? "not measurable"}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {check.ok && (
        <div className="flex max-w-xl flex-col gap-2">
          <p>
            Approve only if these were done the way you want {firstName} to do them at home. Their home sessions are
            compared with this.
          </p>
          <label htmlFor={noteId} className="font-bold">
            Note (optional)
          </label>
          <input
            id={noteId}
            value={note}
            maxLength={1000}
            onChange={(event) => setNote(event.target.value)}
            className="min-h-11 rounded-control border-2 border-ink px-3"
          />
        </div>
      )}
      {error && (
        <p role="alert" className="font-bold">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {check.ok && (
          <SmallButton variant="primary" onClick={approve} disabled={saving}>
            {saving ? "Saving…" : "Use as baseline"}
          </SmallButton>
        )}
        <SmallButton variant={check.ok ? "secondary" : "primary"} onClick={onRecordAgain} disabled={saving}>
          Record again
        </SmallButton>
      </div>
    </section>
  );
}

const measure = (value, format) => (Number.isFinite(value) ? format(value) : "—");
