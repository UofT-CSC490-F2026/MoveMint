// What the steps of accepting a clinic's invitation share: the page frame, the step list, messages.
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { HelpIcon, MailIcon, PeopleIcon, TeamIcon } from "@/components/ui/Icons.jsx";
import StepLayout, { LINK, LinkCards } from "@/components/layout/StepLayout.jsx";
import { BUSINESS_EMAIL } from "@/pages/SignIn.jsx";
import { KEYS, getItem, removeItem, setItem } from "@/lib/storage.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

export const SOMETHING_WRONG = "Something went wrong. Please try again.";

// Set when they accept, so the "check your details" step shows once, even across a reload.
export const firstRun = {
  get: () => getItem(KEYS.clinicianFirstRun) === "1",
  set: (on) => (on ? setItem(KEYS.clinicianFirstRun, "1") : removeItem(KEYS.clinicianFirstRun)),
};

const STEPS = [
  {
    title: "Type the email the invitation went to",
    tip: "New to MoveMint? This makes your account. There is no password.",
  },
  {
    title: "Type the 6-number code we email you",
    tip: "It can take a minute to arrive. Look in your junk or spam mail too.",
  },
  { title: "Accept the invitation", tip: "Then check your name, alert email and time zone." },
];

/** Each step's page: the form in a card, with the joining steps beside it when `step` is set (see StepLayout). */
export function Page({ title, children, headingRef, step = null, below = null }) {
  return (
    <StepLayout steps={STEPS} title={`Joining takes ${STEPS.length} steps`} step={step} below={below}>
      <section aria-labelledby="invite-heading" className="flex flex-col gap-6 md:gap-8">
        <PageTitle id="invite-heading" ref={headingRef} tabIndex={-1}>
          {title}
        </PageTitle>
        {children}
      </section>
    </StepLayout>
  );
}

/** Below step 1: for people who landed here by mistake, or have no invitation yet. */
export function InviteLinks() {
  return (
    <LinkCards
      id="invite-links-heading"
      heading="Not what you need?"
      items={[
        {
          question: "Not a clinician?",
          Icon: PeopleIcon,
          action: (
            <>
              Patients sign in on the{" "}
              <Link to="/sign-in" className={LINK}>
                Sign in page
              </Link>
              .
            </>
          ),
        },
        {
          question: "No invitation email?",
          Icon: MailIcon,
          action: "Look in your junk or spam mail. Still nothing? Ask the head of your clinic to send you one.",
        },
        // Clinics aren't self-service: we set each one up by hand, so a new clinic writes to us first.
        {
          question: "Want MoveMint for your clinic?",
          Icon: TeamIcon,
          action: (
            <>
              Email us and we will set it up for you:
              <a href={`mailto:${BUSINESS_EMAIL}`} className={`block whitespace-nowrap ${LINK}`}>
                {BUSINESS_EMAIL}
              </a>
            </>
          ),
        },
        {
          question: "Trouble with the code?",
          Icon: HelpIcon,
          action: (
            <Link to="/help" state={{ from: "/clinician-invite" }} className={LINK}>
              See help with signing in
            </Link>
          ),
        },
      ]}
    />
  );
}

export function WorkEmail() {
  const auth = useAuth();
  return (
    <Page title="Use your work email">
      <p className="text-lead [text-wrap:pretty]">
        This email already has a MoveMint patient account, so it can’t join a clinic. Sign out, then sign in with the
        work email your clinic invited.
      </p>
      <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">
        Sign out
      </Button>
    </Page>
  );
}
