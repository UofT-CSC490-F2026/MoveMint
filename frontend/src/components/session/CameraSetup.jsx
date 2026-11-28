import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import { useFullScreenLayout } from "../AppShell.jsx";
import CameraView from "./CameraView.jsx";
import ReadAloudButton from "./ReadAloudButton.jsx";
import SoundToggle from "./SoundToggle.jsx";
import { ArrowIcon, CameraIcon, CheckIcon, ClearSpaceIcon, LockIcon } from "../Icons.jsx";
import SessionHelpButton from "./SessionHelp.jsx";
import { DARK_LEVEL, TOO_DARK, checkFraming, measureBrightness, spotOf, stoodStill } from "../../lib/framing.js";
import { speak, stopSpeaking } from "../../lib/speech.js";

const SEEN_HOLD_MS = 1500; // the body must be in place and still this long before we confirm
const SETTLE_MS = 800; // a new instruction must hold this long before it replaces the one on screen
const REPEAT_MS = 8000; // repeat an unchanged instruction aloud this often (the patient is across the room)
const ADVANCE_MS = 2500; // after "I can see you", move on to the count-in
const LIGHT_CHECK_MS = 1000;

/**
 * Step 2 of a session. Explains the camera before the browser asks for it, then guides the
 * patient into place and confirms "I can see you" hands-free, then moves on by itself.
 * leaveLabel: where tap-to-count isn't an option (a baseline in clinic), the way out says this instead.
 * onBack (optional): a Back button to the step before (the safety check in a session).
 */
export default function CameraSetup({ exercise, stepLabel, camera, onReady, onManual, onBack, leaveLabel }) {
  const { preload } = camera;
  useEffect(() => {
    preload().catch(() => {}); // a failure here is shown when the camera starts
  }, [preload]);

  if (camera.status === "error") {
    return (
      <CameraProblem problem={camera.problem} onRetry={camera.start} onManual={onManual} onBack={onBack} leaveLabel={leaveLabel} />
    );
  }
  if (camera.status === "ready") {
    return (
      <FindYourSpot
        exercise={exercise}
        stepLabel={stepLabel}
        camera={camera}
        onReady={onReady}
        onManual={onManual}
        onBack={onBack}
        leaveLabel={leaveLabel}
      />
    );
  }
  return (
    <Explain
      exercise={exercise}
      stepLabel={stepLabel}
      starting={camera.status === "starting"}
      onStart={camera.start}
      onManual={onManual}
      onBack={onBack}
      leaveLabel={leaveLabel}
    />
  );
}

/** The Back button, when the flow offers one. */
function BackButton({ onBack }) {
  if (!onBack) return null;
  return (
    <Button variant="secondary" onClick={onBack}>
      Back
    </Button>
  );
}

const EXPLAIN_TEXT = [
  "Next, your camera.",
  "The camera lets MoveMint count your movements and tell you how you are doing.",
  "The video stays on this computer. It is never saved or sent.",
  "Only the positions of your joints are sent to your care team.",
  "Put the laptop on a table. Stand 2 to 3 big steps back, with your chair beside you.",
  "When you press Turn on camera, your browser will ask to use it. Choose Allow.",
].join(" ");

function Explain({ exercise, stepLabel, starting, onStart, onManual, onBack, leaveLabel }) {
  return (
    <section aria-labelledby="camera-heading" className="flex flex-col gap-6 md:gap-8">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <h1 id="camera-heading" className="text-display font-bold tracking-[-0.02em]">
            Next, your camera
          </h1>
          <p className="mt-2 text-lead text-ink-soft">
            {exercise.name} · {stepLabel}
          </p>
        </header>
        <ReadAloudButton text={EXPLAIN_TEXT} />
      </div>

      <div className="grid items-center gap-8 lg:grid-cols-2 lg:gap-12">
        <div className="flex flex-col gap-5">
          <p className="text-lead [text-wrap:pretty]">
            The camera lets MoveMint count your movements and tell you how you are doing.
          </p>
          <ul className="flex flex-col gap-3">
            <li className="flex items-start gap-3">
              <LockIcon className="size-8 shrink-0 text-mint" />
              <span className="[text-wrap:pretty]">The video stays on this computer. It is never saved or sent.</span>
            </li>
            <li className="flex items-start gap-3">
              <LockIcon className="size-8 shrink-0 text-mint" />
              <span className="[text-wrap:pretty]">Only the positions of your joints are sent to your care team.</span>
            </li>
          </ul>
          <p className="font-bold [text-wrap:pretty]">Your browser will ask to use the camera. Choose “Allow”.</p>
        </div>
        <figure className="m-0">
          <SetupPicture className="mx-auto max-h-56 w-full" />
          <figcaption className="mt-3 text-body text-ink-soft [text-wrap:pretty]">
            Put the laptop on a table. Stand 2 to 3 big steps back, with your chair beside you.
          </figcaption>
        </figure>
      </div>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button size="hero" onClick={onStart} disabled={starting} className="justify-between! sm:min-w-[24rem]">
          <span className="flex items-center gap-4" aria-live="polite">
            <CameraIcon className="size-10 shrink-0" />
            {starting ? "Starting camera…" : "Turn on camera"}
          </span>
          <ArrowIcon className="size-10 shrink-0" />
        </Button>
        <div className="flex flex-wrap gap-4">
          <Button variant="secondary" onClick={onManual}>
            {leaveLabel ?? "I can’t use a camera"}
          </Button>
          <BackButton onBack={onBack} />
        </div>
      </div>
    </section>
  );
}

