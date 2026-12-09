import { useCallback, useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import { useFullScreenLayout } from "@/components/layout/AppShell.jsx";
import SessionBar from "@/components/session/SessionBar.jsx";
import SessionHelpButton from "@/components/session/SessionHelp.jsx";
import { BigNumberCard, Caption, Corner, FullScreen, RepCount, StopSign } from "@/components/session/FullScreen.jsx";
import { ConfirmStop } from "@/components/session/ConfirmStop.jsx";
import { Paused } from "@/components/session/Paused.jsx";
import { PauseIcon } from "@/components/ui/Icons.jsx";
import { effectiveCaptions, readDisplay } from "@/lib/display.js";
import { COUNT_IN_S, createLiveSession } from "@/lib/session/liveSession.js";
import { cancelQueuedSpeech, isSoundOn, speak, stopSpeaking } from "@/lib/speech/speech.js";
import { beginLine, CALIBRATE, FOUND, getReadyLine, LOST, liveRepLine } from "@/lib/speech/spokenLines.js";
import { cameraSetup } from "@/lib/pose/counters/index.js";
import { streamCoaching } from "@/api/index.js";
import { createLiveCoaching } from "@/lib/session/liveCoaching.js";
import { kneeAngle } from "@/lib/pose/pose.js";
import { createFallDetector } from "@/lib/pose/fallDetection.js";
import FallCheckIn from "@/components/session/FallCheckIn.jsx";
import FallDebug, { createFallDebugLog, fallDebugEnabled } from "@/components/session/FallDebug.jsx";
import { onScreen } from "@/lib/onScreen.js";
import { COACHING_RETRY_MS, DEBUG_SWITCHES, USE_MOCKS, DEMO_SELF_BASELINE } from "@/config.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

const HOLD_MESSAGE_MS = 3000; // a message stays at least this long, unless something more urgent comes
const URGENT = new Set([
  "lost",
  "found",
  "rep",
  "calibrated",
  "moved",
  "hand",
  "handdown",
  "middle",
  "side",
  "framing",
]);
const REPEAT_SPOKEN_MS = 6000; // the same correction is spoken at most this often
const RETRY_LINE = "Let's try that one again.";
const RETRY_QUEUE = "coaching-retry";

/**
 * The camera exercise: a 5 s count-in, a 3 s standing calibration (the start of the recording), then
 * live counting. Hands-free: everything is shown large and spoken, and both hands held above the head stop
 * it as well as the Stop button. Pause, Stop and "I feel unwell" are always there. onFinish gets the same result shape as tap-to-count (mode "live"), plus
 * `recording` = { payload, liveReps, summary }: payload is the landmark upload (null if calibration never
 * finished); summary is each rep and message as plain data (see liveSession.js summary()).
 * leaveLabel: where tap-to-count isn't an option (a baseline in clinic), the camera-error button says this.
 * onBack (optional): back to the step before; offered only during the count-in, before anything is recorded.
 * The screen is the full-screen camera view (FullScreen.jsx): the count bottom left, the words top left (they
 * can be hidden in Settings, except safety words), Pause, "I feel unwell" and Help top right, and how to stop
 * hands-free bottom right. Stop is on the Pause screen, and raising both hands stops too.
 */
export default function LiveSession({
  exercise,
  target,
  side = null,
  stepLabel,
  camera,
  onFinish,
  onUnwell,
  onFall,
  notifyFallContact = false,
  fallContactBy = "email",
  onManual,
  onBack,
  leaveLabel,
  coaching = false,
}) {
  const fallDetector = useRef(createFallDetector());
  const fallIncident = useRef(null);
  const [fallDebug] = useState(() => (fallDebugEnabled() ? createFallDebugLog() : null));
  const [fall, setFall] = useState(null);
  const requireAssessment = coaching && Boolean(exercise.camera) && !USE_MOCKS;
  const total = target?.reps ?? exercise.defaultTarget?.reps ?? 10;
  const headingRef = useRef(null);
  const sessionRef = useRef(null);
  const startedAt = useRef(new Date().toISOString());
  const [stage, setStage] = useState("countin"); // countin | live
  const [count, setCount] = useState(null);
  const [view, setView] = useState({
    phase: "idle",
    reps: 0,
    target: total,
    message: "Stand still",
    tone: "adjust",
    calibration: 0,
    lost: false,
  });
  const [paused, setPaused] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [shown, setShown] = useState({ message: "Stand still", tone: "adjust", at: 0 });
  const finished = useRef(false);
  const flowStopped = useRef(false);
  const calibrationSpeech = useRef(false);
  // The camera view unmounts while Stop is being confirmed or the session is paused (videoRef is then null),
  // so the video size for the upload is kept from the last frame seen.
  const videoSize = useRef({ videoWidth: 0, videoHeight: 0 });
  const lastSpoken = useRef({ text: "", at: -Infinity });
  const coach = useRef(null);
  const coachingPaused = useRef(false);
  const remoteUntil = useRef(0);
  const safetyUntil = useRef(0);
  const fallbackTimer = useRef(null);
  const pendingRetry = useRef(null);
  const [coachState, setCoachState] = useState(null);
  const [helpOpen, setHelpOpen] = useState(false); // the full-screen view (and its Help button) stays while Help is open

  useFullScreenLayout();
  useEffect(() => headingRef.current?.focus(), []);
  const clearRetry = useCallback(() => {
    clearTimeout(fallbackTimer.current);
    fallbackTimer.current = null;
    pendingRetry.current = null;
    cancelQueuedSpeech(RETRY_QUEUE);
  }, []);
  useEffect(() => {
    flowStopped.current = false;
    return () => {
      flowStopped.current = true;
      clearRetry();
      stopSpeaking();
    };
  }, [clearRetry]);

  // urgent: counts and "can't see you" are said on time, in the browser's voice if the clip isn't here yet.
  const say = useCallback(
    (
      text,
      {
        always = false,
        urgent = false,
        interrupt = false,
        onEnd,
        onStart,
        queueKey = onEnd ? null : "correction",
      } = {},
    ) => {
      const now = performance.now();
      if (!always && text === lastSpoken.current.text && now - lastSpoken.current.at < REPEAT_SPOKEN_MS) return;
      speak(text, {
        urgent,
        onEnd,
        wait: !interrupt,
        queueKey,
        onStart: () => {
          lastSpoken.current = { text, at: performance.now() };
          onStart?.();
        },
      });
    },
    [],
  );

  // Show a message for at least HOLD_MESSAGE_MS; "can't see you" and the count replace it at once.
  const show = useCallback((message, tone, urgent = false) => {
    setShown((current) => {
      if (current.message === message) return current;
      if (!urgent && performance.now() - current.at < HOLD_MESSAGE_MS) return current;
      return { message, tone, at: performance.now() };
    });
  }, []);

  const giveCue = useCallback(
    (cue) => {
      const pending = pendingRetry.current;
      if (DEBUG_SWITCHES && pending)
        console.debug("[coaching] cue timing", {
          repIndex: cue.repIndex,
          waitAfterAssessmentMs: Math.round((pending.cueArrivedAt ?? performance.now()) - pending.rejectedAt),
          requestLatencyMs: cue.latencyMs,
          retryDelayMs: COACHING_RETRY_MS,
        });
      clearRetry();
      remoteUntil.current = performance.now() + HOLD_MESSAGE_MS;
      show(cue.text, "adjust", true);
      sessionRef.current?.noteCoaching(cue);
      say(cue.text, { urgent: true });
    },
    [clearRetry, say, show],
  );

  const deliverRetry = useCallback(
    function deliverPendingRetry() {
      clearTimeout(fallbackTimer.current);
      fallbackTimer.current = null;
      const pending = pendingRetry.current;
      const current = sessionRef.current?.view;
      if (!pending) return;
      if (
        finished.current ||
        flowStopped.current ||
        coachingPaused.current ||
        current?.phase !== "exercising" ||
        current.formState !== "incorrect"
      ) {
        clearRetry();
        return;
      }
      if (current.lost || performance.now() < safetyUntil.current) {
        fallbackTimer.current = setTimeout(
          deliverPendingRetry,
          Math.max(1000, safetyUntil.current - performance.now()),
        );
        return;
      }
      if (pending.cue) {
        giveCue(pending.cue);
        return;
      }
      if (pending.delivered || pending.queued) return;
      pending.queued = true;
      show(RETRY_LINE, "adjust", true);
      say(RETRY_LINE, {
        always: true,
        urgent: true,
        queueKey: RETRY_QUEUE,
        onStart: () => {
          pending.delivered = true;
        },
        onEnd: ({ cancelled = false } = {}) => {
          pending.queued = false;
          if (!cancelled) pending.delivered = true;
          if (cancelled && !pending.delivered && pendingRetry.current === pending) {
            fallbackTimer.current = setTimeout(deliverPendingRetry, 1000);
          }
        },
      });
    },
    [clearRetry, giveCue, say, show],
  );

  useEffect(() => {
    if (!coaching || !exercise.camera) return undefined;
    const controller = createLiveCoaching({
      request: streamCoaching,
      onState(state) {
        setCoachState(state);
        if (["coaching_unavailable", "unavailable"].includes(state?.status) && pendingRetry.current) deliverRetry();
        if (state?.status === "unavailable" && requireAssessment && sessionRef.current) {
          const next = sessionRef.current.formUnavailable(state.reason);
          setView(next);
          show(next.message, next.tone, true);
        }
      },
      onAssessment(rep) {
        if (finished.current || coachingPaused.current || !sessionRef.current) return;
        sessionRef.current.noteAttempt(rep); // the clinician's list of incomplete attempts, in either mode
        if (!requireAssessment) return;
        const previous = sessionRef.current.view;
        const next = sessionRef.current.assessAttempt(rep);
        setView(next);
        if (DEMO_SELF_BASELINE && next.baselineReps !== previous.baselineReps)
          say(next.message, { always: true, urgent: true, queueKey: "baseline" });
        if (next.events.includes("form_incorrect")) {
          clearRetry();
          pendingRetry.current = {
            repIndex: rep.rep_index,
            rejectedAt: performance.now(),
            delivered: false,
            queued: false,
            cue: null,
          };
          fallbackTimer.current = setTimeout(deliverRetry, COACHING_RETRY_MS);
        } else if (next.formState !== "incorrect") clearRetry();
        if (!next.lost && performance.now() >= safetyUntil.current) {
          if (
            previous.formState !== next.formState ||
            next.events.includes("rep") ||
            (next.formState !== "incorrect" && previous.message !== next.message)
          )
            show(next.message, next.tone, true);
          if (next.events.includes("rep"))
            say(liveRepLine(next.reps, total), { always: true, urgent: true, queueKey: "rep" });
        }
      },
      onCue(cue) {
        const current = sessionRef.current?.view;
        if (finished.current || coachingPaused.current || current?.phase !== "exercising" || flowStopped.current)
          return;
        if (requireAssessment && current.formState !== "incorrect") return;
        const pending = pendingRetry.current;
        if (pending && cue.repIndex != null && String(cue.repIndex) !== String(pending.repIndex)) return;
        if (pending) pending.cueArrivedAt = performance.now();
        if (current.lost || performance.now() < safetyUntil.current) {
          if (pending) {
            pending.cue = cue;
            deliverRetry(); // deliver the real cue once the safety prompt has cleared
          }
          return;
        }
        giveCue(cue);
      },
    });
    coach.current = controller;
    return () => {
      clearRetry();
      controller.close();
      coach.current = null;
    };
  }, [coaching, exercise, requireAssessment, total, say, show, clearRetry, deliverRetry, giveCue]);

  useEffect(() => {
    if (camera.status === "error") {
      clearRetry();
      coachingPaused.current = true;
      coach.current?.suspend();
    }
  }, [camera.status, clearRetry]);

  const finish = useCallback(
    (stoppedEarly) => {
      if (finished.current) return;
      finished.current = true;
      flowStopped.current = true;
      clearRetry();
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
          payload: recorded ? session.payload(camera.videoRef.current ?? videoSize.current, camera.delegate()) : null,
          summary: session ? session.summary() : null,
        },
      });
    },
    [camera, exercise, onFinish, total, clearRetry],
  );

  // Finish the setup instructions before counting, so the first number cannot cut them off.
  // Count-in: 5, 4, 3, 2, 1, shown and spoken; Pause holds it, Carry on starts it again.
  useEffect(() => {
    if (stage !== "countin" || paused || confirming) return undefined;
    setCount(null);
    let cancelled = false;
    let timer;
    let left = COUNT_IN_S;
    const startCalibration = () => {
      if (cancelled || flowStopped.current) return;
      sessionRef.current = createLiveSession({ exerciseId: exercise.id, target: total, side, requireAssessment });
      const first = sessionRef.current.startCalibration();
      setView(first);
      show(first.message, first.tone, true);
      calibrationSpeech.current = true;
      say(CALIBRATE, {
        always: true,
        urgent: true,
        onEnd: () => {
          calibrationSpeech.current = false;
        },
      });
      setStage("live");
    };
    const startCount = () => {
      if (cancelled || flowStopped.current) return;
      setCount(left);
      const started = performance.now();
      say(String(left), {
        always: true,
        urgent: true,
        onEnd: () => {
          if (cancelled || flowStopped.current) return;
          timer = setTimeout(
            () => {
              left -= 1;
              if (left > 0) startCount();
              else startCalibration();
            },
            Math.max(0, 1000 - (performance.now() - started)),
          );
        },
      });
    };
    say(getReadyLine(exercise, side), { always: true, urgent: true, onEnd: startCount });
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [stage, paused, confirming, exercise, total, side, requireAssessment, say, show]);

  // Every pose result goes to the session; the screen updates only when what it shows changes.
  const { subscribe, videoRef, delegate } = camera;
  useEffect(() => {
    if (stage !== "live") return undefined;
    let last = null;
    return subscribe((result, now, meta) => {
      const session = sessionRef.current;
      if (!session || finished.current || fallIncident.current) return;
      const video = videoRef.current;
      if (video?.videoWidth) videoSize.current = { videoWidth: video.videoWidth, videoHeight: video.videoHeight };
      if (onFall && !session.view.paused) {
        const aspect = videoSize.current.videoWidth / videoSize.current.videoHeight || 16 / 9;
        const detected = fallDetector.current.update(result, now, aspect);
        fallDebug?.push(null, fallDetector.current.inspect(), now);
        if (detected) {
          const incident = { eventId: crypto.randomUUID() };
          fallIncident.current = incident;
          flowStopped.current = true;
          clearRetry();
          coachingPaused.current = true;
          coach.current?.suspend();
          session.pause();
          stopSpeaking();
          setFall(incident);
          return;
        }
      } else {
        fallDetector.current.reset();
        fallDebug?.push(!onFall ? "no_fall_handler" : session.view.paused ? "paused" : session.view.phase, null, now);
      }
      const next = session.frame(result, now, meta, { deferCalibration: calibrationSpeech.current });
      if (next.events.some((event) => ["hand", "handdown", "moved", "lost", "found"].includes(event))) {
        safetyUntil.current = performance.now() + HOLD_MESSAGE_MS;
        coach.current?.suspend();
      }
      for (const event of next.events) {
        if (event === "calibrated") say(beginLine(exercise, side), { always: true, urgent: true, queueKey: null });
        if (event === "rep") say(liveRepLine(next.reps, total), { always: true, urgent: true, queueKey: "rep" });
        if (event === "framing") say(next.message, { urgent: true, interrupt: true });
        if (event === "lost") say(LOST, { always: true, urgent: true, interrupt: true });
        if (event === "found") say(FOUND, { always: true });
        if (
          (event === "recalibrate" && !next.events.includes("framing")) ||
          event === "moved" ||
          event === "middle" ||
          event === "side"
        )
          say(next.message);
        if (event === "hand" || event === "handdown")
          say(next.message, { always: true, urgent: true, interrupt: true });
      }
      const urgent = next.events.some((e) => URGENT.has(e));
      if (urgent || (next.formState !== "incorrect" && performance.now() >= remoteUntil.current))
        show(next.message, next.tone, urgent);
      if (next.phase === "exercising" && !next.lost && !coachingPaused.current) {
        if (next.events.includes("attempt")) coach.current?.submit(() => session.payload(videoRef.current, delegate()));
        if (exercise.id === "sit_to_stand")
          coach.current?.observe(kneeAngle(result.worldLandmarks?.[0]), now, () =>
            session.payload(videoRef.current, delegate()),
          );
      } else if (next.lost || next.phase === "calibrating") coach.current?.suspend();
      const key = `${next.phase}|${next.reps}|${next.lost}|${next.formState}|${Math.round(next.calibration * 10)}`;
      if (key !== last) {
        last = key;
        setView(next);
      }
      if (next.phase === "done") finish(next.handStopped && next.reps < total);
    });
  }, [stage, subscribe, videoRef, delegate, say, show, total, finish, exercise, side, onFall, fallDebug, clearRetry]);

  if (fall)
    return (
      <FallCheckIn
        notifyContact={notifyFallContact}
        contactBy={fallContactBy ?? "email"}
        onOkay={() => finish(true)}
        onHelp={(resolution) => {
          if (finished.current) return;
          finished.current = true;
          coach.current?.close();
          onFall({ ...fall, resolution, notifyContact: notifyFallContact });
        }}
      />
    );

  // The camera can fail mid-session (unplugged, turned off by the system).
  if (camera.status === "error") {
    return (
      <section role="alert" className="flex flex-1 flex-col justify-center gap-6">
        <PageTitle ref={headingRef} tabIndex={-1}>
          {camera.problem === "tracking" || camera.problem === "graphics"
            ? "Body tracking stopped"
            : "The camera stopped"}
        </PageTitle>
        <p className="max-w-2xl text-lead text-ink-soft">
          {leaveLabel
            ? "Nothing was recorded. Check the camera, then try again."
            : "You can carry on by tapping a button for each one."}
        </p>
        {(camera.problem === "tracking" || camera.problem === "graphics") && (
          <p className="max-w-2xl text-body text-ink-soft">
            Turn on graphics acceleration in your browser settings, then close and reopen the browser before trying the
            camera again.
          </p>
        )}
        <Button size="hero" onClick={onManual} className="self-start">
          {leaveLabel ?? "Count by tapping instead"}
        </Button>
      </section>
    );
  }

  const reps = view.reps;
  const pause = () => {
    flowStopped.current = true;
    clearRetry();
    fallDetector.current.reset();
    coachingPaused.current = true;
    coach.current?.suspend();
    setPaused(true);
    sessionRef.current?.pause();
    stopSpeaking();
  };
  const carryOn = () => {
    flowStopped.current = false;
    fallDetector.current.reset();
    coachingPaused.current = false;
    setPaused(false);
    sessionRef.current?.resume();
  };
  const stop = () => {
    flowStopped.current = true;
    clearRetry();
    coachingPaused.current = true;
    coach.current?.suspend();
    setConfirming(true);
    sessionRef.current?.pause();
    stopSpeaking();
  };
  const unwell = () => {
    flowStopped.current = true;
    clearRetry();
    finished.current = true;
    coach.current?.close();
    stopSpeaking();
    onUnwell({ exerciseId: exercise.id, sides: [{ side: null, reps, seconds: 0 }] });
  };
  const back =
    onBack && stage === "countin" && !confirming
      ? () => {
          flowStopped.current = true;
          clearRetry();
          finished.current = true;
          coach.current?.close();
          stopSpeaking();
          onBack();
        }
      : undefined;

  // Paused, or asking before Stop: the usual top bar (with Stop) over the screen for that.
  if ((paused && !helpOpen) || confirming) {
    return (
      <section aria-labelledby="live-heading" className="flex min-h-0 flex-1 flex-col gap-4">
        <SessionBar
          exercise={exercise}
          subtitle={stepLabel}
          headingRef={headingRef}
          paused={paused}
          onPause={paused ? carryOn : pause}
          helpStep="live"
          onHelp={() => {
            if (!paused && !confirming) pause();
          }}
          onStop={stop}
          onUnwell={unwell}
          onBack={back}
          onManual={onManual}
        />
        <h2 id="live-heading" className="sr-only">
          {exercise.name}, camera exercise
        </h2>
        {confirming ? (
          <ConfirmStop
            onStop={() => finish(true)}
            onKeepGoing={() => {
              flowStopped.current = false;
              setConfirming(false);
              setPaused(false); // Stop is pressed from the Pause screen: keep going means carry on
              coachingPaused.current = false;
              sessionRef.current?.resume();
            }}
          />
        ) : (
          <Paused kind="reps" onCarryOn={carryOn} />
        )}
      </section>
    );
  }

  const captions = effectiveCaptions(readDisplay(), isSoundOn());
  const safety = view.lost || SAFETY.some((start) => shown.message.startsWith(start));

  return (
    <section aria-labelledby="live-heading" className="flex min-h-0 flex-1 flex-col">
      <h1 ref={headingRef} tabIndex={-1} className="sr-only">
        {exercise.name}, {stepLabel}
      </h1>
      <h2 id="live-heading" className="sr-only">
        {exercise.name}, camera exercise
      </h2>
      <FullScreen
        camera={camera}
        guide={stage === "countin" || view.phase === "calibrating"}
        good={view.calibration > 0}
      >
        <Corner at="top-left" card={false} className="flex flex-col items-start gap-3">
          {stage === "countin"
            ? captions && (
                <Caption tone="none">{cameraSetup(exercise).getReady}. Stay standing still while we check.</Caption>
              )
            : (captions || safety) && (
                <Caption tone={shown.tone} live={view.lost ? "assertive" : "polite"}>
                  {captionText(shown.message, total)}
                </Caption>
              )}
          <Notes coachState={coachState} requireAssessment={requireAssessment} />
        </Corner>

        <Corner at="top-right" card={false} className="flex flex-wrap justify-end gap-3">
          <Button variant="secondary" onClick={pause}>
            <PauseIcon className="size-7" />
            Pause
          </Button>
          <Button variant="danger" onClick={unwell}>
            I feel unwell
          </Button>
          <SessionHelpButton
            step="live"
            kind={exercise.kind}
            onOpen={() => {
              setHelpOpen(true);
              if (!paused) pause();
            }}
            onClose={() => setHelpOpen(false)}
            onUnwell={unwell}
            onManual={onManual}
          />
          {back && (
            <Button variant="secondary" onClick={back}>
              Back
            </Button>
          )}
        </Corner>

        {stage === "countin" ? (
          <BigNumberCard label={count === null ? "Stand still" : "Position check in"}>
            {count !== null && (
              <p
                aria-live="assertive"
                className="tabular text-[clamp(6rem,26vh,14rem)] font-bold leading-[0.9] text-mint"
              >
                {count}
              </p>
            )}
          </BigNumberCard>
        ) : view.phase === "calibrating" ? (
          <BigNumberCard label="Stand still">
            <div
              role="progressbar"
              aria-label="Standing still"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(view.calibration * 100)}
              className="mt-3 h-[clamp(1.25rem,3vh,2rem)] w-[min(24rem,26vw)] overflow-hidden rounded-full border-4 border-mint"
            >
              <div className="h-full bg-mint" style={{ width: `${Math.round(view.calibration * 100)}%` }} />
            </div>
          </BigNumberCard>
        ) : DEMO_SELF_BASELINE && requireAssessment && reps === 0 && (view.baselineReps ?? 0) < 3 ? (
          <BigNumberCard label="Learning your baseline">
            <p className="text-display font-bold tabular">{view.baselineReps ?? 0} of 3</p>
            <p>Then we’ll count toward your target.</p>
            <p className="sr-only">
              {reps} of {total}
            </p>
          </BigNumberCard>
        ) : (
          <RepCount reps={reps} total={total} />
        )}

        <StopSign onCameraOff={onManual} />
        {fallDebug && <FallDebug log={fallDebug} timing={camera.detectTiming} delegate={camera.delegate} />}
      </FullScreen>
    </section>
  );
}

