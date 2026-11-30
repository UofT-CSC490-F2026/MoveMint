import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import { AuthFailure } from "../auth/providers.js";
import { AlertEmailSection, NameSection } from "../components/AccountSettings.jsx";
import Button from "../components/Button.jsx";
import { HeadingLevel } from "../components/Heading.jsx";
import { HelpIcon, MailIcon, PeopleIcon, TeamIcon } from "../components/Icons.jsx";
import StepLayout, { LINK, LinkCards } from "../components/StepLayout.jsx";
import TextField, { FormError } from "../components/TextField.jsx";
import { TimeZoneSection } from "./Settings.jsx";
import { BUSINESS_EMAIL, looksLikeEmail } from "./SignIn.jsx";

const SOMETHING_WRONG = "Something went wrong. Please try again.";
// Set when they accept, so the "check your details" step shows once, even across a reload.
const FIRST_RUN_KEY = "movemint.clinicianFirstRun";

const firstRun = {
  get: () => {
    try {
      return sessionStorage.getItem(FIRST_RUN_KEY) === "1";
    } catch {
      return false;
    }
  },
  set: (on) => {
    try {
      if (on) sessionStorage.setItem(FIRST_RUN_KEY, "1");
      else sessionStorage.removeItem(FIRST_RUN_KEY);
    } catch {
      // memory only: the step just won't survive a reload
    }
  },
};

/**
 * Where a clinic's emailed invitation lands (APP_URL/clinician-invite; the link carries nothing). They sign
 * in, or create their account, with the address the invitation went to; the backend finds the invitation by
 * that verified email. Then: accept it (or "This isn't me"), and check their details once.
 *
 * What shows comes from the sign-in status: signedOut → email and code; needsInviteAccept → the invitation;
 * needsCode → no invitation for this email; a patient → use your work email; a new clinician → their details.
 */
export default function ClinicianInvite() {
  const auth = useAuth();
  const [came, setCame] = useState(false); // signed in on this page (so a patient is told why, not redirected)
  const [showDetails, setShowDetails] = useState(firstRun.get);

  if (auth.status === "signedOut") return <SignInStep onSignedIn={() => setCame(true)} />;
  if (auth.status === "needsInviteAccept") return <AcceptStep onAccepted={() => (firstRun.set(true), setShowDetails(true))} />;
  if (auth.status === "needsCode") return <NoInvite />;
  if (auth.status === "noClinic") return <Navigate to="/no-clinic" replace />;
  if (auth.user?.role === "clinician") {
    return showDetails ? <FirstRun /> : <Navigate to="/clinician/patients" replace />;
  }
  if (auth.user?.role === "patient" && came) return <WorkEmail />;
  return <Navigate to="/" replace />;
}

const STEPS = [
  {
    title: "Type the email the invitation went to",
    tip: "New to MoveMint? This makes your account. There is no password.",
  },
  { title: "Type the 6-number code we email you", tip: "It can take a minute to arrive. Look in your junk or spam mail too." },
  { title: "Accept the invitation", tip: "Then check your name, alert email and time zone." },
];

/** Each step's page: the form in a card, with the joining steps beside it when `step` is set (see StepLayout). */
function Page({ title, children, headingRef, step = null, below = null }) {
  return (
    <StepLayout steps={STEPS} title={`Joining takes ${STEPS.length} steps`} step={step} below={below}>
      <section aria-labelledby="invite-heading" className="flex flex-col gap-6 md:gap-8">
        <h1 id="invite-heading" ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          {title}
        </h1>
        {children}
      </section>
    </StepLayout>
  );
}

/** Below step 1: for people who landed here by mistake, or have no invitation yet. */
function InviteLinks() {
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

/** Step 1: their email, then the 6-digit code. A new address gets an account; one that has one signs in. */
function SignInStep({ onSignedIn }) {
  const auth = useAuth();
  const devMode = auth.providerKind === "dev";
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(null); // { mode: "signup" | "signin", pending }
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const emailRef = useRef(null);
  const codeRef = useRef(null);

  async function sendCode(event) {
    event.preventDefault();
    if (!devMode && !looksLikeEmail(email)) {
      setErrors({ email: "Check the email. It looks like name@clinic.ca." });
      return emailRef.current?.focus();
    }
    setBusy(true);
    setErrors({});
    try {
      if (devMode) {
        const result = await auth.startSignIn({ email });
        onSignedIn(result.status);
        return;
      }
      try {
        await auth.signUp({ email });
        setSent({ mode: "signup" });
      } catch (failure) {
        if (!(failure instanceof AuthFailure && failure.code === "email_taken")) throw failure;
        try {
          const result = await auth.startSignIn({ email });
          if (result.pending) setSent({ mode: "signin", pending: result.pending });
          else onSignedIn(result.status);
        } catch (again) {
          // Made an account before but never typed the joining code: send that code again.
          if (!(again instanceof AuthFailure && again.code === "not_confirmed")) throw again;
          await auth.resendCode({ email });
          setSent({ mode: "signup" });
        }
      }
    } catch (failure) {
      setErrors({ form: failure instanceof AuthFailure ? failure.message : SOMETHING_WRONG });
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (sent) codeRef.current?.focus();
  }, [sent]);

  async function confirm(event) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code.trim())) {
      setErrors({ code: "Type the 6 numbers from the email, with no spaces." });
      return codeRef.current?.focus();
    }
    setBusy(true);
    setErrors({});
    try {
      if (sent.mode === "signup") {
        await auth.confirmSignUp({ email, code: code.trim() });
        onSignedIn(await auth.signInAfterSignUp({ email }));
      } else {
        onSignedIn(await auth.finishSignIn(sent.pending, code.trim()));
      }
    } catch (failure) {
      setErrors({ code: failure instanceof AuthFailure ? failure.message : SOMETHING_WRONG });
      setBusy(false);
      codeRef.current?.focus();
    }
  }

  if (sent) {
    return (
      <Page title="Check your email" step={2}>
        <form onSubmit={confirm} noValidate className="flex flex-col gap-6">
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            We sent a code with 6 numbers to <strong className="text-ink">{email}</strong>. Type it here.
          </p>
          <TextField ref={codeRef} label="Code from the email" inputMode="numeric" autoComplete="one-time-code"
            value={code} onChange={(e) => setCode(e.target.value)} error={errors.code} />
          <div className="flex flex-col gap-4 sm:flex-row">
            <Button type="submit" size="hero" disabled={busy}>{busy ? "Checking…" : "Continue"}</Button>
            <Button variant="secondary" onClick={() => (setSent(null), setCode(""), setErrors({}))}>Use another email</Button>
          </div>
        </form>
      </Page>
    );
  }

  return (
    <Page title="Join your clinic on MoveMint" step={devMode ? null : 1} below={<InviteLinks />}>
      <form onSubmit={sendCode} noValidate className="flex flex-col gap-6">
        <p className="text-lead text-ink-soft [text-wrap:pretty]">
          {devMode
            ? "Continue with the dev sign-in to see the invitation for it."
            : "Type the email address the invitation was sent to. We will email you a code with 6 numbers. If you don’t have a MoveMint account yet, this makes one. There is no password."}
        </p>
        {!devMode && (
          <TextField ref={emailRef} label="Work email" type="email" inputMode="email" autoComplete="username"
            autoCapitalize="none" spellCheck={false} value={email} onChange={(e) => setEmail(e.target.value)}
            error={errors.email} />
        )}
        <FormError>{errors.form}</FormError>
        <div className="flex flex-col gap-4 sm:flex-row">
          <Button type="submit" size="hero" disabled={busy}>
            {devMode ? "Continue" : busy ? "Sending…" : "Email me a code"}
          </Button>
          <Button to="/welcome" variant="secondary">Back</Button>
        </div>
      </form>
    </Page>
  );
}

