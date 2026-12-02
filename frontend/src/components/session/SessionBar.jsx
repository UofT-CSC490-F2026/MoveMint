import Button from "@/components/ui/Button.jsx";
import Pictogram from "@/components/ui/Pictogram.jsx";
import { PauseIcon, PlayIcon, StopIcon } from "@/components/ui/Icons.jsx";
import SessionHelpButton from "@/components/session/SessionHelp.jsx";

/**
 * Top of every exercise screen: what they are doing, and the controls that are always there.
 * Pause, Stop and "I feel unwell" never move and never hide. Stop and "I feel unwell" are the
 * only vermilion buttons, because vermilion always means stop.
 * onBack (optional): shown last, only before anything has been counted, to return to the step before.
 * helpStep: which step's Help popup to show ("live" | "manual" | "rest"); onHelp pauses the screen when it opens.
 * onManual (optional, camera exercise): "Count by tapping instead" inside the Help popup.
 */
export default function SessionBar({
  exercise,
  subtitle,
  headingRef,
  paused,
  onPause,
  onStop,
  onUnwell,
  onBack,
  helpStep,
  onHelp,
  onManual,
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-8 gap-y-3">
      <header className="flex items-center gap-4">
        <Pictogram name={exercise.pictogram} className="size-14 shrink-0 text-mint" />
        <div>
          <h1 ref={headingRef} tabIndex={-1} className="text-title font-bold outline-none">
            {exercise.name}
          </h1>
          <p className="text-lead text-ink-soft">{subtitle}</p>
        </div>
      </header>
      <div className="flex flex-wrap gap-3">
        <Button variant="secondary" onClick={onPause}>
          {paused ? <PlayIcon className="size-7" /> : <PauseIcon className="size-7" />}
          {paused ? "Carry on" : "Pause"}
        </Button>
        <Button variant="danger" onClick={onStop}>
          <StopIcon className="size-7" />
          Stop
        </Button>
        <Button variant="danger" onClick={onUnwell}>
          I feel unwell
        </Button>
        <SessionHelpButton
          step={helpStep}
          kind={exercise.kind}
          onOpen={onHelp}
          onUnwell={onUnwell}
          onManual={onManual}
        />
        {onBack && (
          <Button variant="secondary" onClick={onBack}>
            Back
          </Button>
        )}
      </div>
    </div>
  );
}
