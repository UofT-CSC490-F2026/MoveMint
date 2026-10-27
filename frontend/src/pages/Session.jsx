import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { getExercise } from "../data/exercises.js";
import { useCamera } from "../lib/useCamera.js";
import Button from "../components/Button.jsx";
import Pictogram from "../components/Pictogram.jsx";
import CameraView from "../components/session/CameraView.jsx";
import CameraSetup from "../components/session/CameraSetup.jsx";
import SafetyCheck from "../components/session/SafetyCheck.jsx";

// A session is a fixed sequence of steps. Each step is its own component; this page decides
// which one is showing and owns the camera, so it stays on from setup to the end.
// Still to build: count-in and calibration, the exercise view, upload and summary, tap-to-count.
const LIVE_STEPS = ["Safety check", "Camera setup", "Exercise", "Summary"];
const MANUAL_STEPS = ["Safety check", "Exercise", "Summary"];

export default function Session() {
  const { exerciseId } = useParams();
  const exercise = getExercise(exerciseId);
  const [step, setStep] = useState("safety");
  const camera = useCamera();

  if (!exercise) return <UnknownExercise />;

  // Exercises without a pose model skip the camera and go straight to tap-to-count.
  const live = exercise.tracking === "live" && step !== "manual";
  const steps = live ? LIVE_STEPS : MANUAL_STEPS;
  const stepLabel = (name) => `Step ${steps.indexOf(name) + 1} of ${steps.length}`;

  const switchToManual = () => {
    camera.stop();
    setStep("manual");
  };

  switch (step) {
    case "safety":
      return (
        <SafetyCheck
          exercise={exercise}
          stepLabel={stepLabel("Safety check")}
          onReady={() => setStep(exercise.tracking === "live" ? "camera" : "manual")}
        />
      );
    case "camera":
      return (
        <CameraSetup
          exercise={exercise}
          stepLabel={stepLabel("Camera setup")}
          camera={camera}
          onReady={() => setStep("countin")}
          onManual={switchToManual}
        />
      );
    case "countin":
      return (
        <NotBuiltYet
          exercise={exercise}
          title="Get ready"
          stepLabel={stepLabel("Exercise")}
          camera={camera}
          backLabel="Back to camera setup"
          onBack={() => setStep("camera")}
        />
      );
    default:
      return (
        <NotBuiltYet
          exercise={exercise}
          title="Tap to count"
          stepLabel={stepLabel("Exercise")}
          backLabel="Back to safety check"
          onBack={() => setStep("safety")}
        />
      );
  }
}

/** Moves focus to a step's heading when it appears, so screen readers hear the new step. */
function useFocusOnMount() {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  return ref;
}

// Placeholder for steps still to build.
function NotBuiltYet({ exercise, title, stepLabel, camera, backLabel, onBack }) {
  const heading = useFocusOnMount();
  const showCamera = camera?.status === "ready";
  return (
    <section className="flex max-w-3xl flex-col gap-6">
      {showCamera ? (
        <CameraView camera={camera} className="w-full max-w-xl" />
      ) : (
        <Pictogram name={exercise.pictogram} className="size-20 text-mint" />
      )}
      <div>
        <h1 ref={heading} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          {title}
        </h1>
        <p className="mt-2 text-lead text-ink-soft">
          {exercise.name} · {stepLabel}
        </p>
        <p className="mt-4 text-body text-ink-soft">This step is being built.</p>
      </div>
      <Button variant="secondary" className="self-start" onClick={onBack}>
        {backLabel}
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
