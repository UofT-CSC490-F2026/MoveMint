import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AuthFailure } from "@/auth/providers.js";
import Button from "@/components/ui/Button.jsx";
import { HelpIcon, MailIcon, TeamIcon, TicketIcon } from "@/components/ui/Icons.jsx";
import StepLayout, { LINK, LinkCards } from "@/components/layout/StepLayout.jsx";
import TextField, { FormError, Notice } from "@/components/ui/TextField.jsx";
import { hasInvite } from "@/lib/invite.js";
import { OFFLINE } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

export const looksLikeEmail = (value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());

const SOMETHING_WRONG = "Something went wrong. Please try again.";
export const BUSINESS_EMAIL = "business@movemint.ca";

/**
 * Sign in with no password: the email, then the 6-digit code we email to it. Patients and clinicians
 * sign in the same way. With the dev token there's nothing to type: one button signs in.
 */
export default function SignIn() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState(location.state?.email ?? "");
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(null); // the code step, once a code is on its way
  const emailRef = useRef(null);
  const devMode = auth.providerKind === "dev";

  /** Where to go once signed in (or why not). */
  function after(status) {
    if (status === "needsCode") navigate("/join", { replace: true });
    else if (status === "needsInviteAccept") navigate("/clinician-invite", { replace: true });
    else if (status === "noClinic") navigate("/no-clinic", { replace: true });
    // Came from an emailed invite but already had an account: back to it, to join that clinician.
    else if (status === "signedIn" && hasInvite()) navigate("/join", { replace: true });
    else if (status === "signedIn") navigate("/", { replace: true });
    // signedOut: the token was refused, and they're already on Welcome with the reason.
    else if (status !== "signedOut") setErrors({ form: OFFLINE });
  }

  async function submit(event) {
    event.preventDefault();
    const found = {};
    if (!devMode) {
      if (!email.trim()) found.email = "Type your email.";
      else if (!looksLikeEmail(email)) found.email = "Check your email. It looks like name@example.com.";
    }
    setErrors(found);
    if (found.email) return emailRef.current?.focus();

    setBusy(true);
    auth.clearNotice();
    try {
      const result = await auth.startSignIn({ email });
      if (result.pending) setPending(result.pending);
      else after(result.status);
    } catch (error) {
      if (error instanceof AuthFailure && error.code === "not_confirmed") {
        // They made an account but never typed the code from the joining email: send a new one and
        // carry on joining from there.
        try {
          await auth.resendCode({ email });
        } catch {
          // the code step offers "Send a new code" too
        }
        navigate("/join?step=verify", { state: { email, resumeVerify: true } });
        return;
      }
      setErrors({ form: error instanceof AuthFailure ? error.message : SOMETHING_WRONG });
    } finally {
      setBusy(false);
    }
  }

  if (pending) {
    return (
      <CodeStep
        pending={pending}
        onSignedIn={after}
        onNewPending={setPending}
        onChangeEmail={() => {
          setPending(null);
          setErrors({});
        }}
      />
    );
  }

  return (
    <StepLayout
      steps={STEPS}
      title="Signing in takes 2 steps"
      step={devMode ? null : 1}
      below={<OtherWaysIn canSignUp={auth.canSignUp} canSignUpFree={auth.canSignUpFree} />}
    >
      <form onSubmit={submit} noValidate aria-labelledby="sign-in-heading" className="flex flex-col gap-6 md:gap-8">
        <header>
          {/* Not "Sign in": that's the button's job, and the same words on both read as two of one control. */}
          <PageTitle id="sign-in-heading">Welcome back</PageTitle>
          {!devMode && (
            <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
              Type the email you use for MoveMint. We will email you a code with 8 numbers. There is no password to
              remember.
            </p>
          )}
        </header>

        <Notice>{location.state?.notice}</Notice>

        {!devMode && (
          <TextField
            ref={emailRef}
            label="Email"
            type="email"
            inputMode="email"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            error={errors.email}
          />
        )}

        <FormError>{errors.form}</FormError>

        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
            {!devMode && <MailIcon className="size-9 shrink-0" />}
            {devMode ? (busy ? "Signing in…" : "Sign in") : busy ? "Sending…" : "Email me a code"}
          </Button>
          <Button to="/welcome" variant="secondary">
            Back
          </Button>
        </div>
      </form>
    </StepLayout>
  );
}

