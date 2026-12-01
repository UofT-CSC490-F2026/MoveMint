import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, getEmergencyContact, getToday, prepareCoaching, reportFall, reportUnwell, saveExerciseResult, uploadSession } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import { contactChannel } from "@/lib/contactChannel.js";
import { queueUpload, shouldRetry } from "@/lib/session/pendingUploads.js";
import { getExercise } from "@/data/exercises.js";
import { canTrackLive } from "@/lib/session/liveSession.js";
import { combineParts, restBefore, sessionParts } from "@/lib/prescription.js";
import { LockIcon } from "@/components/ui/Icons.jsx";
import { useCamera } from "@/hooks/useCamera.js";
import Button from "@/components/ui/Button.jsx";
import CameraSetup from "@/components/session/CameraSetup.jsx";
import LiveSession from "@/components/session/LiveSession.jsx";
import RestBetweenSets from "@/components/session/RestBetweenSets.jsx";
import SafetyCheck from "@/components/session/SafetyCheck.jsx";
import Summary, { didAny } from "@/components/session/Summary.jsx";
import TapToCount from "@/components/session/TapToCount.jsx";
import Unwell from "@/components/session/Unwell.jsx";
import { preloadSpeech, speak, stopSpeaking } from "@/lib/speech/speech.js";
import { primeMicrophone } from "@/lib/speech/voiceAnswer.js";
import { sessionLines } from "@/lib/speech/spokenLines.js";

// A session is a fixed sequence of steps. Each step is its own component; this page decides
// which one is showing, owns the camera (so it stays on from setup to the end), and saves the result.
// Camera sessions: camera setup, then LiveSession (count-in, calibration, live count). When it ends, the
// joint positions upload in the background while the patient answers "How did that feel?"; the result is
// then saved with the session summary (each rep and message) and linked to the upload. If the upload
// fails, the result is saved anyway and the upload is tried again later (lib/session/pendingUploads.js).
//
// The exercise goes through its parts in order: each set, and within a set each side (lib/prescription.js
// sessionParts), with a rest between sets that ends when they say they're ready. On camera, each set is
// its own recording, uploaded with set_index and side. The result is saved set by set.
const UPLOAD_WAIT_MS = 15000; // how long Save waits for the upload before saving without it

const STEPS = {
  live: ["Safety check", "Camera setup", "Exercise", "Summary"],
  manual: ["Safety check", "Exercise", "Summary"],
};

const SIDE_NAMES = { left: "Left side", right: "Right side" };

/** "Set 1 of 2 · Left side"; empty for a single set on no particular side. */
function partLabel(parts, index) {
  const part = parts[index];
  const sets = parts.at(-1).set;
  return [sets > 1 && `Set ${part.set} of ${sets}`, part.side && SIDE_NAMES[part.side]].filter(Boolean).join(" · ");
}

/** What comes after this part: "Finish", "Next: set 2" or "Next: right side". */
function nextLabel(parts, index) {
  const next = parts[index + 1];
  if (!next) return "Finish";
  if (next.set !== parts[index].set) return `Next: set ${next.set}`;
  return `Next: ${next.side} side`;
}

/** Which of today's stops this session is for: the first one for this exercise not done yet. */
function findStop(plan, exerciseId) {
  const open = plan.findIndex((item) => item.exerciseId === exerciseId && item.status !== "done");
  return open >= 0 ? open : plan.findIndex((item) => item.exerciseId === exerciseId);
}

