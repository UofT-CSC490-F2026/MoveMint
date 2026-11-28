import { useEffect, useRef, useState } from "react";
import { uploadReferenceSession } from "../../api/index.js";
import Button from "../Button.jsx";
import CameraSetup from "./CameraSetup.jsx";
import LiveSession from "./LiveSession.jsx";
import SafetyCheck from "./SafetyCheck.jsx";

/** Optional reference capture before the exercise; these reps never enter its result. */
export default function ReferenceSetup({ exercise, camera, onDone, onUnwell }) {
  const [step, setStep] = useState("prompt");
  const [attempt, setAttempt] = useState(0);
  const [payload, setPayload] = useState(null);
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState("");
  const heading = useRef(null);
  useEffect(() => { heading.current?.focus(); }, [step]);
  const { stop } = camera;
  useEffect(() => () => stop(), [stop]);

  async function send(recording) {
    setPayload(recording);
    setError("");
    setStep("checking");
    try {
      setSummary(await uploadReferenceSession(recording));
      setStep("review");
    } catch (failure) {
      setError(failure.message || "The recording could not be checked. Please try again.");
      setStep("review");
    }
  }

  const cancel = () => { stop(); setStep("prompt"); };
  if (step === "safety") return <SafetyCheck exercise={exercise} stepLabel="Before recording your baseline"
    onReady={() => setStep("camera")} />;
  if (step === "camera") return <CameraSetup exercise={exercise} camera={camera}
    stepLabel="Baseline: camera setup" onReady={() => setStep("record")}
    onBack={cancel} onManual={cancel} leaveLabel="Go back" />;
  if (step === "record") return <LiveSession key={attempt} exercise={exercise} camera={camera}
    target={{ reps: 3 }} stepLabel="Baseline: record 3 reference repetitions" leaveLabel="Go back"
    onBack={() => { stop(); setStep("camera"); }} onManual={cancel} onUnwell={onUnwell}
    onFinish={(finished) => {
      stop();
      if (finished.recording?.payload) void send(finished.recording.payload);
      else { setError("The standing camera check did not finish. You can record again or continue."); setStep("review"); }
    }} />;
  if (step === "checking") return (
    <section className="flex max-w-3xl flex-col gap-4" aria-busy="true">
      <h1 ref={heading} tabIndex={-1} className="text-display font-bold outline-none">Checking your baseline</h1>
      <p role="status" className="text-lead">We are checking which repetitions can be used as references.</p>
    </section>
  );
  if (step === "review") {
    const ready = summary?.baselineCheck?.ok === true;
    return (
      <section className="flex max-w-3xl flex-col gap-5">
        <h1 ref={heading} tabIndex={-1} className="text-display font-bold outline-none">
          {ready ? "Your baseline is ready" : "Your baseline needs another try"}
        </h1>
        {error ? <p role="alert" className="text-lead">{error}</p> : (
          <p className="text-lead">{summary?.baselineCheck?.usableReps ?? 0} usable reference repetitions recorded. We need 3.</p>
        )}
        {ready && <p className="text-lead">These references will be used when checking your exercise. They do not count toward your set.</p>}
        <div className="flex flex-wrap gap-4">
          {ready && <Button size="hero" onClick={() => onDone(summary.session_id)}>Start my exercise</Button>}
          {error && payload && <Button onClick={() => void send(payload)}>Try upload again</Button>}
          <Button variant="secondary" onClick={() => {
            setSummary(null); setError(""); setAttempt((value) => value + 1); setStep("safety");
          }}>Record again</Button>
          <Button variant="secondary" onClick={() => onDone(null)}>Continue without recording</Button>
        </div>
      </section>
    );
  }
  return (
    <section className="flex max-w-3xl flex-col gap-5">
      <h1 ref={heading} tabIndex={-1} className="text-display font-bold outline-none">Record baseline reps now?</h1>
      <p className="text-lead">Before {exercise.name.toLowerCase()}, you can record 3 reference repetitions to help us compare your movement.</p>
      <p className="text-lead text-ink-soft">This is optional. These repetitions do not count toward your exercise set. If you skip, we will use an existing baseline when available, or geometric checks.</p>
      <div className="flex flex-wrap gap-4">
        <Button size="hero" onClick={() => setStep("safety")}>Record 3 baseline reps</Button>
        <Button variant="secondary" onClick={() => onDone(null)}>Continue without recording</Button>
      </div>
    </section>
  );
}
