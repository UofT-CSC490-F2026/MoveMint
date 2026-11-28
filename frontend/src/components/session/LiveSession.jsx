import { useCallback, useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import { useFullScreenLayout } from "../AppShell.jsx";
import CameraView from "./CameraView.jsx";
import SessionBar from "./SessionBar.jsx";
import SoundToggle from "./SoundToggle.jsx";
import { CameraLayoutSwitch } from "./CameraLayoutChoice.jsx";
import useCameraLayout from "../../lib/useCameraLayout.js";
import { ConfirmStop, Paused } from "./TapToCount.jsx";
import { AlertIcon, CheckIcon } from "../Icons.jsx";
import { COUNT_IN_S, createLiveSession } from "../../lib/liveSession.js";
import { speak, stopSpeaking } from "../../lib/speech.js";
import { BEGIN, CALIBRATE, FOUND, GET_READY, LOST, liveRepLine } from "../../lib/spokenLines.js";
import { streamCoaching } from "../../api/index.js";
import { createLiveCoaching } from "../../lib/liveCoaching.js";
import { kneeAngle } from "../../lib/pose.js";

const HOLD_MESSAGE_MS = 3000; // a message stays at least this long, unless something more urgent comes
const URGENT = new Set(["lost", "found", "rep", "calibrated", "moved", "hand", "handdown"]);
const REPEAT_SPOKEN_MS = 6000; // the same correction is spoken at most this often

/**
 * The camera exercise: a 5 s count-in, a 3 s standing calibration (the start of the recording), then
 * live counting. Hands-free: everything is shown large and spoken, and a hand held above the head stops
 * it as well as the Stop button. Pause, Stop and "I feel unwell" are always there. onFinish gets the same result shape as tap-to-count (mode "live"), plus
 * `recording` = { payload, liveReps, summary }: payload is the landmark upload (null if calibration never
 * finished); summary is each rep and message as plain data (see liveSession.js summary()).
 * leaveLabel: where tap-to-count isn't an option (a baseline in clinic), the camera-error button says this.
 * onBack (optional): back to the step before; offered only during the count-in, before anything is recorded.
 * The layout (side by side, big camera or mirror) is the person's saved choice and can be changed at any time
 * without interrupting the count; Pause, Stop and "I feel unwell" stay in the same place in all three.
 */
export default function LiveSession({ exercise, target, stepLabel, camera, onFinish, onUnwell, onManual, onBack, leaveLabel, coaching = false, referenceSessionId = null }) {
  const requireAssessment = coaching && exercise.id === "sit_to_stand" && import.meta.env.VITE_USE_MOCKS === "false";
  const total = target?.reps ?? exercise.defaultTarget?.reps ?? 10;
  const headingRef = useRef(null);
  const sessionRef = useRef(null);
  const startedAt = useRef(new Date().toISOString());
  const [stage, setStage] = useState("countin"); // countin | live
  const [count, setCount] = useState(COUNT_IN_S);
  const [view, setView] = useState({ phase: "idle", reps: 0, target: total, message: "Get ready", tone: "adjust", calibration: 0, lost: false });
  const [paused, setPaused] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [shown, setShown] = useState({ message: "Get ready", tone: "adjust", at: 0 });
  const finished = useRef(false);
  // The camera view unmounts while Stop is being confirmed or the session is paused (videoRef is then null),
  // so the video size for the upload is kept from the last frame seen.
  const videoSize = useRef({ videoWidth: 0, videoHeight: 0 });
  const lastSpoken = useRef({ text: "", at: -Infinity });
  const coach = useRef(null);
  const coachingPaused = useRef(false);
  const remoteLog = useRef([]);
  const remoteUntil = useRef(0);
  const safetyUntil = useRef(0);
  const [coachState, setCoachState] = useState(null);
  const [layout, setLayout] = useCameraLayout();
  const [layoutChanged, setLayoutChanged] = useState(false); // then the new view's switch takes focus

  useFullScreenLayout();
  useEffect(() => headingRef.current?.focus(), []);
  useEffect(() => stopSpeaking, []);

  // urgent: counts and "can't see you" are said on time, in the browser's voice if the clip isn't here yet.
  const say = useCallback((text, { always = false, urgent = false } = {}) => {
    const now = performance.now();
    if (!always && text === lastSpoken.current.text && now - lastSpoken.current.at < REPEAT_SPOKEN_MS) return;
    lastSpoken.current = { text, at: now };
    speak(text, { urgent });
  }, []);

  // Show a message for at least HOLD_MESSAGE_MS; "can't see you" and the count replace it at once.
  const show = useCallback((message, tone, urgent = false) => {
    setShown((current) => {
      if (current.message === message) return current;
      if (!urgent && performance.now() - current.at < HOLD_MESSAGE_MS) return current;
      return { message, tone, at: performance.now() };
    });
  }, []);

  useEffect(() => {
    if (!coaching || exercise.id !== "sit_to_stand") return undefined;
    const controller = createLiveCoaching({ request: streamCoaching, onState(state) {
      setCoachState(state);
      if (state?.status === "unavailable" && requireAssessment && sessionRef.current) {
        const next = sessionRef.current.formUnavailable(state.reason);
        setView(next);
        show(next.message, next.tone, true);
      }
    }, onAssessment(rep) {
      if (!requireAssessment || finished.current || coachingPaused.current || !sessionRef.current) return;
      const previous = sessionRef.current.view;
      const next = sessionRef.current.assessAttempt(rep);
      setView(next);
      if (!next.lost && performance.now() >= safetyUntil.current) {
        if (previous.formState !== next.formState || next.events.includes("rep")
            || (next.formState !== "incorrect" && previous.message !== next.message)) show(next.message, next.tone, true);
        if (next.events.includes("form_incorrect") && previous.formState !== "incorrect") say(next.message, { urgent: true });
        if (next.events.includes("rep")) say(liveRepLine(next.reps, total), { always: true, urgent: true });
      }
    }, onCue(cue) {
      const current = sessionRef.current?.view;
      if (finished.current || coachingPaused.current || current?.phase !== "exercising" || current.lost
          || performance.now() < safetyUntil.current) return;
      remoteLog.current.push(cue);
      if (requireAssessment && current.formState !== "incorrect") return;
      remoteUntil.current = performance.now() + HOLD_MESSAGE_MS;
      show(cue.text, "adjust", true);
      say(cue.text, { urgent: true }); // new cues use the browser voice immediately
    } });
    coach.current = controller;
    return () => { controller.close(); coach.current = null; };
  }, [coaching, exercise.id, requireAssessment, total, say, show]);

  useEffect(() => {
    if (camera.status === "error") {
      coachingPaused.current = true;
      coach.current?.suspend();
    }
  }, [camera.status]);

  const finish = useCallback(
    (stoppedEarly) => {
      if (finished.current) return;
      finished.current = true;
      coach.current?.close();
      stopSpeaking();
      const session = sessionRef.current;
      const reps = session?.view.reps ?? 0;
      const recorded = session && session.view.phase !== "calibrating" && session.frameCount > 0;
      onFinish({
        exerciseId: exercise.id,
        kind: exercise.kind,
        mode: "live",
        target: { reps: total },
        sides: [{ side: null, reps, seconds: 0 }],
        stoppedEarly,
        startedAt: startedAt.current,
        endedAt: new Date().toISOString(),
        recording: {
          liveReps: reps,
          payload: recorded ? { ...session.payload(camera.videoRef.current ?? videoSize.current, camera.delegate()),
            ...(referenceSessionId ? { reference_session_id: referenceSessionId } : {}) } : null,
          summary: session ? { ...session.summary(), coaching: remoteLog.current } : null,
        },
      });
    },
    [camera, exercise, onFinish, total, referenceSessionId],
  );

  // Count-in: 5, 4, 3, 2, 1, shown and spoken; Pause holds it, Carry on starts it again.
  useEffect(() => {
    if (stage !== "countin" || paused || confirming) return undefined;
    setCount(COUNT_IN_S);
    say(GET_READY, { always: true });
    let left = COUNT_IN_S;
    const timer = setInterval(() => {
      left -= 1;
      if (left > 0) {
        setCount(left);
        say(String(left), { always: true, urgent: true });
        return;
      }
      clearInterval(timer);
      sessionRef.current = createLiveSession({ exerciseId: exercise.id, target: total, requireAssessment });
      const first = sessionRef.current.startCalibration();
      setView(first);
      show(first.message, first.tone, true);
      say(CALIBRATE, { always: true });
      setStage("live");
    }, 1000);
    return () => clearInterval(timer);
  }, [stage, paused, confirming, exercise.id, total, requireAssessment, say, show]);

  // Every pose result goes to the session; the screen updates only when what it shows changes.
  const { subscribe } = camera;
  useEffect(() => {
    if (stage !== "live") return undefined;
    let last = null;
    return subscribe((result, now, meta) => {
      const session = sessionRef.current;
      if (!session || finished.current) return;
      const video = camera.videoRef.current;
      if (video?.videoWidth) videoSize.current = { videoWidth: video.videoWidth, videoHeight: video.videoHeight };
      const next = session.frame(result, now, meta);
      if (next.events.some((event) => ["hand", "handdown", "moved", "lost", "found"].includes(event))) {
        safetyUntil.current = performance.now() + HOLD_MESSAGE_MS;
        coach.current?.suspend();
      }
      for (const event of next.events) {
        if (event === "calibrated") say(BEGIN, { always: true });
        if (event === "rep") say(liveRepLine(next.reps, total), { always: true, urgent: true });
        if (event === "lost") say(LOST, { always: true, urgent: true });
        if (event === "found") say(FOUND, { always: true });
        if (event === "recalibrate" || event === "moved") say(next.message);
        if (event === "hand" || event === "handdown") say(next.message, { always: true });
      }
      const urgent = next.events.some((e) => URGENT.has(e));
      if (urgent || (next.formState !== "incorrect" && performance.now() >= remoteUntil.current)) show(next.message, next.tone, urgent);
      if (next.phase === "exercising" && !next.lost && !coachingPaused.current) {
        if (next.events.includes("attempt")) coach.current?.submit(
          () => ({ ...session.payload(camera.videoRef.current, camera.delegate()),
            ...(referenceSessionId ? { reference_session_id: referenceSessionId } : {}) }));
        coach.current?.observe(kneeAngle(result.worldLandmarks?.[0]), now,
          () => ({ ...session.payload(camera.videoRef.current, camera.delegate()),
            ...(referenceSessionId ? { reference_session_id: referenceSessionId } : {}) }));
      } else if (next.lost || next.phase === "calibrating") coach.current?.suspend();
      const key = `${next.phase}|${next.reps}|${next.lost}|${next.formState}|${Math.round(next.calibration * 10)}`;
      if (key !== last) {
        last = key;
        setView(next);
      }
      if (next.phase === "done") finish(next.handStopped && next.reps < total);
    });
  }, [stage, subscribe, camera.videoRef, say, show, total, finish, referenceSessionId]);

  // The camera can fail mid-session (unplugged, turned off by the system).
  if (camera.status === "error") {
    return (
      <section role="alert" className="flex flex-1 flex-col justify-center gap-6">
        <h1 ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          The camera stopped
        </h1>
        <p className="max-w-2xl text-lead text-ink-soft">
          {leaveLabel ? "Nothing was recorded. Check the camera, then try again." : "You can carry on by tapping a button for each one."}
        </p>
        <Button size="hero" onClick={onManual} className="self-start">
          {leaveLabel ?? "Count by tapping instead"}
        </Button>
      </section>
    );
  }

  const reps = view.reps;
  const pause = () => {
    coachingPaused.current = true;
    coach.current?.suspend();
    setPaused(true);
    sessionRef.current?.pause();
    stopSpeaking();
  };
  const carryOn = () => {
    coachingPaused.current = false;
    setPaused(false);
    sessionRef.current?.resume();
  };

  return (
    <section aria-labelledby="live-heading" className="flex min-h-0 flex-1 flex-col gap-4">
      <SessionBar
        exercise={exercise}
        subtitle={`${stepLabel}`}
        headingRef={headingRef}
        paused={paused}
        onPause={paused ? carryOn : pause}
        onStop={() => { coachingPaused.current = true; coach.current?.suspend(); setConfirming(true); sessionRef.current?.pause(); }}
        onUnwell={() => {
          finished.current = true;
          coach.current?.close();
          stopSpeaking();
          onUnwell({ exerciseId: exercise.id, sides: [{ side: null, reps, seconds: 0 }] });
        }}
        onBack={
          onBack && stage === "countin" && !confirming
            ? () => {
                finished.current = true;
                coach.current?.close();
                stopSpeaking();
                onBack();
              }
            : undefined
        }
      />
      <h2 id="live-heading" className="sr-only">
        {exercise.name}, camera exercise
      </h2>

      {confirming ? (
        <ConfirmStop
          onStop={() => finish(true)}
          onKeepGoing={() => {
            setConfirming(false);
            coachingPaused.current = false;
            sessionRef.current?.resume();
          }}
        />
      ) : paused ? (
        <Paused kind="reps" onCarryOn={carryOn} />
      ) : (
        <SessionLayout
          layout={layout}
          camera={camera}
          guide={stage === "countin" || view.phase === "calibrating"}
          good={view.calibration > 0}
          count={<CountCard stage={stage} count={count} reps={reps} total={total} view={view} compact={layout !== "side"} />}
          message={stage === "live" ? <MessageCard view={view} shown={shown} /> : null}
          tools={
            <>
              <SoundToggle />
              <Button variant="secondary" onClick={onManual}>
                Turn camera off
              </Button>
              <CameraLayoutSwitch
                layout={layout}
                focusCurrent={layoutChanged}
                onChange={(next) => {
                  setLayout(next);
                  setLayoutChanged(true);
                }}
              />
            </>
          }
          notes={<Notes coachState={coachState} requireAssessment={requireAssessment} />}
        />
      )}
    </section>
  );
}

/**
 * Where the camera and the status go. side: camera beside a 22rem column (stacked on small screens).
 * big: camera across the screen, the count and message in one row below. mirror: the camera fills the
 * space, showing the whole picture, with the count and message on solid cards over its lower edge.
 * The tools (sound, camera off, view) and notes sit below the camera in big and mirror.
 */
function SessionLayout({ layout, camera, guide, good, count, message, tools, notes }) {
  const privacy = <p className="text-body text-ink-soft">The video stays on this computer. Only joint positions are sent.</p>;

  if (layout === "mirror") {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-3">
        <div className="relative min-h-72 flex-1">
          <CameraView camera={camera} guide={guide} good={good} fill className="absolute inset-0 size-full" />
          <div className="absolute inset-x-3 bottom-3 flex flex-wrap items-end gap-3">
            {count}
            {message && <div className="min-w-[min(100%,16rem)] flex-1">{message}</div>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">{tools}</div>
        {notes}
        {privacy}
      </div>
    );
  }

  const cameraBox = (
    <div className={`flex min-h-56 items-center justify-center [container-type:size] ${layout === "big" ? "flex-1" : ""}`}>
      <CameraView camera={camera} guide={guide} good={good} className="w-[min(100cqw,calc(100cqh*16/9))]" />
    </div>
  );

  if (layout === "big") {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-3">
        {cameraBox}
        <div className="flex flex-wrap items-stretch gap-3">
          {count}
          {message && <div className="flex min-w-[min(100%,16rem)] flex-1 [&>*]:flex-1">{message}</div>}
        </div>
        <div className="flex flex-wrap items-center gap-3">{tools}</div>
        {notes}
        {privacy}
      </div>
    );
  }

  return (
    <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
      {cameraBox}
      <div className="flex flex-col gap-4">
        {count}
        {message}
        <div className="mt-auto flex flex-wrap gap-3">{tools}</div>
        {notes}
        {privacy}
      </div>
    </div>
  );
}

