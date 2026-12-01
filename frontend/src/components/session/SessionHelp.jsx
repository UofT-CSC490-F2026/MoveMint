import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useOptionalAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import EmergencyContactSection from "@/components/settings/EmergencyContactSection.jsx";
import { AlertIcon, HelpIcon } from "@/components/ui/Icons.jsx";
import { stopSpeaking } from "@/lib/speech/speech.js";
import ReadAloudButton from "@/components/session/ReadAloudButton.jsx";
import SoundToggle from "@/components/session/SoundToggle.jsx";

/**
 * The Help button on session screens. It opens a popup about this step instead of going to the Help page,
 * so the camera, the count and the step are all kept. Opening it pauses the session (onOpen); closing it
 * doesn't resume, so nothing starts again by surprise: they press "Carry on" themselves.
 *
 * step: "camera" (finding your spot) | "live" (camera exercise) | "manual" (tap-to-count) | "rest".
 * kind: the exercise kind ("reps" | "hold"), for what Pause keeps.
 * onUnwell (optional): offered inside the popup, the same as the "I feel unwell" button behind it.
 * onManual (optional, camera steps): "Count by tapping instead", in the popup's "Change this screen".
 */
export default function SessionHelpButton({ step, kind = "reps", onOpen, onClose, onUnwell, onManual }) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef(null);
  const wasOpen = useRef(false);

  // Back on the Help button once the popup has gone (until then the page behind it can't take focus).
  useEffect(() => {
    if (wasOpen.current && !open) buttonRef.current?.focus();
    wasOpen.current = open;
  }, [open]);

  const show = () => {
    stopSpeaking();
    onOpen?.();
    setOpen(true);
  };
  const hide = () => {
    stopSpeaking(); // a Read aloud still going
    setOpen(false);
    onClose?.();
  };

  return (
    <>
      <Button ref={buttonRef} variant="secondary" onClick={show} aria-haspopup="dialog">
        <HelpIcon className="size-8" />
        Help
      </Button>
      {open && (
        <SessionHelp
          step={step}
          kind={kind}
          onClose={hide}
          onManual={
            onManual &&
            (() => {
              wasOpen.current = false; // tap-to-count takes focus, not Help
              setOpen(false);
              onManual();
            })
          }
          onUnwell={
            onUnwell &&
            (() => {
              wasOpen.current = false; // the unwell screen takes focus, not Help
              setOpen(false);
              onUnwell();
            })
          }
        />
      )}
    </>
  );
}

const STEPS = {
  camera: {
    title: "Help with the camera",
    status: "Nothing starts while this is open.",
    back: "Back to finding my spot",
  },
  live: { title: "Help with your exercise", status: "Your exercise is paused.", back: "Back to my exercise" },
  manual: { title: "Help with your exercise", status: "Your exercise is paused.", back: "Back to my exercise" },
  rest: { title: "Help while you rest", status: "Your rest timer is paused.", back: "Back to my rest" },
};

/** What this step's popup says, as [heading, lines] groups, most useful first. Also what Read aloud reads. */
function helpFor(step, kind) {
  const kept = kind === "hold" ? "When you carry on, this side starts again." : "Your count is kept.";
  const cameraTips = [
    "Put the laptop on a table.",
    "Stand 2 to 3 big steps back, about 2 metres.",
    "Your whole body, from your head to your feet, should be inside the outline.",
    "Turn on a light. Try not to have a bright window behind you.",
  ];
  const privacy = "The video stays on this computer. It is never saved or sent.";
  switch (step) {
    case "camera":
      return [
        ["Getting the camera to see you", [...cameraTips, "When the camera can see you, it says “I can see you” and starts by itself."]],
        ["The buttons", [
          "Back: go back to the safety check.",
          "Use tap-to-count instead: count your movements by tapping, without the camera.",
          "Sound, and counting by tapping, are also below, under “Change this screen”.",
        ]],
        ["Your privacy", [privacy]],
      ];
    case "live":
      return [
        ["The buttons", [
          `Pause: stop for a moment. ${kept}`,
          "To stop the exercise early, raise both hands above your head. Or press Pause, then Stop. What you have done so far is saved.",
          "I feel unwell: stops at once and shows you who to call.",
          "Sound, and counting by tapping, are below, under “Change this screen”.",
        ]],
        ["If the count stops", [
          "Step back so your whole body is in the picture again. Counting carries on when the camera can see you.",
          "Turn on a light if the room is dark.",
        ]],
        ["Your privacy", [privacy]],
      ];
    case "manual":
      return [
        kind === "hold"
          ? ["How to count", [
              "Hold the chair and press Start. We count you in, then time your hold.",
              "If you need to, put your foot down. That’s OK.",
            ]]
          : ["How to count", [
              "Press “I did one” each time you finish one. You can also press the space bar.",
              "If you pressed it too many times, press “Take one off”.",
            ]],
        ["The buttons", [
          `Pause: stop for a moment. ${kept}`,
          "Stop: end this exercise early. What you have done so far is saved.",
          "I feel unwell: stops at once and shows you who to call.",
          "Sound on or Sound off: turns the spoken instructions on or off.",
        ]],
      ];
    default:
      return [
        ["Resting", [
          "Sit down if you need to, and have a sip of water.",
          "The next set starts only when you press “I’m ready”. Take as long as you need.",
        ]],
        ["The buttons", [
          "Pause: stops the rest timer.",
          "Stop: end this exercise now. What you have done so far is saved.",
          "I feel unwell: shows you who to call.",
        ]],
      ];
  }
}

