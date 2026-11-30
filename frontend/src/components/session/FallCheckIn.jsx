import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";
import { listenForAnswer } from "../../lib/voiceAnswer.js";

// Long enough for someone across the room or on the floor to answer; the question is repeated.
export const FALL_CHECK_IN_MS = 90000;
export const FALL_REPROMPT_MS = 20000;

const FIRST_PROMPT = "Your exercise has stopped. You may have fallen. Are you okay? Say I'm okay, or say help. " +
  "You can also press a button. If you do not answer in a minute and a half, we will try to notify your care team.";
const reprompt = (seconds) => `Are you okay? Say I'm okay, or say help. ${seconds} seconds left.`;

// Absolute deadline: delayed timer callbacks must not extend the response window.
// Spoken even with sound turned off (force): this is a safety question, not coaching.
export default function FallCheckIn({ onOkay, onHelp, notifyContact }) {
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
    const listen = listenForAnswer({
      onState: setVoice,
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
    say(FIRST_PROMPT + (notifyContact ? " We will also try to text your emergency contact." : ""));
    let nextPrompt = Date.now() + FALL_REPROMPT_MS;
    const timer = setInterval(() => {
      const left = Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000));
      setSeconds(left);
      if (Date.now() >= deadline.current) return respondRef.current("unanswered");
      if (Date.now() >= nextPrompt && left > 5) {
        nextPrompt += FALL_REPROMPT_MS;
        say(reprompt(left));
      }
    }, 250);
    return () => {
      clearInterval(timer);
      prompt += 1;
      listen.stop();
      stopSpeaking();
    };
  }, []); // callbacks stay current without restarting the deadline

  return (
    <section aria-labelledby="fall-heading" className="flex max-w-4xl flex-col gap-6">
      <h1 id="fall-heading" ref={heading} tabIndex={-1} className="text-display font-bold outline-none">Are you okay?</h1>
      <p className="text-lead">Your exercise has stopped because you may have fallen.</p>
      <p className="text-lead">If you do not answer, we will try to notify your care team{notifyContact ? " and text your emergency contact" : ""}.</p>
      <p role="timer" className="text-title font-bold">{seconds} seconds to answer</p>
      {voice === "listening" && (
        <p role="status" className="text-lead font-bold">Listening. Say “I’m okay” or “help”.</p>
      )}
      {heard && <p role="status" className="text-lead">Heard: {heard === "okay" ? "I’m okay" : "help"}</p>}
      <p className="text-lead">If you are hurt or need urgent help, call 911. MoveMint does not call emergency services.</p>
      <Button size="hero" onClick={() => respond("okay")}>I'm okay — stop this exercise</Button>
      <Button size="hero" variant="secondary" onClick={() => respond("requested_help")}>I need help</Button>
    </section>
  );
}