/**
 * What can be read from across the room: the count-in, the standing-still check, or the count and target.
 * compact: a smaller card for the big camera and mirror views (the count is still 4.5rem or more).
 */
function CountCard({ stage, count, reps, total, view, compact }) {
  const card = `rounded-control border-4 border-mint bg-ground ${compact ? "px-5 py-3" : "p-5"}`;
  if (stage === "countin") {
    return (
      <div className={`${card} text-center`}>
        <p className="text-lead font-bold">Get ready</p>
        <p aria-live="assertive" className={`tabular font-bold leading-none text-mint ${compact ? "text-[5rem]" : "text-[8rem]"}`}>
          {count}
        </p>
        <p className="mt-2 text-lead [text-wrap:balance]">Stand tall beside your chair</p>
      </div>
    );
  }
  if (view.phase === "calibrating") {
    return (
      <div className={`${card} ${compact ? "min-w-[min(100%,20rem)]" : ""}`}>
        <p className="text-title font-bold">Standing still</p>
        <div
          role="progressbar"
          aria-label="Standing still"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(view.calibration * 100)}
          className="mt-4 h-6 overflow-hidden rounded-full border-4 border-mint"
        >
          <div className="h-full bg-mint" style={{ width: `${Math.round(view.calibration * 100)}%` }} />
        </div>
        <p className="mt-3 text-lead text-ink-soft">We check how you stand before we count.</p>
      </div>
    );
  }
  return (
    <div className={`${card} ${compact ? "max-w-md" : ""}`}>
      <p className="tabular flex items-baseline gap-3">
        <span key={reps} className={`count-pulse font-bold leading-none tracking-[-0.03em] text-mint ${compact ? "text-[5rem]" : "text-[6rem]"}`}>
          {reps}
        </span>
        <span className="text-title font-bold">of {total}</span>
      </p>
      <p className="sr-only" aria-live="polite">
        {reps} of {total}
      </p>
      {view.formState === "incorrect" && (
        <p role="status" className="mt-3 text-lead font-bold">Count paused until your next movement passes the form check.</p>
      )}
      <p className={`text-lead text-ink-soft [text-wrap:balance] ${compact ? "mt-1" : "mt-3"}`}>To stop, raise one hand above your head.</p>
    </div>
  );
}

