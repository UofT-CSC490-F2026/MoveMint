import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";

export const FALL_CHECK_IN_MS = 30000;

// Absolute deadline: delayed timer callbacks must not extend the response window.
export default function FallCheckIn({ onOkay, onHelp, notifyContact }) {
  const heading = useRef(null);
  const deadline = useRef(Date.now() + FALL_CHECK_IN_MS);
  const handled = useRef(false);
  const [seconds, setSeconds] = useState(30);
  const callbacks = useRef({ onHelp, onOkay });
  callbacks.current = { onHelp, onOkay };
  const respond = (answer) => {
    if (handled.current) return;
    handled.current = true;
    stopSpeaking();
    if (answer === "okay") callbacks.current.onOkay();
    else callbacks.current.onHelp(answer);
  };
  useEffect(() => {
    heading.current?.focus();
    speak("Your exercise has stopped. You may have fallen. Are you okay? Press I'm okay, or I need help. If you do not answer in 30 seconds, we will try to notify your care team." +
      (notifyContact ? " We will also try to text your emergency contact." : ""), { urgent: true });
    const timer = setInterval(() => {
      setSeconds(Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000)));
      if (Date.now() >= deadline.current) respond("unanswered");
    }, 250);
    return () => { clearInterval(timer); stopSpeaking(); };
  }, []); // callbacks stay current without restarting the deadline
  return (
    <section aria-labelledby="fall-heading" className="flex max-w-4xl flex-col gap-6">
      <h1 id="fall-heading" ref={heading} tabIndex={-1} className="text-display font-bold outline-none">Are you okay?</h1>
      <p className="text-lead">Your exercise has stopped because you may have fallen.</p>
      <p className="text-lead">If you do not answer, we will try to notify your care team{notifyContact ? " and text your emergency contact" : ""}.</p>
      <p role="timer" className="text-title font-bold">{seconds} seconds to answer</p>
      <p className="text-lead">If you are hurt or need urgent help, call 911. MoveMint does not call emergency services.</p>
      <Button size="hero" onClick={() => respond("okay")}>I'm okay — stop this exercise</Button>
      <Button size="hero" variant="secondary" onClick={() => respond("requested_help")}>I need help</Button>
    </section>
  );
}