/** Side view: laptop on a table, the patient a few steps back, chair beside them. */
function SetupPicture({ className = "" }) {
  return (
    <svg
      viewBox="0 0 400 214"
      className={className}
      role="img"
      aria-label="A laptop on a table, and a person standing a few steps back with a chair beside them"
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {/* floor */}
      <path d="M10 180H390" className="text-ink-soft" strokeWidth="4" />
      {/* table and laptop */}
      <g className="text-ink" strokeWidth="7">
        <path d="M18 112H116M30 112V180M104 112V180" />
        <path d="M40 106H92M92 106L104 66" />
      </g>
      {/* what the camera sees */}
      <path d="M108 78L262 24M108 78L262 178" className="text-ink-soft" strokeWidth="3" strokeDasharray="7 8" />
      {/* distance: 2 to 3 big steps */}
      <path d="M126 200H262M136 192l-10 8 10 8M252 192l10 8-10 8" className="text-mint" strokeWidth="5" />
      {/* person standing */}
      <g className="text-mint" strokeWidth="9">
        <circle cx="296" cy="48" r="14" fill="currentColor" stroke="none" />
        <path d="M296 70V122" strokeWidth="15" />
        <path d="M294 80L278 118M298 80L314 118" />
        <path d="M292 122L286 178M300 122L306 178" />
      </g>
      {/* chair beside them */}
      <path d="M362 96V178M338 140H362M338 140V178" className="text-ink" strokeWidth="7" />
    </svg>
  );
}

const INITIAL = { ok: false, code: "start", message: "Step back and stand in the outline" };

function FindYourSpot({ exercise, stepLabel, camera, onReady, onManual, onBack, leaveLabel }) {
  const [status, setStatus] = useState(INITIAL);
  const [confirmed, setConfirmed] = useState(false);
  // While Help is open nothing moves on: no "I can see you", no spoken instructions, no count-in.
  const [helpOpen, setHelpOpen] = useState(false);
  const helpOpenRef = useRef(false);
  helpOpenRef.current = helpOpen;
  const headingRef = useRef(null);
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;
  const { subscribe, videoRef, stop } = camera;

  useFullScreenLayout();
  useEffect(() => headingRef.current?.focus(), []);

  // Read the pose on every frame, but only change the message once a new one has settled.
  useEffect(() => {
    let pending = null;
    let pendingSince = 0;
    let shown = INITIAL.code;
    let okSince = null;
    let stillFrom = null;
    let lastLightCheck = -Infinity;
    let dark = false;
    let done = false;
    return subscribe((result, now) => {
      if (done) return;
      if (helpOpenRef.current) {
        okSince = null; // once Help closes, they are seen standing still afresh
        return;
      }
      if (now - lastLightCheck > LIGHT_CHECK_MS) {
        lastLightCheck = now;
        dark = measureBrightness(videoRef.current) < DARK_LEVEL;
      }
      let framing = checkFraming(result);
      if (!framing.ok && dark) framing = TOO_DARK;

      if (framing.code !== pending) {
        pending = framing.code;
        pendingSince = now;
      }
      if (framing.code !== shown && now - pendingSince >= SETTLE_MS) {
        shown = framing.code;
        setStatus(framing);
      }
      const here = framing.ok ? spotOf(result.landmarks[0]) : null;
      if (!here || !stillFrom || !stoodStill(stillFrom, here)) {
        // Not in place yet, or still walking in: start waiting again.
        okSince = framing.ok ? now : null;
        stillFrom = here;
      }
      if (okSince !== null && now - okSince >= SEEN_HOLD_MS) {
        done = true;
        setConfirmed(true);
      }
    });
  }, [subscribe, videoRef]);

  // Speak each new message, then repeat it while nothing changes.
  const message = confirmed ? "I can see you. Get ready to start." : status.message;
  useEffect(() => {
    // "I can see you" is shown at once but spoken only when confirmed, so it is not said twice.
    if (helpOpen || (status.ok && !confirmed)) return undefined;
    speak(message);
    if (confirmed) return undefined;
    const timer = setInterval(() => speak(message), REPEAT_MS);
    return () => clearInterval(timer);
  }, [message, confirmed, status.ok, helpOpen]);

  useEffect(() => {
    if (!confirmed || helpOpen) return undefined;
    const timer = setTimeout(() => onReadyRef.current(), ADVANCE_MS);
    return () => clearTimeout(timer);
  }, [confirmed, helpOpen]);

  useEffect(() => stopSpeaking, []);

  const good = confirmed || status.ok;

  return (
    // Full window: a slim top row (title and controls), the camera as large as the height allows,
    // and the instruction underneath it so it never covers the head or feet.
    <section aria-labelledby="spot-heading" className="flex min-h-0 flex-1 flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-x-8 gap-y-3">
        <header className="flex flex-wrap items-baseline gap-x-4">
          <h1 id="spot-heading" ref={headingRef} tabIndex={-1} className="text-title font-bold outline-none">
            Find your spot
          </h1>
          <p className="text-lead text-ink-soft">
            {exercise.name} · {stepLabel}
          </p>
        </header>
        <div className="flex flex-wrap gap-3">
          <SoundToggle />
          <Button variant="secondary" onClick={stop}>
            Turn camera off
          </Button>
          <SessionHelpButton step="camera" onOpen={() => setHelpOpen(true)} onClose={() => setHelpOpen(false)} />
          <BackButton onBack={onBack} />
        </div>
      </div>

      {/* Sized from this box: as wide as it can be while the whole 16:9 picture still fits in the height. */}
      <div className="flex min-h-56 flex-1 items-center justify-center [container-type:size]">
        <CameraView camera={camera} guide good={good} className="w-[min(100cqw,calc(100cqh*16/9))]" />
      </div>

      <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
        <div
          aria-live="polite"
          className={[
            "flex min-w-[min(100%,28rem)] flex-1 items-center gap-4 rounded-control px-6 py-4",
            good ? "bg-mint text-ground" : "border-4 border-ink bg-ground text-ink",
          ].join(" ")}
        >
          {good ? (
            <CheckIcon className="size-12 shrink-0" />
          ) : (
            <ClearSpaceIcon className="size-12 shrink-0 text-mint" />
          )}
          <p className="text-display font-bold tracking-[-0.02em] [text-wrap:balance]">
            {confirmed ? "I can see you. Get ready…" : status.message}
          </p>
        </div>
        <div className="flex flex-col gap-1">
          <p className="text-body text-ink-soft">Stand 2 to 3 big steps back.</p>
          <button
            type="button"
            onClick={onManual}
            className="min-h-14 self-start text-body font-bold text-ink underline underline-offset-4"
          >
            {leaveLabel ?? "Use tap-to-count instead"}
          </button>
        </div>
      </div>
    </section>
  );
}

