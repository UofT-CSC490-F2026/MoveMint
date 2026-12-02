import { useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import SessionBar from "@/components/session/SessionBar.jsx";
import SoundToggle from "@/components/session/SoundToggle.jsx";
import { useFullScreenLayout } from "@/components/layout/AppShell.jsx";
import { ArrowIcon, RaiseHandIcon } from "@/components/ui/Icons.jsx";
import CameraView from "@/components/session/CameraView.jsx";
import { ConfirmStop } from "@/components/session/ConfirmStop.jsx";
import { AdSlot } from "@/components/session/AdSlot.jsx";
import { createHandStop, handRaised } from "@/lib/pose/handStop.js";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import BigNumber from "@/components/ui/BigNumber.jsx";

/**
 * Rest between sets: a countdown, then "Ready when you are". The next set never starts by itself:
 * it starts when they press "I'm ready" (they can press it sooner). Pause holds the countdown; Stop
 * ends the exercise and keeps what they did; "I feel unwell" is always there.
 * camera (camera sessions): a small picture of them, and raising one hand above the head means "I'm ready",
 * so they don't have to walk to the computer. Their spot is checked again before the next set counts in.
 */
export default function RestBetweenSets({ exercise, seconds, nextLabel, subtitle, camera, onReady, onStop, onUnwell }) {
  useFullScreenLayout();
  const [left, setLeft] = useState(seconds);
  const [paused, setPaused] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const headingRef = useRef(null);
  const readyRef = useRef(null);
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;
  const holdRef = useRef(false); // paused or asking about Stop: a raised hand doesn't count
  holdRef.current = paused || confirmingStop;

  // One hand held above the head means "I'm ready".
  useEffect(() => {
    if (!camera) return undefined;
    const hand = createHandStop();
    let done = false;
    return camera.subscribe((result, now) => {
      if (done || holdRef.current) return;
      const raised = result.landmarks.length === 1 && handRaised(result.landmarks[0]);
      if (hand.update(raised, now).done) {
        done = true;
        onReadyRef.current();
      }
    });
  }, [camera]);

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
        speak(`Ready when you are. ${nextLabel}.${camera ? " Raise one hand when you are ready." : ""}`);
        readyRef.current?.focus();
      }
    }, 1000);
    return () => clearTimeout(timer);
  }, [left, paused, confirmingStop, nextLabel, camera]);

  return (
    <section aria-labelledby="exercise-heading" className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto">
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
                  <BigNumber>{left}</BigNumber>
                  <span className="text-display font-bold">{paused ? "seconds (paused)" : "seconds of rest"}</span>
                </>
              ) : (
                <span className="text-display font-bold">Ready when you are</span>
              )}
            </p>
            <div className="flex flex-col gap-4">
              <p className="text-title font-bold [text-wrap:pretty]">Next: {nextLabel}</p>
              <p className="text-lead [text-wrap:pretty]">Rest. Sit down if you need to, and have a sip of water.</p>
              {camera ? (
                <>
                  <p className="flex items-center gap-4 text-title font-bold [text-wrap:pretty]">
                    <RaiseHandIcon className="size-16 shrink-0 text-mint" />
                    When you’re ready, raise one hand, or press “I’m ready”.
                  </p>
                  <div className="flex items-center gap-4">
                    <CameraView camera={camera} badge={false} className="w-[min(13rem,40%)] shrink-0" />
                    <p className="text-body text-ink-soft [text-wrap:pretty]">
                      Camera on, ready for the next set. Nothing is recorded while you rest.
                    </p>
                  </div>
                </>
              ) : (
                <p className="text-lead [text-wrap:pretty]">It starts when you press “I’m ready”.</p>
              )}
            </div>
          </div>
          <AdSlot />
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
