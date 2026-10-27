import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { getExercise } from "../data/exercises.js";
import Button from "../components/Button.jsx";
import Pictogram from "../components/Pictogram.jsx";
import SafetyCheck from "../components/session/SafetyCheck.jsx";

// A session is a fixed sequence of steps. Each step is its own component; this page only
// decides which one is showing. Steps still to build: camera setup, count-in and calibration,
// exercise view, upload and summary.
const STEPS = ["Safety check", "Camera setup", "Exercise", "Summary"];
const stepLabel = (name) => `Step ${STEPS.indexOf(name) + 1} of ${STEPS.length}`;

export default function Session() {
  const { exerciseId } = useParams();
  const exercise = getExercise(exerciseId);
  const [step, setStep] = useState("safety");

  if (!exercise) return <UnknownExercise />;

  if (step === "safety") {
    return <SafetyCheck exercise={exercise} stepLabel={stepLabel("Safety check")} onReady={() => setStep("camera")} />;
  }
  return <NotBuiltYet exercise={exercise} onBack={() => setStep("safety")} />;
}

/** Moves focus to a step's heading when it appears, so screen readers hear the new step. */
function useFocusOnMount() {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  return ref;
}

// Placeholder for step 2 until camera setup is built.
function NotBuiltYet({ exercise, onBack }) {
  const heading = useFocusOnMount();
  return (
    <section className="max-w-2xl">
      <Pictogram name={exercise.pictogram} className="size-20 text-mint" />
      <h1 ref={heading} tabIndex={-1} className="mt-6 text-display font-bold tracking-[-0.02em] outline-none">
        Camera setup
      </h1>
      <p className="mt-2 text-lead text-ink-soft">
        {exercise.name} · {stepLabel("Camera setup")}
      </p>
      <p className="mt-4 text-body text-ink-soft">This step is being built.</p>
      <Button variant="secondary" className="mt-10" onClick={onBack}>
        Back to safety check
      </Button>
    </section>
  );
}

function UnknownExercise() {
  return (
    <section role="alert" className="max-w-2xl">
      <h1 className="text-display font-bold tracking-[-0.02em]">We could not find that exercise</h1>
      <p className="mt-3 text-lead text-ink-soft">Go back to Today and choose your next exercise.</p>
      <Button to="/" variant="secondary" className="mt-8">
        Back to Today
      </Button>
    </section>
  );
}
