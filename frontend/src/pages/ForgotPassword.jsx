import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import { AuthFailure, PASSWORD_MIN_LENGTH } from "../auth/providers.js";
import Button from "../components/Button.jsx";
import TextField, { FormError, Notice } from "../components/TextField.jsx";
import { looksLikeEmail } from "./SignIn.jsx";

/** Two steps: the email, then the code from the email and a new password. */
export default function ForgotPassword() {
  const auth = useAuth();
  const navigate = useNavigate();
  const [step, setStep] = useState("email"); // email | reset
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [sentAgain, setSentAgain] = useState(false);
  const headingRef = useRef(null);
  const fieldRef = useRef(null);
  const passwordRef = useRef(null);

  useEffect(() => headingRef.current?.focus(), [step]);

  const failMessage = (error) =>
    error instanceof AuthFailure ? error.message : "Something went wrong. Please try again.";

  async function sendCode(event) {
    event?.preventDefault();
    if (!email.trim()) return (setErrors({ email: "Type your email." }), fieldRef.current?.focus());
    if (!looksLikeEmail(email)) {
      return (setErrors({ email: "Check your email. It looks like name@example.com." }), fieldRef.current?.focus());
    }
    setErrors({});
    setBusy(true);
    try {
      await auth.forgotPassword({ email });
      if (step === "reset") setSentAgain(true);
      setStep("reset");
    } catch (error) {
      setErrors({ form: failMessage(error) });
    } finally {
      setBusy(false);
    }
  }

  async function reset(event) {
    event.preventDefault();
    const found = {};
    if (!/^\d{6}$/.test(code.trim())) found.code = "The code in the email has 6 numbers.";
    if (password.length < PASSWORD_MIN_LENGTH) found.password = `Your new password needs at least ${PASSWORD_MIN_LENGTH} characters.`;
    setErrors(found);
    if (found.code) return fieldRef.current?.focus();
    if (found.password) return passwordRef.current?.focus();
    setBusy(true);
    try {
      await auth.confirmForgotPassword({ email, code: code.trim(), password });
      navigate("/sign-in", { state: { notice: "Your password is changed. Sign in with your new password.", email } });
    } catch (error) {
      const field = { wrong_code: "code", code_expired: "code", weak_password: "password" }[error.code] ?? "form";
      setErrors({ [field]: failMessage(error) });
      setBusy(false);
    }
  }

  if (!auth.canResetPassword) {
    return (
      <section className="max-w-3xl">
        <h1 className="text-display font-bold tracking-[-0.02em]">Forgot your password?</h1>
        <p className="mt-4 text-lead text-ink-soft">Password reset isn’t set up on this computer.</p>
        <Button to="/sign-in" variant="secondary" className="mt-8">
          Back to sign in
        </Button>
      </section>
    );
  }

  if (step === "email") {
    return (
      <form onSubmit={sendCode} noValidate aria-labelledby="forgot-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
        <header>
          <h1 id="forgot-heading" ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
            Forgot your password?
          </h1>
          <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
            Type the email you use for MoveMint. We will email you a code to make a new password.
          </p>
        </header>
        <TextField
          ref={fieldRef}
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
        <FormError>{errors.form}</FormError>
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
            {busy ? "Sending…" : "Send me a code"}
          </Button>
          <Button to="/sign-in" variant="secondary">
            Back to sign in
          </Button>
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={reset} noValidate aria-labelledby="reset-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1 id="reset-heading" ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          Make a new password
        </h1>
        <p className="mt-3 text-lead [text-wrap:pretty]">
          If there is an account for {email.trim()}, we sent it a code with 6 numbers. It can take a few minutes.
        </p>
      </header>
      {sentAgain && <Notice>We sent a new code.</Notice>}
      <TextField
        ref={fieldRef}
        label="Code from the email"
        size="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        value={code}
        onChange={(event) => setCode(event.target.value)}
        error={errors.code}
        inputClassName="max-w-xs"
      />
      <TextField
        ref={passwordRef}
        label="New password"
        hint={`At least ${PASSWORD_MIN_LENGTH} characters. A few words you will remember work well.`}
        type="password"
        autoComplete="new-password"
        value={password}
        onChange={(event) => setPassword(event.target.value)}
        error={errors.password}
      />
      {auth.providerKind === "mock" && <p className="text-body text-ink-soft">Demo mode: any 6 numbers work.</p>}
      <FormError>{errors.form}</FormError>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
          {busy ? "Saving…" : "Save new password"}
        </Button>
        <div className="flex flex-wrap gap-4">
          <Button variant="secondary" onClick={() => sendCode()} disabled={busy}>
            Send a new code
          </Button>
          <Button variant="secondary" onClick={() => (setStep("email"), setErrors({}))}>
            Back
          </Button>
        </div>
      </div>
    </form>
  );
}
