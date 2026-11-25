import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError, getToday, reportUnwell, saveExerciseResult, uploadSession } from "../api/index.js";
import { queueUpload, shouldRetry } from "../lib/pendingUploads.js";
import { getExercise } from "../data/exercises.js";
import { LockIcon } from "../components/Icons.jsx";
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
// Camera sessions: camera setup, then LiveSession (count-in, calibration, live count). When it ends, the
// joint positions upload in the background while the patient answers "How did that feel?"; the result is
// then saved with the session summary (each rep and message) and linked to the upload. If the upload
// fails, the result is saved anyway and the upload is tried again later (lib/pendingUploads.js).
const UPLOAD_WAIT_MS = 15000; // how long Save waits for the upload before saving without it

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
  const upload = useRef(null); // the background landmark upload: resolves to { sessionId } or { error }

  useEffect(() => {
    let current = true;
    getToday()
      .then((today) => {
        const index = findStop(today.plan, exerciseId);
        if (current && index >= 0) {
          setStop({ index, id: today.plan[index].id ?? null, target: today.plan[index].target });
          // Opened directly (a bookmark, the back button) before it was introduced in clinic.
          if (today.plan[index].status === "locked") setStep((s) => (s === "safety" ? "locked" : s));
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
    case "locked":
      return <NotIntroduced exercise={exercise} />;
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
            const payload = finished.recording?.payload;
            upload.current = payload
              ? uploadSession(payload).then((answer) => ({ sessionId: answer.session_id }), (error) => ({ error }))
              : null;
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
              // The landmarks go to /api/sessions (uploaded above), never inside the result.
              const { recording, ...saved } = result;
              const linked = await sessionLink(recording, upload.current);
              try {
                await saveExerciseResult({ ...saved, ...linked, planIndex: index, planItemId: stop?.id ?? undefined, feeling });
              } catch (error) {
                if (error instanceof ApiError && error.code === "needs_baseline") {
                  setStep("locked");
                  return;
                }
                throw error; // the summary offers "Try again"
              }
            }
            navigate("/", { state: { justCompleted: index } });
          }}
        />
      );
    default:
      return <Unwell answer={unwellAnswer} />;
  }
}

/**
 * What a camera result carries about its recording: the summary, the recording's id, and the uploaded
 * session's id once the upload has gone through. A failed or slow upload is queued to try again; the
 * server links it to this result by recordingId when it arrives.
 */
async function sessionLink(recording, pendingUpload) {
  if (!recording) return {};
  const { payload, summary } = recording;
  const link = { liveSummary: summary ?? undefined, recordingId: payload?.session_id };
  if (!payload || !pendingUpload) return link;
  const timeout = new Promise((resolve) => setTimeout(() => resolve({ error: new Error("timeout") }), UPLOAD_WAIT_MS));
  const outcome = await Promise.race([pendingUpload, timeout]);
  if (outcome.sessionId) return { ...link, sessionId: outcome.sessionId };
  if (shouldRetry(outcome.error)) queueUpload(payload);
  return link;
}

/** Not introduced in clinic yet, so it can't be done at home. Calm, and says what happens next. */
function NotIntroduced({ exercise }) {
  return (
    <section aria-labelledby="locked-heading" className="flex max-w-3xl flex-col gap-4">
      <LockIcon className="size-14 text-ink-soft" />
      <h1 id="locked-heading" className="text-display font-bold tracking-[-0.02em] [text-wrap:balance]">
        Your care team will show you this one first
      </h1>
      <p className="text-lead [text-wrap:pretty]">
        {exercise.name} isn’t ready to do at home yet. At your next visit, your clinician will do it with you. After
        that, it will be ready on Today.
      </p>
      <Button to="/" size="hero" className="mt-4 self-start">
        Back to Today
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
