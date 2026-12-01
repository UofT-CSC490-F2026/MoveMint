import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  ApiError,
  getEmergencyContact,
  getToday,
  prepareCoaching,
  reportFall,
  reportUnwell,
  saveExerciseResult,
  uploadSession,
} from "@/api/index.js";
import { useAuth, useHasCareTeam } from "@/auth/AuthContext.jsx";
import { contactChannel } from "@/lib/contactChannel.js";
import { queueUpload, shouldRetry } from "@/lib/session/pendingUploads.js";
import { KEYS, setItem } from "@/lib/storage.js";
import { getExercise, inPosition } from "@/data/exercises.js";
import { canTrackLive } from "@/lib/session/liveSession.js";
import { findStop, initialSession, nextLabel, partLabel, sessionReducer } from "@/lib/session/sessionFlow.js";
import { combineParts, restBefore, sessionParts } from "@/lib/prescription.js";
import { LockIcon } from "@/components/ui/Icons.jsx";
import { useCamera } from "@/hooks/useCamera.js";
import Button from "@/components/ui/Button.jsx";
import CameraSetup from "@/components/session/CameraSetup.jsx";
import HowToDoIt from "@/components/session/HowToDoIt.jsx";
import LiveSession from "@/components/session/LiveSession.jsx";
import RestBetweenSets from "@/components/session/RestBetweenSets.jsx";
import SafetyCheck from "@/components/session/SafetyCheck.jsx";
import Summary, { didAny } from "@/components/session/Summary.jsx";
import TapToCount from "@/components/session/TapToCount.jsx";
import Unwell from "@/components/session/Unwell.jsx";
import { preloadSpeech, speak, stopSpeaking } from "@/lib/speech/speech.js";
import { primeMicrophone } from "@/lib/speech/voiceAnswer.js";
import { sessionLines } from "@/lib/speech/spokenLines.js";
import { NO_EMERGENCY_SERVICES, SPOKEN_FALL_STOPPED, URGENT_HELP } from "@/copy/safety.js";
import { BACK_TO_TODAY } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

// A session is a fixed sequence of steps: safety check, How to do it, camera setup (camera sessions), the
// exercise and the summary. Each step is its own component; this page decides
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
  live: ["Safety check", "How to do it", "Camera setup", "Exercise", "Summary"],
  manual: ["Safety check", "How to do it", "Exercise", "Summary"],
};

