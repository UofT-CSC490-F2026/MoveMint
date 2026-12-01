import Button from "@/components/ui/Button.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { URGENT_HELP } from "@/copy/safety.js";

/**
 * A Yes to the self-check's red flags (chest pain, fainting, a doctor said not to...): no free account and no
 * plan. Calm, says what to do instead, and keeps the ways forward open: a care team's code (their clinician
 * then chooses the exercises), or changing the answer if they pressed the wrong one.
 */
export function SeeDoctorFirst({ headingRef, onChangeAnswer, onHaveCode }) {
  return (
    <section aria-labelledby="doctor-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <PageTitle id="doctor-heading" ref={headingRef} tabIndex={-1} className="[text-wrap:balance]">
          Please talk to your doctor first
        </PageTitle>
        <p className="mt-4 text-lead [text-wrap:pretty]">
          Because of your answer, it isn’t safe for MoveMint to choose exercises for you on its own. Your doctor or a
          physiotherapist can tell you which exercises are right for you.
        </p>
        <p className="mt-4 text-lead [text-wrap:pretty]">
          If they give you a code for MoveMint, your care team will choose your exercises with you.
        </p>
      </header>
      <p className="text-lead font-bold [text-wrap:pretty]">{URGENT_HELP}</p>
      <div className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-center">
        <Button size="hero" onClick={onHaveCode}>
          I have a code from my care team
        </Button>
        <Button variant="secondary" onClick={onChangeAnswer}>
          Change my answer
        </Button>
        <Button to="/help" variant="secondary">
          Help
        </Button>
      </div>
    </section>
  );
}