export default function Session() {
  const { exerciseId } = useParams();
  const navigate = useNavigate();
  const exercise = getExercise(exerciseId);
  // Camera setup is kept in the address (?step=camera), so leaving for the Help page and pressing Back there
  // returns to "Next, your camera" instead of the safety check. Later steps aren't: they can't be picked up again.
  const [searchParams, setSearchParams] = useSearchParams();
  const [step, setStep] = useState(() =>
    searchParams.get("step") === "camera" && exercise?.tracking === "live" ? "camera" : "safety",
  );
  // "live" uses the camera; "manual" is tap-to-count (no pose model yet, or the camera can't be used).
  const [mode, setMode] = useState(exercise?.tracking === "live" ? "live" : "manual");
  const [stop, setStop] = useState(null); // { index, id, item } in today's plan
  const [unwellAnswer, setUnwellAnswer] = useState(null); // null while saving, then the answer or { failed }
  const [notifyFallContact, setNotifyFallContact] = useState(false);
  // How the emergency contact would be told of a possible fall ("email" or "text"), or null: not offered.
  const [fallContactBy, setFallContactBy] = useState(null);
  const smsEnabled = Boolean(useAuth().user?.smsEnabled);
  const [fallReport, setFallReport] = useState(null);
  const [result, setResult] = useState(null);
  const [partIndex, setPartIndex] = useState(0);
  const done = useRef([]); // each finished part: { set, side, reps, seconds, startedAt, endedAt }
  const safetyPassed = useRef(false);
  const camera = useCamera();
  const { stop: stopCamera } = camera;
  // Each set's recording and its background upload (resolves to { sessionId } or { error }).
  const recordings = useRef([]);

  useEffect(() => {
    let current = true;
    getToday()
      .then((today) => {
        const index = findStop(today.plan, exerciseId);
        if (current && index >= 0) {
          setStop({ index, id: today.plan[index].id ?? null, item: today.plan[index] });
          if (!canTrackLive(exerciseId, today.plan[index].position)) {
            stopCamera();
            setMode("manual");
            setStep((s) => s === "camera" ? (safetyPassed.current ? "exercise" : "safety") : s);
          }
          // Opened directly (a bookmark, the back button) before it was introduced in clinic.
          if (today.plan[index].status === "locked") setStep((s) => (s === "safety" || s === "camera" ? "locked" : s));
          else if (canTrackLive(exerciseId, today.plan[index].position)) {
            void prepareCoaching(exerciseId).catch(() => {}); // the live request still reports any failure
          }
        }
      })
      .catch(() => {}); // the registry's default target is used instead
    return () => {
      current = false;
    };
  }, [exerciseId, stopCamera]);

  useEffect(() => {
    let current = true;
    getEmergencyContact()
      .then((contact) => current && setFallContactBy(contactChannel(contact, smsEnabled)))
      .catch(() => {}); // not offered: the care team is still told
    return () => {
      current = false;
    };
  }, [smsEnabled]);

  const resumable = step === "camera" && partIndex === 0 && mode === "live";
  useEffect(() => {
    if (resumable === (searchParams.get("step") === "camera")) return;
    // Only touch "step": other params (such as ?debugFall=1) must survive.
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (resumable) next.set("step", "camera");
      else next.delete("step");
      return next;
    }, { replace: true });
  }, [resumable, searchParams, setSearchParams]);

  const parts = useMemo(() => (exercise ? sessionParts(exercise, stop?.item) : []), [exercise, stop]);

  // Fetch the natural voice for what this session will say while they read the safety check, so
  // counts and cues play on time (lib/speech/speech.js). The "I feel unwell" message comes first.
  useEffect(() => {
    if (!exercise) return;
    const target = stop?.item?.target ?? exercise.defaultTarget;
    const sides = [...new Set(parts.map((p) => p.side ?? null))];
    preloadSpeech(sessionLines(exercise, target, { sides: sides.length ? sides : [null], live: mode === "live" }));
  }, [exercise, stop, parts, mode]);

  if (!exercise) return <UnknownExercise />;

  const target = stop?.item?.target ?? exercise.defaultTarget;
  const part = parts[Math.min(partIndex, parts.length - 1)];
  const partProps = {
    part,
    partLabel: partLabel(parts, partIndex),
    nextLabel: nextLabel(parts, partIndex),
    isLast: partIndex === parts.length - 1,
  };

  /** Everything done so far as one result (set by set, and each side's total). */
  const resultSoFar = (finishedMode, stoppedEarly) => {
    const all = done.current;
    const now = new Date().toISOString();
    return {
      exerciseId: exercise.id,
      kind: exercise.kind,
      mode: finishedMode,
      target,
      ...combineParts(all.length ? all : [{ ...part, reps: 0, seconds: 0 }]),
      stoppedEarly,
      startedAt: all[0]?.startedAt ?? now,
      endedAt: all.at(-1)?.endedAt ?? now,
      setsPlanned: parts.at(-1).set, // for the summary only
    };
  };

  /** A part is done: go on to the next (resting first between sets), or to the summary. */
  const partFinished = (partResult, stoppedEarly, finishedMode) => {
    done.current = [...done.current, { set: part.set, side: part.side, reps: partResult.reps ?? 0,
      seconds: partResult.seconds ?? 0, startedAt: partResult.startedAt, endedAt: partResult.endedAt }];
    const nextIndex = partIndex + 1;
    if (stoppedEarly || nextIndex >= parts.length) {
      camera.stop(); // the camera turns off as soon as the exercise ends
      setResult(resultSoFar(finishedMode, stoppedEarly));
      setStep("summary");
      return;
    }
    setPartIndex(nextIndex);
    if (restBefore(parts, nextIndex, stop?.item) > 0) setStep("rest");
    else setStep(finishedMode === "live" ? "countin" : "exercise");
  };

  /** "I feel unwell" in the middle: what was done, including the part they were on. */
  const unwellDuring = (current) => {
    const all = current ? [...done.current, { set: part.set, side: part.side, reps: current.reps ?? 0,
      seconds: current.seconds ?? 0 }] : done.current;
    reportAndShowUnwell({ exerciseId: exercise.id, sides: combineParts(all).sides });
  };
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

  // On camera, back to finding their spot first: after resting (maybe sitting, maybe at the computer) the
  // next set counts in only once they are seen in place again.
  const resumeAfterRest = () => setStep(mode === "live" ? "camera" : "exercise");

  // Back goes one step earlier: camera setup → safety check, and from the first part of the exercise
  // (before anything is counted) → camera setup or the safety check. The camera turns off on the way, so
  // camera setup starts again from its explanation rather than moving on by itself.
  const backToSafety = () => {
    camera.stop();
    setStep("safety");
  };
  const backToCamera = () => {
    camera.stop();
    setStep("camera");
  };
  const firstPart = partIndex === 0;

  switch (step) {
    case "locked":
      return <NotIntroduced exercise={exercise} />;
    case "safety":
      return (
        <SafetyCheck
          fallMonitoring={mode === "live"}
          notifyFallContact={notifyFallContact && Boolean(fallContactBy)}
          onNotifyFallContact={setNotifyFallContact}
          fallContactBy={fallContactBy}
          exercise={exercise}
          stepLabel={stepLabel("Safety check")}
          onReady={() => {
            safetyPassed.current = true;
            // Ask for the microphone now, from this button press, so a fall check-in can hear "I'm okay"
            // without a permission prompt appearing while someone may be on the floor.
            if (mode === "live") void primeMicrophone();
            setStep(mode === "live" ? "camera" : "exercise");
          }}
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
          onBack={firstPart ? backToSafety : undefined}
        />
      );
    case "countin":
      return (
        <LiveSession
          key={partIndex}
          side={part.side}
          coaching
          notifyFallContact={notifyFallContact && Boolean(fallContactBy)}
          fallContactBy={fallContactBy}
          onFall={(incident) => {
            camera.stop();
            const report = { ...incident, exerciseId: exercise.id, planItemId: stop?.id ?? undefined };
            setFallReport(report);
            setUnwellAnswer(null);
            setStep("fall");
            reportFall(report).then(setUnwellAnswer).catch(() => setUnwellAnswer({ failed: true }));
          }}
          exercise={exercise}
          target={target}
          stepLabel={[partProps.partLabel, stepLabel("Exercise")].filter(Boolean).join(" · ")}
          camera={camera}
          onFinish={(finished) => {
            // Each set is its own recording, uploaded in the background with which set and side it is.
            const recorded = finished.recording?.payload;
            const payload = recorded ? { ...recorded, set_index: part.set, side: part.side } : null;
            recordings.current.push({
              recording: { ...finished.recording, payload },
              upload: payload
                ? uploadSession(payload).then((answer) => ({ sessionId: answer.session_id }), (error) => ({ error }))
                : null,
            });
            partFinished({ reps: finished.sides[0]?.reps ?? 0, seconds: 0, startedAt: finished.startedAt,
              endedAt: finished.endedAt }, finished.stoppedEarly, "live");
          }}
          onUnwell={(soFar) => unwellDuring({ reps: soFar?.sides?.[0]?.reps ?? 0, seconds: 0 })}
          onManual={switchToManual}
          onBack={firstPart ? backToCamera : undefined}
        />
      );
    case "exercise":
      return (
        <TapToCount
          key={partIndex}
          exercise={exercise}
          target={target}
          {...partProps}
          stepLabel={stepLabel("Exercise")}
          onFinish={(finished, stoppedEarly) => partFinished(finished, stoppedEarly, "manual")}
          onUnwell={unwellDuring}
          onBack={firstPart ? backToSafety : undefined}
        />
      );
    case "rest":
      return (
        <RestBetweenSets
          exercise={exercise}
          seconds={restBefore(parts, partIndex, stop?.item)}
          nextLabel={partLabel(parts, partIndex)}
          subtitle={`Rest before set ${part.set} · ${stepLabel("Exercise")}`}
          camera={mode === "live" ? camera : null}
          onReady={resumeAfterRest}
          onStop={() => {
            camera.stop();
            setResult(resultSoFar(mode, true));
            setStep("summary");
          }}
          onUnwell={() => unwellDuring(null)}
        />
      );
    case "fall":
      return <FallReport answer={unwellAnswer} notifyContact={notifyFallContact && Boolean(fallContactBy)} onRetry={() => {
        setUnwellAnswer(null);
        reportFall(fallReport).then(setUnwellAnswer).catch(() => setUnwellAnswer({ failed: true }));
      }} />;
    case "summary":
      return (
        <Summary
          exercise={exercise}
          result={result}
          stepLabel={stepLabel("Summary")}
          onLeave={() => navigate("/")}
          onTryAgain={() => {
            done.current = [];
            recordings.current = [];
            setResult(null);
            setPartIndex(0);
            setStep(mode === "live" ? "camera" : "exercise"); // the safety check was just done
          }}
          onUnwell={() => reportAndShowUnwell({ exerciseId: exercise.id, sides: result.sides })}
          onSave={async (feeling, final = result) => {
            const index = stop?.index ?? null;
            if (didAny(final)) {
              // The landmarks go to /api/sessions (uploaded above), never inside the result.
              const { setsPlanned, ...saved } = final;
              const linked = await sessionLinks(recordings.current);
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

function FallReport({ answer, notifyContact, onRetry }) {
  const heading = useRef(null);
  useEffect(() => {
    heading.current?.focus();
    speak("Your exercise has stopped. If you are hurt or need urgent help, call 911. MoveMint does not call emergency services.", { urgent: true });
    return stopSpeaking;
  }, []);
  return <section className="flex max-w-4xl flex-col gap-6" aria-labelledby="fall-report-heading">
    <h1 id="fall-report-heading" ref={heading} tabIndex={-1} className="text-display font-bold outline-none">Your exercise has stopped</h1>
    <p role="alert" className="text-lead">If you are hurt or need urgent help, call 911. MoveMint does not call emergency services.</p>
    <p role="status" className="text-lead">{answer === null ? "Saving the possible fall report…" : answer.failed
      ? "We could not save the report. Please contact someone you trust."
      : "The possible fall report is saved for your care team."}</p>
    {answer?.alerts?.map((alert) => <p key={alert.to} className="text-lead">
      {alert.to === "clinician" ? "Care team email" : `Emergency contact ${alert.channel === "sms" ? "text" : "email"}`}: {alert.status === "sent"
        ? "sent to the messaging service; delivery is not confirmed."
        : "not sent yet. Please contact someone you trust directly."}
    </p>)}
    {answer && !answer.failed && notifyContact && !answer.alerts?.some((a) => a.to === "emergency_contact") &&
      <p className="text-lead">No message was sent to your emergency contact. Please call someone you trust directly.</p>}
    {answer?.failed && <Button onClick={onRetry}>Try saving again</Button>}
    <Button to="/help" size="hero">Help and contacts</Button>
    <Button to="/" variant="secondary">Back to Today</Button>
  </section>;
}

/** The upload's outcome, or { error: timeout } after UPLOAD_WAIT_MS. The timer is cleared either way. */
function waitForUpload(upload) {
  let timer;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => resolve({ error: new Error("timeout") }), UPLOAD_WAIT_MS);
  });
  return Promise.race([upload, timeout]).finally(() => clearTimeout(timer));
}

/**
 * What a camera result carries about its recordings: the first set's summary, its recording's id, and
 * its uploaded session's id once the upload has gone through (every set's recording is uploaded, with
 * its set_index and side). A failed or slow upload is queued to try
 * again; the server links the first one to this result by recordingId when it arrives.
 */
async function sessionLinks(recordings) {
  const outcomes = await Promise.all(recordings.map(({ recording, upload }) =>
    recording?.payload && upload ? waitForUpload(upload) : Promise.resolve(null)));
  outcomes.forEach((outcome, index) => {
    const payload = recordings[index].recording?.payload;
    if (outcome && !outcome.sessionId && shouldRetry(outcome.error)) queueUpload(payload);
  });
  const first = recordings.findIndex(({ recording }) => recording);
  if (first < 0) return {};
  const { payload, summary } = recordings[first].recording;
  const link = { liveSummary: summary ?? undefined, recordingId: payload?.session_id };
  return outcomes[first]?.sessionId ? { ...link, sessionId: outcomes[first].sessionId } : link;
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
