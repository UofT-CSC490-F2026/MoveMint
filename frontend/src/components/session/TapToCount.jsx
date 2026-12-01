import { useEffect, useRef, useState } from "react";
import SessionBar from "@/components/session/SessionBar.jsx";
import { useFullScreenLayout } from "@/components/layout/AppShell.jsx";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import { CARRY_ON, PAUSED } from "@/lib/speech/spokenLines.js";
import { RepsPanel } from "@/components/session/RepsPanel.jsx";
import { HoldPanel } from "@/components/session/HoldPanel.jsx";
import { Paused } from "@/components/session/Paused.jsx";
import { ConfirmStop } from "@/components/session/ConfirmStop.jsx";

// Readable from across the room; at least the 72px signage size, bigger when the window allows.

/**
 * The exercise screen without a camera, for one part of the session: one set, on one side (or both
 * feet, for exercises that aren't done on each side). Reps: the patient (or a helper) taps, or presses
 * the space bar, once per repetition. Holds: a count-in, then a timer. The session page goes through
 * the parts in order (lib/prescription.js sessionParts), with a rest between sets. Used for exercises
 * with no camera counter, and when the camera cannot be used.
 *
 * part: { set, side }. partLabel: "Set 1 of 2 · Left side" (empty with one set and no side).
 * nextLabel: the button when this part is done ("Next: right side", "Next: set 2", "Finish").
 * onFinish(result, stoppedEarly): result is { side, reps, seconds, startedAt, endedAt } for this part.
 * onUnwell(result): the same, so far.
 * onBack (optional): back to the step before; offered only until a rep or second has been counted.
 */
export default function TapToCount({
  exercise,
  target,
  part,
  partLabel,
  nextLabel,
  isLast,
  stepLabel,
  onFinish,
  onUnwell,
  onBack,
}) {
  useFullScreenLayout();
  const side = part.side;
  const [current, setResult] = useState({ side, reps: 0, seconds: 0 });
  const [paused, setPaused] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const startedAt = useRef(new Date().toISOString());
  const headingRef = useRef(null);

  useEffect(() => headingRef.current?.focus(), []);
  useEffect(() => stopSpeaking, []);

  const setCurrent = (change) => setResult((result) => ({ ...result, ...change }));
  const soFar = () => ({ ...current, startedAt: startedAt.current, endedAt: new Date().toISOString() });

  const finish = (stoppedEarly) => {
    stopSpeaking();
    onFinish(soFar(), stoppedEarly);
  };

  const togglePause = () => {
    setConfirmingStop(false);
    if (paused) {
      setPaused(false);
      speak(CARRY_ON);
    } else {
      setPaused(true);
      speak(PAUSED);
    }
  };

  const askStop = () => {
    setPaused(true);
    setConfirmingStop(true);
  };

  const subtitle = [partLabel, stepLabel].filter(Boolean).join(" · ");
  const Panel = exercise.kind === "hold" ? HoldPanel : RepsPanel;

  return (
    <section aria-labelledby="exercise-heading" className="flex min-h-0 flex-1 flex-col gap-6">
      <SessionBar
        exercise={exercise}
        subtitle={subtitle}
        headingRef={headingRef}
        paused={paused}
        onPause={togglePause}
        helpStep="manual"
        onHelp={() => setPaused(true)}
        onStop={askStop}
        onUnwell={() => {
          stopSpeaking();
          onUnwell(soFar());
        }}
        onBack={
          onBack && !current.reps && !current.seconds
            ? () => {
                stopSpeaking();
                onBack();
              }
            : undefined
        }
      />

      {confirmingStop ? (
        <ConfirmStop
          onStop={() => finish(true)}
          onKeepGoing={() => {
            setConfirmingStop(false);
            setPaused(false);
          }}
        />
      ) : paused ? (
        <Paused kind={exercise.kind} onCarryOn={togglePause} />
      ) : (
        <Panel
          exercise={exercise}
          target={target}
          side={side}
          result={current}
          onChange={setCurrent}
          isLast={isLast}
          nextLabel={nextLabel}
          onNext={() => finish(false)}
        />
      )}
    </section>
  );
}