// Words that show even when words on screen are hidden: without them, someone with the sound off
// wouldn't know why counting stopped, that raised hands are about to stop the exercise, or that they have
// drifted off to one side (behind the corner cards).
const SAFETY = [
  "I can’t see you",
  "Keep both hands up",
  "Go back to your spot",
  "Count paused",
  "Checking your movement",
  "Step back to the middle",
  "Lift your left",
  "Lift your right",
];

/** After a counted one the message is just the number, which the count already shows: say something kind instead. */
function captionText(message, total) {
  if (!/^\d+$/.test(message)) return onScreen(message);
  const n = Number(message);
  if (n === total - 1) return "One more";
  if (total >= 6 && n === Math.ceil(total / 2)) return "Halfway there";
  return "Good";
}

/** Coaching status, only when there is something to say: short, and large enough to read from across the room. */
function Notes({ coachState, requireAssessment }) {
  const note =
    coachState?.status === "unavailable"
      ? coachState.reason === "assessment_timeout"
        ? "Count on hold. Checking is taking too long."
        : requireAssessment
          ? "Count on hold. Form checking is unavailable."
          : "Form tips are off. Your reps still count."
      : coachState?.status === "coaching_unavailable"
        ? "Form tips are off. Only checked reps count."
        : ["checking", "awaiting_completed_rep", "assessment_blocked"].includes(coachState?.status)
          ? coachState.message
          : coachState?.status === "ready" && coachState.reference_reps_used < coachState.reference_reps_required
            ? requireAssessment
              ? "Learning your movement first"
              : "Form tips need a clear recording. Your reps still count."
            : null;
  if (!note) return null;
  return (
    <p
      role="status"
      aria-busy={coachState?.status === "checking" || undefined}
      className="rounded-control border-4 border-ink bg-ground px-5 py-3 text-[clamp(1.5rem,4.5vh,2.75rem)] font-bold leading-[1.1] text-ink [text-wrap:balance]"
    >
      {note}
    </p>
  );
}
