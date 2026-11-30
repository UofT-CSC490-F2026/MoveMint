import { useEffect, useRef, useState } from "react";
import { cameraInstruction } from "@/data/exercises.js";
import { cameraSetup } from "@/lib/counters/index.js";
import Button from "@/components/Button.jsx";
import { useFullScreenLayout } from "@/components/AppShell.jsx";
import ReadAloudButton from "@/components/session/ReadAloudButton.jsx";
import { CameraOn, Caption, Corner, FullScreen } from "@/components/session/FullScreen.jsx";
import { ArrowIcon, CameraIcon, LockIcon } from "@/components/Icons.jsx";
import SessionHelpButton from "@/components/session/SessionHelp.jsx";
import { DARK_LEVEL, TOO_DARK, checkFraming, measureBrightness, spotOf, stoodStill } from "@/lib/framing.js";
import { speak, stopSpeaking } from "@/lib/speech.js";
import { onScreen } from "@/lib/onScreen.js";

const SEEN_HOLD_MS = 1500; // the body must be in place and still this long before we confirm
const SETTLE_MS = 800; // a new instruction must hold this long before it replaces the one on screen
const REPEAT_MS = 8000; // repeat an unchanged instruction aloud this often (the patient is across the room)
const START_IN_S = 3; // after "I can see you", count 3, 2, 1 on screen, then move on to the count-in
const TIP_KEY = "movemint.tip.screenSettings"; // the "you can change this screen in Settings" tip, shown once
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

const SETTINGS_LINE =
  "During the exercise your camera fills the screen. To turn the words on screen or the sound on or off, go to Settings, then How MoveMint looks.";

const explainText = (exercise) =>
  [
    "Next, your camera.",
    "The camera lets MoveMint count your movements and tell you how you are doing.",
    "The video stays on this computer. It is never saved or sent.",
    "Only the positions of your joints are sent to your care team.",
    `Put the laptop on a table. Stand 2 to 3 big steps back, about 2 metres, ${cameraSetup(exercise).place}.`,
    cameraInstruction(exercise),
    "When you press Turn on camera, your browser will ask to use it. Choose Allow.",
    SETTINGS_LINE,
  ]
    .filter(Boolean)
    .join(" ");

