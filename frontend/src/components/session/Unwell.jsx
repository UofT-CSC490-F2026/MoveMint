import { useEffect, useRef } from "react";
import Button from "@/components/ui/Button.jsx";
import { speak, stopSpeaking } from "@/lib/speech/speech.js";
import Call911 from "@/components/ui/Call911.jsx";
import { SPOKEN_UNWELL } from "@/copy/safety.js";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";

/**
 * The "I feel unwell" path: the exercise has already stopped. Calm, short, and clear about when to
 * call 911. answer = what POST /api/alerts/unwell said: null while it is being saved, then
 * { alertSent, alerts, careTeam, emergencyContact } or { failed: true }. The screen says exactly who was
 * told (each alert's status), and never claims someone was told when they weren't.
 */
export default function Unwell({ answer = null }) {
  const headingRef = useRef(null);
  const hasCareTeam = useHasCareTeam();
  useEffect(() => {
    headingRef.current?.focus();
    speak(SPOKEN_UNWELL, { urgent: true }); // never waits on the network
    return stopSpeaking;
  }, []);

  return (
    <section aria-labelledby="unwell-heading" className="flex max-w-4xl flex-col gap-6 md:gap-8">
      <header>
        <PageTitle id="unwell-heading" ref={headingRef} tabIndex={-1}>
          Stop and sit down
        </PageTitle>
        <p className="mt-3 text-lead [text-wrap:pretty]">
          Your exercise has stopped. Sit down on a nearby seat and rest.
        </p>
      </header>

      <Call911 alert />

      {answer?.emergencyContact && (
        <Contact contact={answer.emergencyContact} notified={sent(answer, "emergency_contact")} />
      )}

      <p className="text-lead [text-wrap:pretty]">If you just feel a little unwell, rest and try again another day.</p>
      <p aria-live="polite" className="text-lead text-ink-soft [text-wrap:pretty]">
        <ReportStatus answer={answer} hasCareTeam={hasCareTeam} />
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

/** The alert to `to` that went out, or undefined. */
const sent = (answer, to) => answer?.alerts?.find((a) => a.to === to && a.status === "sent");
const sentTo = (answer, to) => Boolean(sent(answer, to));

/** Plain words for who was told, from each alert's status. Never claims someone was told when they weren't. */
function ReportStatus({ answer, hasCareTeam }) {
  if (answer === null) return "Saving that you stopped…";
  if (answer.failed)
    return hasCareTeam
      ? "We could not save this. Please tell your care team that you stopped."
      : "We could not save this.";
  // A free account: no care team, so only the emergency contact (shown above, with what happened) can be told.
  if (!hasCareTeam)
    return answer.alerts?.some((a) => a.to === "emergency_contact")
      ? "We saved that you stopped."
      : "We saved that you stopped. Nobody else was told: if you need someone, call them.";
  const who = answer.careTeam?.clinicianFirstName;
  const clinician = who ? `${who}, your clinician` : "your care team";
  const alert = answer.alerts?.find((a) => a.to === "clinician");
  // "Lee, your clinician," needs its closing comma mid-sentence.
  if (sentTo(answer, "clinician"))
    return `We emailed ${who ? `${clinician},` : clinician} to say you stopped because you felt unwell.`;
  if (alert?.status === "failed" || alert?.status === "pending") {
    return `We saved that you stopped. We are still trying to tell ${clinician}.`;
  }
  const seen = who ? `${who}, your clinician, will see it` : "Your care team will see it";
  return `We saved that you stopped. ${seen}, but they are not told right away.`;
}

/** The person they chose to call, with a phone link that works on phones and tablets. */
function Contact({ contact, notified }) {
  const dial = contact.phone.replace(/[^\d+]/g, "");
  return (
    <div className="rounded-control border-4 border-mint bg-mint-pale p-6">
      <p className="text-title font-bold [text-wrap:balance]">Need someone with you?</p>
      <p className="mt-2 text-lead">
        Call {contact.name}
        {contact.relationship ? ` (${contact.relationship})` : ""}:
      </p>
      <a
        href={`tel:${dial}`}
        className="tabular mt-1 inline-flex min-h-14 items-center text-display font-bold text-mint"
      >
        {contact.phone}
      </a>
      {notified && (
        <p className="mt-2 text-lead">
          We sent {contact.name} {notified.channel === "sms" ? "a text" : "an email"} asking them to check on you.
        </p>
      )}
    </div>
  );
}
