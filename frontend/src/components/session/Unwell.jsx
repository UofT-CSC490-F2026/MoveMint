import { useEffect, useRef } from "react";
import Button from "../Button.jsx";
import { speak, stopSpeaking } from "../../lib/speech.js";

/**
 * The "I feel unwell" path: the exercise has already stopped. Calm, short, and clear about when to
 * call 911. answer = what POST /api/alerts/unwell said: null while it is being saved, then
 * { alertSent, careTeam, emergencyContact } or { failed: true }. Nobody is alerted yet (alertSent
 * false), so the screen says the report is saved, not that anyone was told.
 */
export default function Unwell({ answer = null }) {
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

      {answer?.emergencyContact && <Contact contact={answer.emergencyContact} />}

      <p className="text-lead [text-wrap:pretty]">If you just feel a little unwell, rest and try again another day.</p>
      <p aria-live="polite" className="text-lead text-ink-soft [text-wrap:pretty]">
        <ReportStatus answer={answer} />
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

/** Plain words for whether the stop was saved, without claiming anyone was told. */
function ReportStatus({ answer }) {
  if (answer === null) return "Saving that you stopped…";
  if (answer.failed) return "We could not save this. Please tell your care team that you stopped.";
  const who = answer.careTeam?.clinicianFirstName;
  const seen = who ? `${who}, your clinician, will see it` : "Your care team will see it";
  return answer.alertSent
    ? `We have let ${who ?? "your care team"} know that you stopped.`
    : `We saved that you stopped. ${seen}, but they are not told right away.`;
}

/** The person they chose to call, with a phone link that works on phones and tablets. */
function Contact({ contact }) {
  const dial = contact.phone.replace(/[^\d+]/g, "");
  return (
    <div className="rounded-control border-4 border-mint bg-mint-pale p-6">
      <p className="text-title font-bold [text-wrap:balance]">Need someone with you?</p>
      <p className="mt-2 text-lead">
        Call {contact.name}
        {contact.relationship ? ` (${contact.relationship})` : ""}:
      </p>
      <a href={`tel:${dial}`} className="tabular mt-1 inline-flex min-h-14 items-center text-display font-bold text-mint">
        {contact.phone}
      </a>
    </div>
  );
}
