import { useEffect } from "react";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";
import { cameraInstruction } from "@/data/exercises.js";
import { cameraSetup } from "@/lib/pose/counters/index.js";
import Button from "@/components/ui/Button.jsx";
import ReadAloudButton from "@/components/session/ReadAloudButton.jsx";
import { ArrowIcon, CameraIcon, LockIcon } from "@/components/ui/Icons.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { BackButton } from "@/components/session/BackButton.jsx";
import { FindYourSpot } from "@/components/session/FindYourSpot.jsx";
import { CameraProblem } from "@/components/session/CameraProblem.jsx";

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
      <CameraProblem
        problem={camera.problem}
        onRetry={camera.start}
        onManual={onManual}
        onBack={onBack}
        leaveLabel={leaveLabel}
      />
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

const SETTINGS_LINE =
  "During the exercise your camera fills the screen. To turn the words on screen or the sound on or off, go to Settings, then How MoveMint looks.";

/** Where the joint positions go: to the care team, or (a free account) only to MoveMint, to count and coach. */
const jointsLine = (hasCareTeam) =>
  hasCareTeam
    ? "Only the positions of your joints are sent to your care team."
    : "Only the positions of your joints are sent to MoveMint, to count and coach you.";

const explainText = (exercise, hasCareTeam) =>
  [
    "Next, your camera.",
    "The camera lets MoveMint count your movements and tell you how you are doing.",
    "The video stays on this computer. It is never saved or sent.",
    jointsLine(hasCareTeam),
    `Put the laptop on a table. Stand 2 to 3 big steps back, about 2 metres, ${cameraSetup(exercise).place}.`,
    cameraInstruction(exercise),
    "When you press Turn on camera, your browser will ask to use it. Choose Allow.",
    SETTINGS_LINE,
  ]
    .filter(Boolean)
    .join(" ");

function Explain({ exercise, stepLabel, starting, onStart, onManual, onBack, leaveLabel }) {
  const hasCareTeam = useHasCareTeam();
  const setup = cameraSetup(exercise);
  return (
    <section aria-labelledby="camera-heading" className="flex flex-col gap-6 md:gap-8">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <PageTitle id="camera-heading">Next, your camera</PageTitle>
          <p className="mt-2 text-lead text-ink-soft">
            {exercise.name} · {stepLabel}
          </p>
        </header>
        <ReadAloudButton text={explainText(exercise, hasCareTeam)} />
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
              <span className="[text-wrap:pretty]">{jointsLine(hasCareTeam)}</span>
            </li>
          </ul>
          <p className="font-bold [text-wrap:pretty]">Your browser will ask to use the camera. Choose “Allow”.</p>
        </div>
        <figure className="m-0">
          <SetupPicture chair={setup.chair} supportName={setup.supportName} className="mx-auto max-h-56 w-full" />
          <figcaption className="mt-3 text-body text-ink-soft [text-wrap:pretty]">
            Put the laptop on a table. Stand 2 to 3 big steps back (about 2 metres), {setup.place}.{" "}
            {cameraInstruction(exercise)}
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

/**
 * Side view: laptop on a table, the patient a few steps back, and their chair or support ("behind" or "beside"
 * them) if the exercise uses one. It is drawn as a chair; the words say what it is (supportName).
 */
function SetupPicture({ chair = null, supportName = null, className = "" }) {
  return (
    <svg
      viewBox="0 0 400 214"
      className={className}
      role="img"
      aria-label={`A laptop on a table, and a person standing a few steps back${chair ? ` with a ${supportName ?? "chair"} ${chair} them` : ""}`}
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