const PROBLEMS = {
  denied: {
    title: "The camera is blocked",
    steps: [
      "Click the camera symbol at the top of the browser, next to the web address.",
      "Choose “Allow”.",
      "Press “Try again”.",
    ],
  },
  notfound: {
    title: "We could not find a camera",
    steps: ["Check that your camera is plugged in, or that your laptop has one.", "Press “Try again”."],
  },
  inuse: {
    title: "Another app is using the camera",
    steps: ["Close Zoom, FaceTime, Teams or any other video app.", "Press “Try again”."],
  },
  lost: {
    title: "The camera stopped",
    steps: ["Check that the camera is still plugged in.", "Press “Try again”."],
  },
  model: {
    title: "Body tracking did not load",
    steps: ["Check that your internet is on.", "Press “Try again”."],
  },
  unsupported: {
    title: "This browser cannot use the camera",
    steps: ["Open MoveMint in Chrome, Edge or Safari instead."],
  },
  unknown: {
    title: "The camera did not start",
    steps: ["Press “Try again”.", "If it still does not work, ask someone to help, or use tap-to-count."],
  },
};

function CameraProblem({ problem, onRetry, onManual, onBack, leaveLabel }) {
  const { title, steps } = PROBLEMS[problem] ?? PROBLEMS.unknown;
  const canRetry = problem !== "unsupported";
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);

  return (
    <section role="alert" aria-labelledby="problem-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <h1
        id="problem-heading"
        ref={headingRef}
        tabIndex={-1}
        className="text-display font-bold tracking-[-0.02em] outline-none [text-wrap:balance]"
      >
        {title}
      </h1>
      <ol className="flex flex-col gap-4">
        {steps.map((text, index) => (
          <li key={text} className="flex items-start gap-4 text-lead">
            <span
              aria-hidden="true"
              className="tabular flex size-12 shrink-0 items-center justify-center rounded-full bg-mint-pale font-bold text-mint"
            >
              {index + 1}
            </span>
            <span className="pt-1.5 [text-wrap:pretty]">{text}</span>
          </li>
        ))}
      </ol>
      {!leaveLabel && (
        <p className="text-body text-ink-soft">You can also exercise without the camera and count by tapping.</p>
      )}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {canRetry && (
          <Button size="hero" onClick={onRetry} className="sm:min-w-[20rem]">
            Try again
          </Button>
        )}
        <div className="flex flex-wrap gap-4">
          <Button variant={canRetry ? "secondary" : "primary"} size={canRetry ? "large" : "hero"} onClick={onManual}>
            {leaveLabel ?? "Use tap-to-count instead"}
          </Button>
          <BackButton onBack={onBack} />
        </div>
      </div>
    </section>
  );
}
