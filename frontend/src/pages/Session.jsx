import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { getToday, reportUnwell, saveExerciseResult } from "../api/index.js";
import { getExercise } from "../data/exercises.js";
import { useCamera } from "../lib/useCamera.js";
import Button from "../components/Button.jsx";
import CameraView from "../components/session/CameraView.jsx";
import CameraSetup from "../components/session/CameraSetup.jsx";
import LiveSession from "../components/session/LiveSession.jsx";
import SafetyCheck from "../components/session/SafetyCheck.jsx";
import Summary, { didAny } from "../components/session/Summary.jsx";
import TapToCount from "../components/session/TapToCount.jsx";
import Unwell from "../components/session/Unwell.jsx";

// A session is a fixed sequence of steps. Each step is its own component; this page decides
// which one is showing, owns the camera (so it stays on from setup to the end), and saves the result.
// Camera sessions: camera setup, then LiveSession (count-in, calibration, live count). Still to build:
// uploading the recording and showing the server's results (build step 6).
const STEPS = {
  live: ["Safety check", "Camera setup", "Exercise", "Summary"],
  manual: ["Safety check", "Exercise", "Summary"],
};

/** Which of today's stops this session is for: the first one for this exercise not done yet. */
function findStop(plan, exerciseId) {
  const open = plan.findIndex((item) => item.exerciseId === exerciseId && item.status !== "done");
  return open >= 0 ? open : plan.findIndex((item) => item.exerciseId === exerciseId);
}

export default function Session() {
  const { exerciseId } = useParams();
  const navigate = useNavigate();
  const exercise = getExercise(exerciseId);
  const [step, setStep] = useState("safety");
  // "live" uses the camera; "manual" is tap-to-count (no pose model yet, or the camera can't be used).
  const [mode, setMode] = useState(exercise?.tracking === "live" ? "live" : "manual");
  const [stop, setStop] = useState(null); // { index, id, target } in today's plan
  const [unwellAnswer, setUnwellAnswer] = useState(null); // null while saving, then the answer or { failed }
  const [result, setResult] = useState(null);
  const camera = useCamera();

  useEffect(() => {
    let current = true;
    getToday()
      .then((today) => {
        const index = findStop(today.plan, exerciseId);
        if (current && index >= 0) {
          setStop({ index, id: today.plan[index].id ?? null, target: today.plan[index].target });
        }
      })
      .catch(() => {}); // the registry's default target is used instead
    return () => {
      current = false;
    };
  }, [exerciseId]);

  if (!exercise) return <UnknownExercise />;

  const target = stop?.target ?? exercise.defaultTarget;
  const steps = STEPS[mode];
  const stepLabel = (name) => `Step ${steps.indexOf(name) + 1} of ${steps.length}`;

  const reportAndShowUnwell = (soFar) => {
    camera.stop();
    reportUnwell({ ...soFar, planIndex: stop?.index ?? null, planItemId: stop?.id ?? undefined })
      .then(setUnwellAnswer)
      .catch(() => setUnwellAnswer({ failed: true }));
    setStep("unwell");
  };

  const switchToManual = () => {
    camera.stop();
    setMode("manual");
    setStep("exercise");
  };

  switch (step) {
    case "safety":
      return (
        <SafetyCheck
          exercise={exercise}
          stepLabel={stepLabel("Safety check")}
          onReady={() => setStep(mode === "live" ? "camera" : "exercise")}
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
        <LiveSession
          exercise={exercise}
          target={target}
          stepLabel={stepLabel("Exercise")}
          camera={camera}
          onFinish={(finished) => {
            camera.stop(); // the camera turns off as soon as the exercise ends
            setResult(finished);
            setStep("summary");
          }}
          onUnwell={reportAndShowUnwell}
          onManual={switchToManual}
        />
      );
    case "exercise":
      return (
        <TapToCount
          exercise={exercise}
          target={target}
          stepLabel={stepLabel("Exercise")}
          onFinish={(finished) => {
            setResult(finished);
            setStep("summary");
          }}
          onUnwell={reportAndShowUnwell}
        />
      );
    case "summary":
      return (
        <Summary
          exercise={exercise}
          result={result}
          stepLabel={stepLabel("Summary")}
          onLeave={() => navigate("/")}
          onSave={async (feeling) => {
            const index = stop?.index ?? null;
            if (didAny(result)) {
              // The landmark recording is uploaded separately (build step 6), never inside the result.
              const { recording, ...saved } = result; // eslint-disable-line no-unused-vars
              await saveExerciseResult({ ...saved, planIndex: index, planItemId: stop?.id ?? undefined, feeling });
            }
            navigate("/", { state: { justCompleted: index } });
          }}
        />
      );
    default:
      return <Unwell answer={unwellAnswer} />;
  }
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
