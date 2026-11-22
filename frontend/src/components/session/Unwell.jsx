import { useEffect, useRef } from "react";
import Button from "../Button.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";

/**
 * First version of the "I feel unwell" path: the exercise has already stopped. Calm, short,
 * and clear about when to call 911. The full flow (who to call, the emergency contact) comes
 * with the Help page.
 */
export default function Unwell() {
  const headingRef = useRef(null);
  useEffect(() => {
    headingRef.current?.focus();
    speak("Stop and sit down. If you have chest pain, trouble breathing, or feel faint, call 9 1 1 now.");
    return stopSpeaking;
  }, []);

  return (
    <section aria-labelledby="unwell-heading" className="flex max-w-4xl flex-col gap-6 md:gap-8">
      <header>
        <h1 id="unwell-heading" ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          Stop and sit down
        </h1>
        <p className="mt-3 text-lead [text-wrap:pretty]">Your exercise has stopped. Sit on your chair and rest.</p>
      </header>

      <div role="alert" className="rounded-control border-4 border-ink bg-ground p-6">
        <p className="text-title font-bold [text-wrap:balance]">Call 911 now if you have:</p>
        <ul className="mt-3 flex list-disc flex-col gap-1 pl-7 text-lead">
          <li>chest pain or pressure</li>
          <li>trouble breathing</li>
          <li>a sudden bad headache, or you feel faint</li>
          <li>a fall where you are hurt</li>
        </ul>
      </div>

      <p className="text-lead [text-wrap:pretty]">
        If you just feel a little unwell, rest and try again another day. We have let your care team know you stopped.
      </p>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button to="/" size="hero" className="sm:min-w-[22rem]">
          I feel OK now
        </Button>
        <Button to="/help" variant="secondary">
          Help and contacts
        </Button>
      </div>
    </section>
  );
}