export default function Session() {
  const { exerciseId } = useParams();
  const navigate = useNavigate();
  const registered = getExercise(exerciseId);
  // Camera setup is kept in the address (?step=camera), so leaving for the Help page and pressing Back there
  // returns to "Next, your camera" instead of the safety check. Later steps aren't: they can't be picked up again.
  const [searchParams, setSearchParams] = useSearchParams();
  // The flow (which step, what's done) is a reducer: lib/session/sessionFlow.js. This page does the side effects.
  const [flow, dispatch] = useReducer(
    sessionReducer,
    { tracking: registered?.tracking, resumeCamera: searchParams.get("step") === "camera" },
    initialSession,
  );
  const { step, mode, partIndex, result } = flow;
  const [stop, setStop] = useState(null); // { index, id, item } in today's plan
  const position = stop?.item?.position ?? null;
  // Worded for their position (e.g. seated), so the instructions on every step match their plan.
  const exercise = useMemo(() => registered && inPosition(registered, position), [registered, position]);
  const [notifyFallContact, setNotifyFallContact] = useState(false);
  // How the emergency contact would be told of a possible fall ("email" or "text"), or null: not offered.
  const [fallContactBy, setFallContactBy] = useState(null);
  const tellFallContact = notifyFallContact && Boolean(fallContactBy); // they agreed, and it can be done
  const smsEnabled = Boolean(useAuth().user?.smsEnabled);
  const camera = useCamera();
  const { stop: stopCamera } = camera;
  // Each set's recording and its background upload (resolves to { sessionId } or { error }).
  const recordings = useRef([]);

  useEffect(() => {
    let current = true;
    getToday()
      .then((today) => {
        const index = findStop(today.plan, exerciseId);
        if (!current || index < 0) return;
        const item = today.plan[index];
        const live = canTrackLive(exerciseId, item.position);
        setStop({ index, id: item.id ?? null, item });
        if (!live) stopCamera();
        // Opened directly (a bookmark, the back button) before it was introduced in clinic: locked.
        dispatch({ type: "PLAN_LOADED", canTrackLive: live, locked: item.status === "locked" });
        if (live && item.status !== "locked") void prepareCoaching(exerciseId).catch(() => {}); // the live request still reports any failure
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
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (resumable) next.set("step", "camera");
        else next.delete("step");
        return next;
      },
      { replace: true },
    );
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
  const context = { exercise, target, parts, part };
  const partProps = {
    part,
    partLabel: partLabel(parts, partIndex),
    nextLabel: nextLabel(parts, partIndex),
    isLast: partIndex === parts.length - 1,
  };
  const steps = STEPS[mode];
  const stepLabel = (name) => `Step ${steps.indexOf(name) + 1} of ${steps.length}`;
  const firstPart = partIndex === 0;
  const now = () => new Date().toISOString();

  /** A part is done: the next part (resting first between sets), or the summary with the camera off. */
  const partFinished = (partResult, stoppedEarly, finishedMode) => {
    const entry = {
      set: part.set,
      side: part.side,
      reps: partResult.reps ?? 0,
      seconds: partResult.seconds ?? 0,
      startedAt: partResult.startedAt,
      endedAt: partResult.endedAt,
    };
    const last = stoppedEarly || partIndex + 1 >= parts.length;
    if (last) camera.stop(); // the camera turns off as soon as the exercise ends
    dispatch({
      type: "PART_FINISHED",
      entry,
      stoppedEarly,
      mode: finishedMode,
      context,
      now: now(),
      restNext: !last && restBefore(parts, partIndex + 1, stop?.item) > 0,
    });
  };

  const saveUnwell = (soFar) => {
    camera.stop();
    dispatch({ type: "UNWELL" });
    reportUnwell({ ...soFar, planIndex: stop?.index ?? null, planItemId: stop?.id ?? undefined })
      .then((answer) => dispatch({ type: "UNWELL_SAVED", answer }))
      .catch(() => dispatch({ type: "UNWELL_SAVED", answer: { failed: true } }));
  };
  /** "I feel unwell" in the middle: what was done, including the part they were on. */
  const unwellDuring = (current) => {
    const all = current
      ? [...flow.done, { set: part.set, side: part.side, reps: current.reps ?? 0, seconds: current.seconds ?? 0 }]
      : flow.done;
    saveUnwell({ exerciseId: exercise.id, sides: combineParts(all).sides });
  };

  const saveFall = (report) => {
    dispatch({ type: "FALL_SAVING" });
    reportFall(report)
      .then((answer) => dispatch({ type: "FALL_SAVED", answer }))
      .catch(() => dispatch({ type: "FALL_SAVED", answer: { failed: true } }));
  };

  // Each of these turns the camera off on the way, so camera setup starts again from its explanation
  // rather than moving on by itself.
  const switchToManual = () => {
    camera.stop();
    dispatch({ type: "SWITCHED_TO_MANUAL" });
  };
  const backToSafety = () => {
    camera.stop();
    dispatch({ type: "BACK_TO_SAFETY" });
  };
  const backToHowTo = () => {
    camera.stop();
    dispatch({ type: "BACK_TO_HOWTO" });
  };
  const backToCamera = () => {
    camera.stop();
    dispatch({ type: "BACK_TO_CAMERA" });
  };

  switch (step) {
    case "locked":
      return <NotIntroduced exercise={exercise} />;
    case "safety":
      return (
        <SafetyCheck
          fallMonitoring={mode === "live"}
          notifyFallContact={tellFallContact}
          onNotifyFallContact={setNotifyFallContact}
          fallContactBy={fallContactBy}
          exercise={exercise}
          stepLabel={stepLabel("Safety check")}
          onReady={() => {
            // Ask for the microphone now, from this button press, so a fall check-in can hear "I'm okay"
            // without a permission prompt appearing while someone may be on the floor.
            if (mode === "live") void primeMicrophone();
            dispatch({ type: "SAFETY_PASSED" });
          }}
        />
      );
    case "howto":
      return (
        <HowToDoIt
          key={part.side ?? "both"}
          exercise={exercise}
          position={position}
          side={part.side}
          stepLabel={stepLabel("How to do it")}
          onReady={() => dispatch({ type: "HOWTO_DONE" })}
          onBack={firstPart ? backToSafety : undefined}
        />
      );
    case "camera":
      return (
        <CameraSetup
          exercise={exercise}
          stepLabel={stepLabel("Camera setup")}
          camera={camera}
          onReady={() => dispatch({ type: "CAMERA_READY" })}
          onManual={switchToManual}
          onBack={firstPart ? backToHowTo : undefined}
        />
      );
    case "countin":
      return (
        <LiveSession
          key={partIndex}
          side={part.side}
          coaching
          notifyFallContact={tellFallContact}
          fallContactBy={fallContactBy}
          onFall={(incident) => {
            camera.stop();
            const report = { ...incident, exerciseId: exercise.id, planItemId: stop?.id ?? undefined };
            dispatch({ type: "FALL_DETECTED", report });
            saveFall(report);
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
                ? uploadSession(payload).then(
                    (answer) => ({ sessionId: answer.session_id }),
                    (error) => ({ error }),
                  )
                : null,
            });
            partFinished(
              {
                reps: finished.sides[0]?.reps ?? 0,
                seconds: 0,
                startedAt: finished.startedAt,
                endedAt: finished.endedAt,
              },
              finished.stoppedEarly,
              "live",
            );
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
          onBack={firstPart ? backToHowTo : undefined}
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
          onReady={() => dispatch({ type: "REST_DONE" })}
          onStop={() => {
            camera.stop();
            dispatch({ type: "STOPPED_DURING_REST", context, now: now() });
          }}
          onUnwell={() => unwellDuring(null)}
        />
      );
    case "fall":
      return (
        <FallReport
          answer={flow.fall.answer}
          notifyContact={tellFallContact}
          onRetry={() => saveFall(flow.fall.report)}
        />
      );
    case "summary":
      return (
        <Summary
          exercise={exercise}
          result={result}
          stepLabel={stepLabel("Summary")}
          onLeave={() => navigate("/")}
          onTryAgain={() => {
            recordings.current = [];
            dispatch({ type: "TRY_AGAIN" });
          }}
          onUnwell={() => saveUnwell({ exerciseId: exercise.id, sides: result.sides })}
          onSave={async (feeling, final = result) => {
            const index = stop?.index ?? null;
            if (didAny(final)) {
              // The landmarks go to /api/sessions (uploaded above), never inside the result.
              const { setsPlanned, ...saved } = final;
              const linked = await sessionLinks(recordings.current);
              try {
                await saveExerciseResult({
                  ...saved,
                  ...linked,
                  planIndex: index,
                  planItemId: stop?.id ?? undefined,
                  feeling,
                });
              } catch (error) {
                if (error instanceof ApiError && error.code === "needs_baseline") {
                  dispatch({ type: "NEEDS_BASELINE" });
                  return;
                }
                throw error; // the summary offers "Try again"
              }
            }
            setItem(KEYS.sessionSaved, "1"); // rest-screen ads (AdSlot.jsx) start after the first session
            navigate("/", { state: { justCompleted: index } });
          }}
        />
      );
    default:
      return <Unwell answer={flow.unwellAnswer} />;
  }
}

function FallReport({ answer, notifyContact, onRetry }) {
  const heading = useRef(null);
  const hasCareTeam = useHasCareTeam();
  const contactTold = answer?.alerts?.some((a) => a.to === "emergency_contact");
  useEffect(() => {
    heading.current?.focus();
    speak(SPOKEN_FALL_STOPPED, { urgent: true });
    return stopSpeaking;
  }, []);
  return (
    <section className="flex max-w-4xl flex-col gap-6" aria-labelledby="fall-report-heading">
      <PageTitle id="fall-report-heading" ref={heading} tabIndex={-1}>
        Your exercise has stopped
      </PageTitle>
      <p role="alert" className="text-lead">
        {URGENT_HELP} {NO_EMERGENCY_SERVICES}
      </p>
      <p role="status" className="text-lead">
        {answer === null
          ? "Saving the possible fall report…"
          : answer.failed
            ? "We could not save the report. Please contact someone you trust."
            : `The possible fall report is saved${hasCareTeam ? " for your care team" : ""}.`}
      </p>
      {answer?.alerts?.map((alert) => (
        <p key={alert.to} className="text-lead">
          {alert.to === "clinician"
            ? "Care team email"
            : `Emergency contact ${alert.channel === "sms" ? "text" : "email"}`}
          :{" "}
          {alert.status === "sent"
            ? "sent to the messaging service; delivery is not confirmed."
            : "not sent yet. Please contact someone you trust directly."}
        </p>
      ))}
      {answer && !answer.failed && !hasCareTeam && !notifyContact && (
        <p className="text-lead font-bold">Nobody was told. Please call someone you trust directly.</p>
      )}
      {answer && !answer.failed && notifyContact && !contactTold && (
        <p className="text-lead">
          No message was sent to your emergency contact. Please call someone you trust directly.
        </p>
      )}
      {answer?.failed && <Button onClick={onRetry}>Try saving again</Button>}
      <Button to="/help" size="hero">
        Help and contacts
      </Button>
      <Button to="/" variant="secondary">
        {BACK_TO_TODAY}
      </Button>
    </section>
  );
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
  const outcomes = await Promise.all(
    recordings.map(({ recording, upload }) =>
      recording?.payload && upload ? waitForUpload(upload) : Promise.resolve(null),
    ),
  );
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
      <PageTitle id="locked-heading" className="[text-wrap:balance]">
        Your care team will show you this one first
      </PageTitle>
      <p className="text-lead [text-wrap:pretty]">
        {exercise.name} isn’t ready to do at home yet. At your next visit, your clinician will do it with you. After
        that, it will be ready on Today.
      </p>
      <Button to="/" size="hero" className="mt-4 self-start">
        {BACK_TO_TODAY}
      </Button>
    </section>
  );
}

function UnknownExercise() {
  return (
    <section role="alert" className="max-w-2xl">
      <PageTitle>We could not find that exercise</PageTitle>
      <p className="mt-3 text-lead text-ink-soft">Go back to Today and choose your next exercise.</p>
      <Button to="/" variant="secondary" className="mt-8">
        {BACK_TO_TODAY}
      </Button>
    </section>
  );
}