function Explain({ exercise, stepLabel, starting, onStart, onManual, onBack, leaveLabel }) {
  const setup = cameraSetup(exercise);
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
        <ReadAloudButton text={explainText(exercise)} />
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
          <SetupPicture chair={setup.chair} className="mx-auto max-h-56 w-full" />
          <figcaption className="mt-3 text-body text-ink-soft [text-wrap:pretty]">
            Put the laptop on a table. Stand 2 to 3 big steps back (about 2 metres), {setup.place}.
            {" "}{cameraInstruction(exercise)}
          </figcaption>
          <p className="mt-3 text-body [text-wrap:pretty]">{SETTINGS_LINE}</p>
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

/** Side view: laptop on a table, the patient a few steps back, and their chair ("behind" or "beside" them) if the exercise uses one. */
function SetupPicture({ chair = null, className = "" }) {
  return (
    <svg
      viewBox="0 0 400 214"
      className={className}
      role="img"
      aria-label={`A laptop on a table, and a person standing a few steps back${chair ? ` with a chair ${chair} them` : ""}`}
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
        {/* hinge at the back (left), so the screen faces the person */}
        <path d="M52 106H104M52 106L40 66" />
      </g>
      {/* what the camera sees, from the top of the screen */}
      <path d="M48 70L262 24M48 70L262 178" className="text-ink-soft" strokeWidth="3" strokeDasharray="7 8" />
      {/* distance: 2 to 3 big steps */}
      <path d="M126 200H262M136 192l-10 8 10 8M252 192l10 8-10 8" className="text-mint" strokeWidth="5" />
      {/* chair behind them: further from the camera, its seat facing their back */}
      {chair === "behind" && <path d="M352 96V178M326 140H352M326 140V178" className="text-ink-soft" strokeWidth="7" />}
      {/* chair beside them: the same distance from the camera, so it sits behind them in this side view */}
      {chair === "beside" && <path d="M318 96V178M294 140H318M294 140V178" className="text-ink-soft" strokeWidth="7" />}
      {/* person standing */}
      <g className="text-mint" strokeWidth="9">
        <circle cx="296" cy="48" r="14" fill="currentColor" stroke="none" />
        <path d="M296 70V122" strokeWidth="15" />
        <path d="M294 80L278 118M298 80L314 118" />
        <path d="M292 122L286 178M300 122L306 178" />
      </g>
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
  const [startIn, setStartIn] = useState(START_IN_S);
  const [tip] = useState(() => {
    try {
      return localStorage.getItem(TIP_KEY) !== "seen";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    // "I can see you" is shown at once but spoken only when confirmed, so it is not said twice.
    if (helpOpen || (status.ok && !confirmed)) return undefined;
    speak(message);
    if (confirmed) return undefined;
    const timer = setInterval(() => speak(message), REPEAT_MS);
    return () => clearInterval(timer);
  }, [message, confirmed, status.ok, helpOpen]);

  // "Starting in 3, 2, 1" on screen, then on to the count-in. Help holds it.
  const startInRef = useRef(START_IN_S);
  useEffect(() => {
    if (!confirmed || helpOpen) return undefined;
    const timer = setInterval(() => {
      startInRef.current -= 1;
      if (startInRef.current > 0) setStartIn(startInRef.current);
      else {
        clearInterval(timer);
        onReadyRef.current();
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [confirmed, helpOpen]);

  // The settings tip shows once, the first time they are seen in place.
  useEffect(() => {
    if (!confirmed || !tip) return;
    try {
      localStorage.setItem(TIP_KEY, "seen");
    } catch {
      // private window: it may show again next time
    }
  }, [confirmed, tip]);

  useEffect(() => stopSpeaking, []);

  const good = confirmed || status.ok;

  return (
    // Full window: the camera fills it, and the words, the controls and how far away they are sit in the corners.
    <section aria-labelledby="spot-heading" className="flex min-h-0 flex-1 flex-col">
      <h1 id="spot-heading" ref={headingRef} tabIndex={-1} className="sr-only">
        Find your spot. {exercise.name}, {stepLabel}
      </h1>
      <FullScreen camera={camera} guide good={good}>
        <Corner at="top-left" card={false} className="flex flex-col items-start gap-3">
          <Caption tone={good ? "good" : "adjust"} live="polite">
            {confirmed ? (
              <>
                <span className="block text-[clamp(1.75rem,5vh,3rem)]">I can see you. Starting in</span>
                <span className="tabular block text-[clamp(4.5rem,16vh,9rem)] leading-[0.9]">{startIn}</span>
              </>
            ) : (
              onScreen(status.message)
            )}
          </Caption>
          {confirmed && tip && (
            <p className="rounded-control border-4 border-ink bg-ground px-4 py-2 text-lead font-bold text-ink [text-wrap:pretty]">
              You can change how this screen looks in Settings.
            </p>
          )}
        </Corner>

        <Corner at="top-right" card={false} className="flex flex-wrap justify-end gap-3">
          <SessionHelpButton
            step="camera"
            onOpen={() => setHelpOpen(true)}
            onClose={() => setHelpOpen(false)}
            onManual={onManual}
          />
          <BackButton onBack={onBack} />
        </Corner>

        <DistanceMeter code={confirmed ? "ok" : status.code} />

        <Corner at="bottom-right" className="flex flex-col items-start gap-1">
          <CameraOn />
          <button type="button" onClick={stop} className="min-h-12 text-body font-bold text-ink underline underline-offset-4">
            Turn camera off
          </button>
          <button type="button" onClick={onManual} className="min-h-12 text-body font-bold text-ink underline underline-offset-4">
            {leaveLabel ?? "Use tap-to-count instead"}
          </button>
        </Corner>
      </FullScreen>
    </section>
  );
}

// Which framing problems mean "too close" or "too far" (lib/framing.js codes).
const DISTANCE = { close: "close", head: "close", feet: "close", far: "far", ok: "ok" };
const DISTANCE_STEPS = [
  { id: "close", label: "Too close" },
  { id: "ok", label: "Just right" },
  { id: "far", label: "Too far" },
];

/** Bottom left: how far away they are, readable from across the room. Nothing lit when it isn't about distance. */
function DistanceMeter({ code }) {
  const at = DISTANCE[code] ?? null;
  return (
    <Corner at="bottom-left" aria-hidden="true" className="flex gap-2 px-3! py-3!">
      {DISTANCE_STEPS.map(({ id, label }) => {
        const on = id === at;
        return (
          <span
            key={id}
            className={[
              "flex min-w-[clamp(4.5rem,8vw,7.5rem)] flex-col items-center justify-center rounded-marker border-4 px-3 py-2 text-center",
              "text-[clamp(1.25rem,3.6vh,2rem)] font-bold leading-tight",
              on ? (id === "ok" ? "border-mint bg-mint text-ground" : "border-ink bg-ink text-ground") : "border-ink-soft border-dashed text-ink-soft",
            ].join(" ")}
          >
            {label}
            {on && id === "close" && <span className="text-[0.75em]">Step back</span>}
            {on && id === "far" && <span className="text-[0.75em]">Come closer</span>}
          </span>
        );
      })}
    </Corner>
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
  graphics: {
    title: "Body tracking is unavailable in this browser",
    steps: ["Open your browser settings and turn on graphics acceleration.",
      "Close and reopen the browser, then try again.",
      "If it still does not work, try Chrome or Edge, or use tap-to-count."],
  },
  tracking: {
    title: "Body tracking stopped",
    steps: ["Press “Try again” to restart body tracking.",
      "If it stops again, turn on graphics acceleration in your browser settings and restart the browser.",
      "You can also use tap-to-count."],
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