/** The one message: Good (tick, mint) or Adjust (alert, outlined): shape and word as well as colour. */
function MessageCard({ view, shown }) {
  const good = shown.tone === "good";
  return (
    <div
      aria-live={view.lost ? "assertive" : "polite"}
      className={[
        "flex items-center gap-4 rounded-control px-5 py-4",
        good ? "bg-mint text-ground" : "border-4 border-ink bg-ground text-ink",
      ].join(" ")}
    >
      {good ? <CheckIcon className="size-10 shrink-0" /> : <AlertIcon className="size-10 shrink-0" />}
      <p className="text-title font-bold [text-wrap:balance]">
        <span className="sr-only">{good ? "Good: " : "Adjust: "}</span>
        {shown.message}
      </p>
    </div>
  );
}

/** Coaching status, only when there is something to say. */
function Notes({ coachState, requireAssessment }) {
  return (
    <>
      {coachState?.status === "unavailable" && (
        <p role="status" className="text-body text-ink-soft">{coachState.reason === "assessment_timeout"
          ? "Movement checking is taking too long. Your count is on hold; you can stop or count by tapping instead."
          : requireAssessment ? "Form checking is unavailable. Your count is on hold; you can stop or count by tapping instead." : "Form coaching is unavailable. Your reps are still counted."}</p>
      )}
      {coachState?.status === "coaching_unavailable" && (
        <p role="status" className="text-body text-ink-soft">The coaching cue is unavailable. Movement checking is still active; only attempts that pass will count.</p>
      )}
      {["checking", "awaiting_completed_rep", "assessment_blocked"].includes(coachState?.status) && (
        <p role="status" aria-busy={coachState.status === "checking"} className="text-body text-ink-soft">
          {coachState.message}
        </p>
      )}
      {coachState?.status === "ready" && coachState.reference_reps_used < coachState.reference_reps_required && (
        <p role="status" className="text-body text-ink-soft">{requireAssessment ? "Learning your movement before counting checked reps." : "Form coaching needs a clear reference recording. Your reps are still counted."}</p>
      )}
    </>
  );
}
