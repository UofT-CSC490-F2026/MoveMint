import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import SessionBar from "./SessionBar.jsx";
import SoundToggle from "./SoundToggle.jsx";
import { useFullScreenLayout } from "../AppShell.jsx";
import { ArrowIcon, CameraIcon } from "../Icons.jsx";
import { ConfirmStop } from "./TapToCount.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";

const BIG_NUMBER = "tabular text-[clamp(4.5rem,18vh,10rem)] font-bold leading-none tracking-[-0.03em]";

/**
 * Rest between sets: a countdown, then "Ready when you are". The next set never starts by itself:
 * it starts when they press "I'm ready" (they can press it sooner). Pause holds the countdown; Stop
 * ends the exercise and keeps what they did; "I feel unwell" is always there.
 */
export default function RestBetweenSets({ exercise, seconds, nextLabel, subtitle, cameraOn, onReady, onStop, onUnwell }) {
  useFullScreenLayout();
  const [left, setLeft] = useState(seconds);
  const [paused, setPaused] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const headingRef = useRef(null);
  const readyRef = useRef(null);

  useEffect(() => {
    headingRef.current?.focus();
    speak(`Well done. Rest for ${seconds} seconds. Sit down if you need to.`);
    return stopSpeaking;
  }, [seconds]);

  useEffect(() => {
    if (paused || confirmingStop || left <= 0) return undefined;
    const timer = setTimeout(() => {
      const next = left - 1;
      setLeft(next);
      if (next === 0) {
        speak(`Ready when you are. ${nextLabel}.`);
        readyRef.current?.focus();
      }
    }, 1000);
    return () => clearTimeout(timer);
  }, [left, paused, confirmingStop, nextLabel]);

  return (
    <section aria-labelledby="exercise-heading" className="flex min-h-0 flex-1 flex-col gap-6">
      <SessionBar
        exercise={exercise}
        subtitle={subtitle}
        headingRef={headingRef}
        paused={paused}
        onPause={() => setPaused((value) => !value)}
        helpStep="rest"
        onHelp={() => setPaused(true)}
        onStop={() => setConfirmingStop(true)}
        onUnwell={() => {
          stopSpeaking();
          onUnwell();
        }}
      />
      {confirmingStop ? (
        <ConfirmStop onStop={onStop} onKeepGoing={() => setConfirmingStop(false)} />
      ) : (
        <>
          <div className="grid flex-1 items-center gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <p aria-live="polite" className="flex flex-wrap items-baseline gap-x-5 text-ink">
              {left > 0 ? (
                <>
                  <span className={BIG_NUMBER}>{left}</span>
                  <span className="text-display font-bold">{paused ? "seconds (paused)" : "seconds of rest"}</span>
                </>
              ) : (
                <span className="text-display font-bold">Ready when you are</span>
              )}
            </p>
            <div className="flex flex-col gap-4">
              <p className="text-lead [text-wrap:pretty]">Rest. Sit down if you need to, and have a sip of water.</p>
              <p className="text-body text-ink-soft [text-wrap:pretty]">
                Next: {nextLabel}. It starts when you press “I’m ready”.
              </p>
              {cameraOn && (
                <p className="flex items-center gap-3 text-body font-bold">
                  <CameraIcon className="size-8 shrink-0" />
                  The camera is still on, ready for the next set. Nothing is recorded while you rest.
                </p>
              )}
            </div>
          </div>
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <Button ref={readyRef} size="hero" onClick={onReady} className="justify-between! sm:min-w-[24rem]">
              <span>I’m ready</span>
              <ArrowIcon className="size-10 shrink-0" />
            </Button>
            <SoundToggle />
          </div>
        </>
      )}
    </section>
  );
}