/** Step 2: what the invitation says, and accept it. */
function AcceptStep({ onAccepted }) {
  const auth = useAuth();
  const navigate = useNavigate();
  const invite = auth.invite;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);

  const as = invite.role === "head" ? "as a head of the clinic" : "as a clinician";
  const who = invite.invitedByFirstName;

  if (invite.status === "expired") {
    return (
      <Page title="This invitation has run out" headingRef={headingRef}>
        <p className="text-lead [text-wrap:pretty]">
          Ask {who ?? "MoveMint"} to send you a new invitation to {invite.clinicName}.
        </p>
        <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">Sign out</Button>
      </Page>
    );
  }

  async function accept() {
    setBusy(true);
    setError("");
    try {
      onAccepted();
      const status = await auth.acceptInvite();
      if (status !== "signedIn") navigate("/", { replace: true });
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : SOMETHING_WRONG);
      setBusy(false);
    }
  }

  return (
    <Page title={`Hello, ${invite.firstName}`} headingRef={headingRef} step={3}>
      <p className="text-lead [text-wrap:pretty]">
        {who
          ? <>{who} invited you to join <strong>{invite.clinicName}</strong> {as}.</>
          : <>MoveMint set up <strong>{invite.clinicName}</strong> for you. You’ll join {as}.</>}
      </p>
      <p className="text-body text-ink-soft [text-wrap:pretty]">
        You’ll see the patients on your care teams. Everything you look at or change is recorded in each patient’s
        access history.
      </p>
      <FormError>{error}</FormError>
      <div className="flex flex-col gap-4 sm:flex-row">
        <Button size="hero" onClick={accept} disabled={busy}>{busy ? "Joining…" : "Accept and continue"}</Button>
        <Button variant="secondary" onClick={() => auth.signOut()}>This isn’t me</Button>
      </div>
    </Page>
  );
}

/** Step 3, once: the details their patients' alerts depend on. */
function FirstRun() {
  const auth = useAuth();
  const navigate = useNavigate();
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);
  return (
    <div className="flex max-w-3xl flex-col gap-6 text-base">
      <header>
        <h1 ref={headingRef} tabIndex={-1} className="text-[2rem] font-bold tracking-[-0.01em] outline-none">
          Welcome to {auth.user.clinic?.name ?? "your clinic"}
        </h1>
        <p className="mt-1 text-ink-soft">
          Check these before you start. “I feel unwell” alerts about your patients go to the email below, with the
          time in your time zone. You can change them later in Settings.
        </p>
      </header>
      <div className="clinician-compact flex flex-col gap-6 rounded-xl border border-ink/15 bg-white/70 p-5">
        <HeadingLevel level={2}>
          <NameSection />
          <AlertEmailSection />
          <TimeZoneSection clinician />
        </HeadingLevel>
      </div>
      <Button className="self-start" onClick={() => (firstRun.set(false), navigate("/clinician/patients", { replace: true }))}>
        Go to my patients
      </Button>
    </div>
  );
}

function NoInvite() {
  const auth = useAuth();
  return (
    <Page title="We couldn’t find an invitation">
      <p className="text-lead [text-wrap:pretty]">
        There is no clinic invitation for the email you signed in with. Check the invitation email and sign in with the
        address it was sent to, or ask your clinic to invite this address.
      </p>
      <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">Sign out and try again</Button>
    </Page>
  );
}

function WorkEmail() {
  const auth = useAuth();
  return (
    <Page title="Use your work email">
      <p className="text-lead [text-wrap:pretty]">
        This email already has a MoveMint patient account, so it can’t join a clinic. Sign out, then sign in with the
        work email your clinic invited.
      </p>
      <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">Sign out</Button>
    </Page>
  );
}
