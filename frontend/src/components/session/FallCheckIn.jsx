import { useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import { AlertIcon, CheckIcon, PhoneIcon, RaiseHandIcon, SpeakerIcon } from "@/components/ui/Icons.jsx";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import { listenForAnswer } from "@/lib/speech/voiceAnswer.js";
import { fallDebugEnabled } from "@/components/session/FallDebug.jsx";
import { NO_EMERGENCY_SERVICES, URGENT_HELP } from "@/copy/safety.js";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";

// Long enough for someone across the room or on the floor to answer; the question is repeated.
export const FALL_CHECK_IN_MS = 90000;
// Mostly listening: the microphone is off while the app talks, so it asks again only every 30 s, briefly,
// and waits HOLD_OFF_MS after hearing someone talk rather than talk over them.
export const FALL_REPROMPT_MS = 30000;
export const FALL_HOLD_OFF_MS = 8000;

// Short: nothing said while the app is talking is heard (it would hear itself), so the first chance to
// answer comes when the question ends. The rest is on screen and in the reprompts.
const FIRST_PROMPT = "You may have fallen. Are you okay? Say I'm okay, or say help.";
/**
 * What happens if they don't answer: "we will try to tell your care team and email your emergency contact",
 * or null when nobody will be told (a free account that didn't ask for their contact to be told).
 */
export function whoWeTell(hasCareTeam, notifyContact, contactBy) {
  const contact = notifyContact ? `${contactBy === "text" ? "text" : "email"} your emergency contact` : null;
  if (hasCareTeam) return `we will try to tell your care team${contact ? ` and ${contact}` : ""}`;
  return contact ? `we will try to ${contact}` : null;
}
const ifNoAnswer = (tell) => (tell ? `If you do not answer, ${tell}.` : "If you do not answer, no one will be told.");
// The last one says what happens next; the others only the question.
const reprompt = (seconds, tell) =>
  `Are you okay? Say I'm okay, or say help.` + (seconds > 35 ? "" : ` ${ifNoAnswer(tell)}`);

// Absolute deadline: delayed timer callbacks must not extend the response window.
// Spoken even with sound turned off (force): this is a safety question, not coaching.
export default function FallCheckIn({ onOkay, onHelp, notifyContact, contactBy = "email" }) {
  const tell = whoWeTell(useHasCareTeam(), notifyContact, contactBy);
  const heading = useRef(null);
  const deadline = useRef(Date.now() + FALL_CHECK_IN_MS);
  const handled = useRef(false);
  const [seconds, setSeconds] = useState(FALL_CHECK_IN_MS / 1000);
  const [voice, setVoice] = useState("paused"); // listening | paused | unavailable
  const [heard, setHeard] = useState(null);
  const callbacks = useRef({ onHelp, onOkay });
  callbacks.current = { onHelp, onOkay };
  const listener = useRef(null);
  const respond = (answer) => {
    if (handled.current) return;
    handled.current = true;
    listener.current?.stop();
    stopSpeaking();
    if (answer === "okay") callbacks.current.onOkay();
    else callbacks.current.onHelp(answer);
  };
  const respondRef = useRef(respond);
  respondRef.current = respond;

  useEffect(() => {
    heading.current?.focus();
    let nextPrompt = Date.now() + FALL_REPROMPT_MS;
    const listen = listenForAnswer({
      onState: setVoice,
      onHeard: () => {
        nextPrompt = Math.max(nextPrompt, Date.now() + FALL_HOLD_OFF_MS);
      },
      log: fallDebugEnabled() ? console.log : null,
      onAnswer: (answer) => {
        setHeard(answer);
        respondRef.current(answer === "okay" ? "okay" : "requested_help");
      },
    });
    listener.current = listen;
    // Stop listening while talking, so the app can't hear its own "say I'm okay" and answer itself.
    let prompt = 0;
    const say = (text) => {
      const mine = ++prompt;
      listen.pause();
      speak(text, { urgent: true, force: true, onEnd: () => mine === prompt && !handled.current && listen.resume() });
    };
    say(FIRST_PROMPT);
    const timer = setInterval(() => {
      const left = Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000));
      setSeconds(left);
      if (Date.now() >= deadline.current) return respondRef.current("unanswered");
      if (Date.now() >= nextPrompt && left > 5) {
        nextPrompt += FALL_REPROMPT_MS;
        say(reprompt(left, tell));
      }
    }, 250);
    return () => {
      clearInterval(timer);
      prompt += 1;
      listen.stop();
      stopSpeaking();
    };
    // Runs once on purpose: restarting would reset the deadline. The callbacks stay current through
    // respondRef; who is told (tell) doesn't change during a check-in.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const total = FALL_CHECK_IN_MS / 1000;

  return (
    <section
      aria-labelledby="fall-heading"
      className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center gap-8 py-4"
    >
      <header className="flex items-start gap-5">
        <span className="flex size-16 shrink-0 items-center justify-center rounded-full bg-vermilion text-white md:size-20">
          <AlertIcon className="size-10 md:size-12" />
        </span>
        <div>
          <PageTitle id="fall-heading" ref={heading} tabIndex={-1} className="md:text-signage">
            Are you okay?
          </PageTitle>
          <p className="mt-3 text-lead [text-wrap:pretty]">
            Your exercise has stopped. It looks like you may have fallen.
          </p>
        </div>
      </header>

      <div className="grid gap-6 md:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="flex flex-col gap-5">
          <Button size="hero" onClick={() => respond("okay")} className="w-full justify-start text-left">
            <CheckIcon className="size-12 shrink-0" />
            I'm okay — stop this exercise
          </Button>
          <Button
            size="hero"
            variant="secondary"
            onClick={() => respond("requested_help")}
            className="w-full justify-start text-left"
          >
            <RaiseHandIcon className="size-12 shrink-0" />I need help
          </Button>
        </div>

        <div className="flex flex-col justify-center gap-4 rounded-control border-4 border-ink bg-ground-deep p-6">
          <p role="timer" className="flex flex-col">
            <span className="text-signage font-bold tabular-nums">{seconds}</span>{" "}
            <span className="text-lead font-bold">seconds to answer</span>
          </p>
          <div aria-hidden="true" className="h-4 overflow-hidden rounded-full bg-ground">
            <div
              className="h-full rounded-full bg-mint motion-safe:transition-[width] motion-safe:duration-300"
              style={{ width: `${(seconds / total) * 100}%` }}
            />
          </div>
          <p className="text-body [text-wrap:pretty]">{ifNoAnswer(tell)}</p>
        </div>
      </div>

      <div className="flex min-h-16 items-center gap-4 rounded-control bg-mint-pale px-6 py-4">
        <SpeakerIcon className="size-10 shrink-0 text-mint" />
        <div>
          {voice === "listening" ? (
            <p role="status" className="text-lead font-bold">
              Listening. Say “I’m okay” or “help”.
            </p>
          ) : (
            <p className="text-lead">
              {voice === "unavailable"
                ? "Press a button to answer."
                : "You can say “I’m okay” or “help”, or press a button."}
            </p>
          )}
          {heard && (
            <p role="status" className="text-lead">
              Heard: {heard === "okay" ? "I’m okay" : "help"}
            </p>
          )}
        </div>
      </div>

      <div className="flex items-start gap-4 rounded-control border-4 border-vermilion p-6">
        <PhoneIcon className="size-10 shrink-0 text-vermilion" />
        <p className="text-lead [text-wrap:pretty]">
          <strong>{URGENT_HELP}</strong> {NO_EMERGENCY_SERVICES}
        </p>
      </div>
    </section>
  );
}
