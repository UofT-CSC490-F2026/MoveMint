import { Link, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import DisplaySettings from "@/components/settings/DisplaySettings.jsx";
import EmergencyContactSection from "@/components/settings/EmergencyContactSection.jsx";
import { MailIcon, PeopleIcon, SettingsIcon, TicketIcon } from "@/components/ui/Icons.jsx";
import { Notice } from "@/components/ui/TextField.jsx";
import { backLabel, backTo } from "@/lib/helpBack.js";
import { CONTACT_SAVED } from "@/pages/EmergencyContact.jsx";
import ClinicianHelp from "@/components/clinician/ClinicianHelp.jsx";
import Call911 from "@/components/ui/Call911.jsx";
import { UNWELL_ADVICE } from "@/copy/safety.js";
import { BACK_TO_TODAY } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

/**
 * Open to everyone. Clinicians get their own page (ClinicianHelp), styled like the rest of their screens.
 * Patients and anyone signed out: what to do if unwell and, for patients, who to call (also in Settings, where it's
 * changed from either page). Signed out, it starts with help for the page it was opened from (Welcome or Sign in,
 * passed as location.state.from by the header's Help link) and goes back there. Account choices (text size, reminders, email, sign out) are in Settings; Help points there. Before signing in, text size and
 * colours are here, since Settings needs an account.
 */
export default function Help() {
  const { status, user, signOut, canSignUp, canSignUpFree } = useAuth();
  const location = useLocation();
  const from = SIGNED_OUT_PAGES.includes(location.state?.from) ? location.state.from : "/welcome";
  const signedIn = status === "signedIn";
  const patient = signedIn && user.role === "patient";

  if (signedIn && user.role === "clinician") return <ClinicianHelp />;

  return (
    // Wide screens use the full page width: related things sit side by side instead of in one long column.
    // Phones keep one column, in the same order.
    <section className="flex flex-col gap-10">
      <header className="max-w-3xl">
        <PageTitle>Help</PageTitle>
        {CONTACT_SAVED[location.state?.saved] && (
          <div className="mt-6">
            <Notice>{CONTACT_SAVED[location.state.saved]}</Notice>
          </div>
        )}
      </header>

      {!signedIn &&
        status !== "needsCode" &&
        (["/sign-in", "/clinician-invite"].includes(from) ? (
          <SignInHelp canSignUp={canSignUp} canSignUpFree={canSignUpFree} />
        ) : (
          <WelcomeHelp canSignUp={canSignUp} canSignUpFree={canSignUpFree} />
        ))}

      {/* Patients: what to do if unwell, beside who to call. Items stretch, so both end level. */}
      {/* Signed out: the unwell advice gets its own row (advice beside the 911 box), and text size and
          colours a full-width row under it, since it is much taller than the advice and left a gap beside it. */}
      <div className={`grid gap-10 ${patient ? "lg:grid-cols-2" : ""}`}>
        <UnwellHelp wide={!patient} />
        {/* No box around it: its own green card stretches to end level with the 911 box on the left. */}
        {patient && <EmergencyContactSection />}
        {/* Signed in, it's in Settings; before that (Welcome, sign-in, the code step) it's here. */}
        {!signedIn && (
          <div className="rounded-control border-2 border-ink/15 p-6 sm:p-8">
            <DisplaySettings />
          </div>
        )}
      </div>

      {signedIn && (
        <section
          aria-labelledby="settings-heading"
          className="flex flex-col gap-4 rounded-control bg-ground-deep p-6 sm:flex-row sm:items-center sm:justify-between sm:gap-8 sm:p-8"
        >
          <div className="flex items-start gap-4">
            <SettingsIcon className="mt-1 size-10 shrink-0 text-mint" />
            <div>
              <h2 id="settings-heading" className="text-title font-bold">
                Looking for settings?
              </h2>
              <p className="mt-2 max-w-2xl text-lead text-ink-soft [text-wrap:pretty]">
                Reminders, your emergency contact, text size, your time zone, your email and signing out are in
                Settings.
              </p>
            </div>
          </div>
          <Button to="/settings" variant="secondary" className="shrink-0 self-start sm:self-center">
            Go to Settings
          </Button>
        </section>
      )}

      {status === "needsCode" && (
        <section aria-labelledby="account-heading" className="max-w-3xl border-t-2 border-ink/15 pt-8">
          <h2 id="account-heading" className="text-title font-bold">
            Your account
          </h2>
          <p className="mt-3 text-lead text-ink-soft">
            You are signed in. On a shared computer, sign out when you are done.
          </p>
          <Button variant="secondary" className="mt-6" onClick={() => signOut()}>
            Sign out
          </Button>
        </section>
      )}

      {signedIn ? (
        <Button to={backTo(location.state?.from, "/")} variant="secondary" className="self-start">
          {backLabel(location.state?.from, BACK_TO_TODAY)}
        </Button>
      ) : (
        <Button to={from} variant="secondary" className="self-start">
          Back
        </Button>
      )}
    </section>
  );
}

/** Stop, sit, rest; and when to call 911. The warning box is the strongest thing on the page. */
/** wide: it has the whole row, so the advice sits beside the 911 box on wide screens. */
function UnwellHelp({ wide = false }) {
  return (
    <section
      aria-labelledby="unwell-heading"
      className={`grid content-start gap-4 ${wide ? "lg:grid-cols-2 lg:items-start lg:gap-x-10" : ""}`}
    >
      <div className="flex flex-col gap-4">
        <h2 id="unwell-heading" className="text-title font-bold">
          If you feel unwell
        </h2>
        <p className="text-lead [text-wrap:pretty]">{UNWELL_ADVICE}</p>
      </div>
      <Call911 />
    </section>
  );
}

// Signed-out pages the Help page can tailor itself to and go back to.
const SIGNED_OUT_PAGES = ["/welcome", "/sign-in", "/join", "/clinician-invite"];

/** A short help topic: a card with a bold question and a plain answer (and a picture, when one helps). */
function Topic({ question, Icon, children }) {
  return (
    <li className="flex flex-col gap-2 rounded-control border-2 border-ink/15 p-6">
      <p className="flex items-center gap-3 text-lead font-bold [text-wrap:balance]">
        {Icon && <Icon className="size-8 shrink-0 text-mint" />}
        {question}
      </p>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">{children}</p>
    </li>
  );
}

/** Opened from Welcome: how to get in, for people who've used MoveMint and people who haven't. */
function WelcomeHelp({ canSignUp, canSignUpFree }) {
  return (
    <section aria-labelledby="start-heading" className="flex flex-col gap-6">
      <h2 id="start-heading" className="text-title font-bold">
        Getting started
      </h2>
      <ul className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        <Topic question="Used MoveMint before?" Icon={MailIcon}>
          Choose <strong className="text-ink">Sign in</strong>. Type your email and we will email you a code with 6
          numbers. There is no password to remember.
        </Topic>
        {canSignUp && (
          <Topic question="New to MoveMint?" Icon={TicketIcon}>
            {canSignUpFree ? (
              <>
                Choose <strong className="text-ink">Create a free account</strong>. If your care team gave you a code
                (on paper or in an email), choose <strong className="text-ink">I have a code from my care team</strong>{" "}
                instead.
              </>
            ) : (
              <>
                Ask your care team for a code (on paper or in an email), then choose{" "}
                <strong className="text-ink">I have a code from my care team</strong>.
              </>
            )}
          </Topic>
        )}
        <Topic question="Want someone to help?" Icon={PeopleIcon}>
          A family member or friend can sit with you and help you set up. They can use your phone, tablet or computer
          with you.
        </Topic>
      </ul>
      <Button to="/sign-in" variant="secondary" className="self-start">
        Go to Sign in
      </Button>
    </section>
  );
}

/** Opened from Sign in: the email code, and what to do when it doesn't come. */
function SignInHelp({ canSignUp, canSignUpFree }) {
  return (
    <section aria-labelledby="sign-in-help-heading" className="flex flex-col gap-6">
      <h2 id="sign-in-help-heading" className="text-title font-bold">
        Help signing in
      </h2>
      <ul className="grid gap-4 md:grid-cols-2">
        <Topic question="How do I sign in?" Icon={MailIcon}>
          Type the email you use for MoveMint. We will email you a code with 8 numbers. Type the code to sign in.
        </Topic>
        <Topic question="The code hasn’t come">
          It can take a minute. Look in your junk or spam mail too. Still nothing? Choose{" "}
          <strong className="text-ink">Send a new code</strong>, and use the newest email.
        </Topic>
        <Topic question="The code doesn’t work">
          Check that you typed all the numbers. If you asked for more than one code, only the newest one works.
        </Topic>
        <Topic question="Not sure which email you used?">
          Try any other email you use. If none of them work, call your care team for help.
        </Topic>
      </ul>
      {canSignUp && (
        <p className="text-lead [text-wrap:pretty]">
          Never used MoveMint?{" "}
          {canSignUpFree && (
            <>
              <Link to="/join?flow=free" className="font-bold text-mint underline">
                Create a free account
              </Link>
              , or{" "}
            </>
          )}
          <Link to="/join" className="font-bold text-mint underline">
            {canSignUpFree ? "start" : "Start"} with the code from your care team
          </Link>
          .
        </p>
      )}
    </section>
  );
}