/** Sign in, step 2: the 6-digit code from the email. */
function CodeStep({ pending, onSignedIn, onNewPending, onChangeEmail }) {
  const auth = useAuth();
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [sentAgain, setSentAgain] = useState(false);
  const [busy, setBusy] = useState(false);
  const headingRef = useRef(null);
  const codeRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);

  async function submit(event) {
    event.preventDefault();
    if (!/^\d{6,8}$/.test(code.trim())) {
      setError("Type the 8 numbers from the email, with no spaces.");
      codeRef.current?.focus();
      return;
    }
    setBusy(true);
    setError("");
    setSentAgain(false);
    try {
      onSignedIn(await auth.finishSignIn(pending, code));
    } catch (failure) {
      setError(failure instanceof AuthFailure ? failure.message : SOMETHING_WRONG);
      setBusy(false);
      codeRef.current?.focus();
    }
  }

  async function sendAgain() {
    setError("");
    setSentAgain(false);
    try {
      const result = await auth.startSignIn({ email: pending.email });
      if (result.pending) {
        onNewPending(result.pending);
        setCode("");
        setSentAgain(true);
        codeRef.current?.focus();
      } else {
        onSignedIn(result.status);
      }
    } catch (failure) {
      setError(failure instanceof AuthFailure ? failure.message : SOMETHING_WRONG);
    }
  }

  return (
    <StepLayout steps={STEPS} title="Signing in takes 2 steps" step={2}>
      <form onSubmit={submit} noValidate aria-labelledby="code-step-heading" className="flex flex-col gap-6 md:gap-8">
        <header>
          <PageTitle ref={headingRef} tabIndex={-1} id="code-step-heading">
            Check your email
          </PageTitle>
          <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
            We sent a code with 8 numbers to <strong className="break-all text-ink">{pending.email}</strong>. It can
            take a minute to arrive. Check your junk mail too.
          </p>
        </header>

        <TextField
          ref={codeRef}
          label="Code from the email"
          size="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={8}
          value={code}
          onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
          error={error}
          inputClassName="max-w-xs tabular tracking-widest"
        />
        {sentAgain && <Notice>We sent a new code to {pending.email}. Use the newest email.</Notice>}
        {auth.providerKind === "mock" && <p className="text-body text-ink-soft">Demo mode: any 6 to 8 numbers work.</p>}

        <div className="flex flex-col items-start gap-4">
          <Button type="submit" size="hero" disabled={busy} className="w-full sm:w-auto sm:min-w-[20rem]">
            {busy ? "Checking…" : "Sign in"}
          </Button>
          <div className="flex flex-wrap gap-4">
            <Button variant="secondary" onClick={sendAgain}>
              Send a new code
            </Button>
            <Button variant="secondary" onClick={onChangeEmail}>
              Use a different email
            </Button>
          </div>
        </div>
      </form>
    </StepLayout>
  );
}

const STEPS = [
  { title: "Type your email", tip: "There is no password to remember." },
  {
    title: "Type the 6-number code we email you",
    tip: "It can take a minute to arrive. Look in your junk or spam mail too.",
  },
];

/** Below step 1: the other ways into MoveMint, each a small card. */
function OtherWaysIn({ canSignUp, canSignUpFree }) {
  const link = LINK;
  const ways = [
    canSignUp && {
      question: "New to MoveMint?",
      Icon: TicketIcon,
      action: canSignUpFree ? (
        <>
          <Link to="/join?flow=free" className={link}>
            Create a free account
          </Link>{" "}
          or{" "}
          <Link to="/join" className={link}>
            start with the code from your care team
          </Link>
        </>
      ) : (
        <Link to="/join" className={link}>
          Start with the code from your care team
        </Link>
      ),
    },
    {
      question: "Invited to join a clinic?",
      Icon: MailIcon,
      action: (
        <Link to="/clinician-invite" className={link}>
          Accept your invitation
        </Link>
      ),
    },
    // Clinics aren't self-service: we set each one up by hand, so a new clinic writes to us first.
    {
      question: "Want MoveMint for your clinic?",
      Icon: TeamIcon,
      action: (
        <>
          Email us and we will set it up for you:
          <a href={`mailto:${BUSINESS_EMAIL}`} className={`block whitespace-nowrap ${link}`}>
            {BUSINESS_EMAIL}
          </a>
        </>
      ),
    },
    // Help opens on its "Help signing in" section when it knows it came from here.
    {
      question: "Trouble signing in?",
      Icon: HelpIcon,
      action: (
        <>
          No email, or the code doesn’t work?{" "}
          <Link to="/help" state={{ from: "/sign-in" }} className={link}>
            See help with signing in
          </Link>
        </>
      ),
    },
  ];
  return <LinkCards id="other-ways-heading" heading="Other ways in" items={ways} />;
}