const CHANGE_SCREEN =
  "To hide or show the words on the exercise screen, go to Settings, then How MoveMint looks. Your count is always shown.";
const UNWELL_TEXT = "If you feel unwell, stop and sit down on your chair. Rest until you feel better.";
const CALL_911 = ["chest pain or pressure", "trouble breathing", "a sudden bad headache, or you feel faint", "a fall where you are hurt"];

function SessionHelp({ step, kind, onClose, onUnwell, onManual }) {
  const auth = useOptionalAuth();
  const patient = auth?.status === "signedIn" && auth.user?.role === "patient";
  const { title, status, back } = STEPS[step] ?? STEPS.live;
  const groups = helpFor(step, kind);
  const dialogRef = useRef(null);
  const backRef = useRef(null);
  const [host] = useState(() => document.createElement("div"));

  // A modal: in its own layer over the page, the page behind it can't be reached, and focus stays inside
  // (even when the screen behind it moves focus, e.g. the Paused screen focusing "Carry on").
  useEffect(() => {
    document.body.appendChild(host);
    const behind = [...document.body.children].filter((el) => el !== host && !el.inert);
    behind.forEach((el) => (el.inert = true));
    backRef.current?.focus();
    const keepFocus = (event) => {
      if (!host.contains(event.target)) backRef.current?.focus();
    };
    document.addEventListener("focusin", keepFocus);
    return () => {
      document.removeEventListener("focusin", keepFocus);
      behind.forEach((el) => (el.inert = false));
      host.remove();
    };
  }, [host]);

  const onKeyDown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key !== "Tab") return;
    const items = [...dialogRef.current.querySelectorAll("button, a[href]")];
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const cameraStep = step === "camera" || step === "live";
  const readAloud = [
    `${title}. ${status}`,
    ...groups.map(([heading, lines]) => `${heading}. ${lines.join(" ")}`),
    ...(cameraStep ? [`Change this screen. ${CHANGE_SCREEN}`] : []),
    `${UNWELL_TEXT} Call 911 now if you have: ${CALL_911.join(", ")}.`,
  ].join(" ");

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-4 sm:p-6">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="session-help-title"
        aria-describedby="session-help-status"
        onKeyDown={onKeyDown}
        className="flex max-h-full w-full max-w-6xl flex-col rounded-control border-4 border-ink bg-ground text-ink"
      >
        {/* The way back stays at the top, so it never scrolls away. */}
        <div className="flex flex-col gap-4 border-b-2 border-ink/15 p-6 sm:p-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2 id="session-help-title" className="text-display font-bold tracking-[-0.02em] [text-wrap:balance]">
                {title}
              </h2>
              <p id="session-help-status" className="mt-2 text-lead font-bold">
                {status}
              </p>
            </div>
            <ReadAloudButton text={readAloud} />
          </div>
          <Button ref={backRef} size="hero" onClick={onClose} className="sm:self-start sm:min-w-[22rem]">
            {back}
          </Button>
        </div>

        {/* Wide screens: two columns, so the popup needs less scrolling. Help for this step reads down the left;
            what to do if unwell, and who to call, stay together on the right. Phones: one column. */}
        <div className="grid min-h-0 items-start gap-8 overflow-y-auto p-6 sm:p-8 lg:grid-cols-2 lg:gap-x-12">
          <div className="flex flex-col gap-8">
            {groups.map(([heading, lines]) => (
              <section key={heading} className="flex flex-col gap-3">
                <h3 className="text-title font-bold">{heading}</h3>
                <ul className="flex list-disc flex-col gap-2 pl-7 text-lead [text-wrap:pretty]">
                  {lines.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </section>
            ))}

            {cameraStep && (
              <section aria-labelledby="session-help-screen" className="flex flex-col gap-4">
                <h3 id="session-help-screen" className="text-title font-bold">
                  Change this screen
                </h3>
                <div className="flex flex-wrap gap-3">
                  <SoundToggle />
                  {onManual && (
                    <Button variant="secondary" onClick={onManual}>
                      Count by tapping instead
                    </Button>
                  )}
                </div>
                <p className="text-lead [text-wrap:pretty]">{CHANGE_SCREEN}</p>
              </section>
            )}
          </div>

          <div className="flex flex-col gap-8">
            <section aria-labelledby="session-help-unwell" className="flex flex-col gap-4">
              <h3 id="session-help-unwell" className="text-title font-bold">
                If you feel unwell
              </h3>
              <p className="text-lead [text-wrap:pretty]">Stop and sit down on your chair. Rest until you feel better.</p>
              <div className="rounded-control border-4 border-ink p-6">
                <p className="flex items-center gap-3 text-title font-bold [text-wrap:balance]">
                  <AlertIcon className="size-10 shrink-0" />
                  Call 911 now if you have:
                </p>
                <ul className="mt-3 flex list-disc flex-col gap-1 pl-7 text-lead">
                  {CALL_911.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
              {onUnwell && (
                <Button variant="danger" onClick={onUnwell} className="self-start">
                  I feel unwell
                </Button>
              )}
            </section>

            {patient && <EmergencyContactSection editable={false} headingLevel={3} />}
          </div>
        </div>
      </div>
    </div>,
    host,
  );
}
