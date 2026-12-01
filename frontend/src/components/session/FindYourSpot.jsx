import { useEffect, useRef, useState } from "react";
import { useFullScreenLayout } from "@/components/layout/AppShell.jsx";
import { CameraOn, Caption, Corner, FullScreen } from "@/components/session/FullScreen.jsx";
import SessionHelpButton from "@/components/session/SessionHelp.jsx";
import { DARK_LEVEL, TOO_DARK, checkFraming, measureBrightness, spotOf, stoodStill } from "@/lib/pose/framing.js";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import { onScreen } from "@/lib/onScreen.js";
import { KEYS, getItem, setItem } from "@/lib/storage.js";
import { readDisplay, showOutline } from "@/lib/display.js";
import { BackButton } from "@/components/session/BackButton.jsx";

const SEEN_HOLD_MS = 1500;

// the body must be in place and still this long before we confirm
const SETTLE_MS = 800;

// a new instruction must hold this long before it replaces the one on screen
const REPEAT_MS = 8000;

// repeat an unchanged instruction aloud this often (the patient is across the room)
const START_IN_S = 3;

// after "I can see you", count 3, 2, 1 on screen, then move on to the count-in
const LIGHT_CHECK_MS = 1000;

const INITIAL = { ok: false, code: "start" };
// With the outline hidden (Settings), there's no shape to stand in.
const startMessage = () =>
  showOutline(readDisplay()) ? "Step back and stand in the outline" : "Step back so I can see all of you";

export function FindYourSpot({ exercise, stepLabel, camera, onReady, onManual, onBack, leaveLabel }) {
  const [status, setStatus] = useState(() => ({ ...INITIAL, message: startMessage() }));
  const [confirmed, setConfirmed] = useState(false);
  // While Help is open nothing moves on: no "I can see you", no spoken instructions, no count-in.
  const [helpOpen, setHelpOpen] = useState(false);
  const helpOpenRef = useRef(false);
  helpOpenRef.current = helpOpen;
  const headingRef = useRef(null);
  const screenActive = useRef(true);
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;
  const { subscribe, videoRef, stop } = camera;

  useFullScreenLayout();
  useEffect(() => headingRef.current?.focus(), []);
  useEffect(() => {
    screenActive.current = true;
    return () => {
      screenActive.current = false;
      stopSpeaking();
    };
  }, []);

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
  const message = confirmed ? "I can see you. Stand still." : status.message;
  const [confirmationSpoken, setConfirmationSpoken] = useState(false);
  const [startIn, setStartIn] = useState(START_IN_S);
  const [tip] = useState(() => getItem(KEYS.screenSettingsTip) !== "seen");
  useEffect(() => {
    // "I can see you" is shown at once but spoken only when confirmed, so it is not said twice.
    if (helpOpen || (status.ok && !confirmed)) return undefined;
    let active = true;
    speak(message, {
      onEnd: () => {
        if (active && screenActive.current && confirmed && !helpOpenRef.current) setConfirmationSpoken(true);
      },
    });
    if (confirmed)
      return () => {
        active = false;
      };
    const timer = setInterval(() => speak(message), REPEAT_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [message, confirmed, status.ok, helpOpen]);

  // "Starting in 3, 2, 1" on screen, then on to the count-in. Help holds it.
  const startInRef = useRef(START_IN_S);
  useEffect(() => {
    if (!confirmed || !confirmationSpoken || helpOpen) return undefined;
    const timer = setInterval(() => {
      if (!screenActive.current || helpOpenRef.current) return;
      startInRef.current -= 1;
      if (startInRef.current > 0) setStartIn(startInRef.current);
      else {
        clearInterval(timer);
        onReadyRef.current();
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [confirmed, confirmationSpoken, helpOpen]);

  // The settings tip shows once, the first time they are seen in place.
  useEffect(() => {
    if (!confirmed || !tip) return;
    setItem(KEYS.screenSettingsTip, "seen"); // private window: it may show again next time
  }, [confirmed, tip]);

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
                <span className="block text-[clamp(1.75rem,5vh,3rem)]">I can see you. Stand still.</span>
                {confirmationSpoken && (
                  <>
                    <span className="block text-[clamp(1.75rem,5vh,3rem)]">Position check in</span>
                    <span className="tabular block text-[clamp(4.5rem,16vh,9rem)] leading-[0.9]">{startIn}</span>
                  </>
                )}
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
            onOpen={() => {
              helpOpenRef.current = true;
              setConfirmationSpoken(false);
              stopSpeaking();
              setHelpOpen(true);
            }}
            onClose={() => {
              helpOpenRef.current = false;
              setHelpOpen(false);
            }}
            onManual={onManual}
          />
          <BackButton onBack={onBack} />
        </Corner>

        <DistanceMeter code={confirmed ? "ok" : status.code} />

        <Corner at="bottom-right" className="flex flex-col items-start gap-1">
          <CameraOn />
          <button
            type="button"
            onClick={stop}
            className="min-h-12 text-body font-bold text-ink underline underline-offset-4"
          >
            Turn camera off
          </button>
          <button
            type="button"
            onClick={onManual}
            className="min-h-12 text-body font-bold text-ink underline underline-offset-4"
          >
            {leaveLabel ?? "Use tap-to-count instead"}
          </button>
        </Corner>
      </FullScreen>
    </section>
  );
}

// Which framing problems mean "too close" or "too far" (lib/pose/framing.js codes).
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
              on
                ? id === "ok"
                  ? "border-mint bg-mint text-ground"
                  : "border-ink bg-ink text-ground"
                : "border-ink-soft border-dashed text-ink-soft",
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
