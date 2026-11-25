import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import { AuthFailure } from "../auth/providers.js";
import Button from "../components/Button.jsx";
import TextField, { FormError, Notice } from "../components/TextField.jsx";

export const looksLikeEmail = (value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());

export default function SignIn() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState(location.state?.email ?? "");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [challenge, setChallenge] = useState(null); // the MFA step, when the account has one
  const emailRef = useRef(null);
  const passwordRef = useRef(null);
  const devMode = auth.providerKind === "dev";

  async function submit(event) {
    event.preventDefault();
    const found = {};
    if (!devMode) {
      if (!email.trim()) found.email = "Type your email.";
      else if (!looksLikeEmail(email)) found.email = "Check your email. It looks like name@example.com.";
      if (!password) found.password = "Type your password.";
    }
    setErrors(found);
    if (found.email) return emailRef.current?.focus();
    if (found.password) return passwordRef.current?.focus();

    setBusy(true);
    auth.clearNotice();
    try {
      const status = await auth.signIn({ email, password });
      if (status?.challenge) {
        setChallenge(status.challenge.kind === "setup" ? await auth.setupMfa(status.challenge) : status.challenge);
        return;
      }
      if (status === "needsCode") navigate("/join", { replace: true });
      else if (status === "signedIn") navigate("/", { replace: true });
      else setErrors({ form: "We couldn't reach MoveMint. Check that your internet is on, then try again." });
    } catch (error) {
      if (error instanceof AuthFailure && error.code === "not_confirmed") {
        navigate("/join?step=verify", { state: { email, password, resumeVerify: true } });
        return;
      }
      setErrors({ form: error instanceof AuthFailure ? error.message : "Something went wrong. Please try again." });
    } finally {
      setBusy(false);
    }
  }

  if (challenge) {
    return (
      <SecondStep
        challenge={challenge}
        onStartAgain={(message) => {
          setChallenge(null);
          setPassword("");
          setErrors(message ? { form: message } : {});
        }}
      />
    );
  }

  return (
    <form onSubmit={submit} noValidate aria-labelledby="sign-in-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1 id="sign-in-heading" className="text-display font-bold tracking-[-0.02em]">
          Sign in
        </h1>
        <p className="mt-3 text-lead text-ink-soft">Use the email and password you made for MoveMint.</p>
      </header>

      <Notice>{location.state?.notice}</Notice>

      {!devMode && (
        <>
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
          <TextField
            ref={passwordRef}
            label="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            error={errors.password}
          />
          {auth.canResetPassword && (
            <Link to="/forgot-password" className="inline-flex min-h-12 items-center self-start text-lead font-bold text-mint underline">
              Forgot your password?
            </Link>
          )}
        </>
      )}

      <FormError>{errors.form}</FormError>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
          {busy ? "Signing in…" : "Sign in"}
        </Button>
        <Button to="/welcome" variant="secondary">
          Back
        </Button>
      </div>

      {auth.canSignUp && (
        <p className="text-lead [text-wrap:pretty]">
          New to MoveMint?{" "}
          <Link to="/join" className="font-bold text-mint underline">
            Start with the code from your care team
          </Link>
          .
        </p>
      )}
    </form>
  );
}

/**
 * The second sign-in step (MFA, for clinicians): the 6-digit code from an authenticator app or a text.
 * The first time, it shows the key to add MoveMint to an authenticator app.
 */
function SecondStep({ challenge, onStartAgain }) {
  const auth = useAuth();
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const headingRef = useRef(null);
  const codeRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);
  const setup = challenge.kind === "setup";

  async function submit(event) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code.trim())) {
      setError("Type the 6 numbers, with no spaces.");
      codeRef.current?.focus();
      return;
    }
    setBusy(true);
    setError("");
    try {
      const status = await auth.answerChallenge(challenge, code);
      navigate(status === "needsCode" ? "/join" : "/", { replace: true });
    } catch (failure) {
      if (failure instanceof AuthFailure && failure.code === "session_expired") {
        onStartAgain(failure.message);
        return;
      }
      setError(failure instanceof AuthFailure ? failure.message : "Something went wrong. Please try again.");
      setBusy(false);
      codeRef.current?.focus();
    }
  }

  const where =
    challenge.via === "sms"
      ? `We texted a 6-digit code${challenge.destination ? ` to ${challenge.destination}` : ""}.`
      : "Open your authenticator app and find MoveMint. Type the 6-digit code it shows now.";

  return (
    <form onSubmit={submit} noValidate aria-labelledby="second-step-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1 ref={headingRef} tabIndex={-1} id="second-step-heading" className="text-display font-bold tracking-[-0.02em] outline-none">
          {setup ? "Set up your sign-in code" : "Enter your sign-in code"}
        </h1>
        <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
          {setup ? "Your account needs a code from an app each time you sign in. This keeps patients’ information safe." : where}
        </p>
      </header>

      {setup && (
        <ol className="flex list-decimal flex-col gap-3 pl-7 text-lead">
          <li>Open an authenticator app on your phone, such as Google Authenticator or Microsoft Authenticator.</li>
          <li>
            Add an account and choose to type a key. Name it MoveMint, and type this key:
            <code className="tabular mt-2 block w-fit select-all rounded-control bg-ground-deep px-4 py-3 text-title font-bold tracking-widest">
              {challenge.secret?.match(/.{1,4}/g)?.join(" ")}
            </code>
          </li>
          <li>Type the 6-digit code the app shows.</li>
        </ol>
      )}

      <TextField
        ref={codeRef}
        label="6-digit code"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        value={code}
        onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
        error={error}
        inputClassName="max-w-xs tabular tracking-widest"
      />

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
          {busy ? "Checking…" : "Sign in"}
        </Button>
        <Button variant="secondary" onClick={() => onStartAgain(null)}>
          Start again
        </Button>
      </div>
    </form>
  );
}
