import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AuthFailure } from "@/auth/providers.js";
import Button from "@/components/ui/Button.jsx";
import TextField, { FormError } from "@/components/ui/TextField.jsx";
import { looksLikeEmail } from "@/pages/SignIn.jsx";
import { InviteLinks, Page, SOMETHING_WRONG } from "@/components/clinician-invite/parts.jsx";

/** Step 1: their email, then the 6-digit code. A new address gets an account; one that has one signs in. */
export function SignInStep({ onSignedIn }) {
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
    if (!/^\d{6,8}$/.test(code.trim())) {
      setErrors({ code: "Type the numbers from the email, with no spaces." });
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
            We sent a code to <strong className="text-ink">{email}</strong>. Type it here.
          </p>
          <TextField
            ref={codeRef}
            label="Code from the email"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            error={errors.code}
          />
          <div className="flex flex-col gap-4 sm:flex-row">
            <Button type="submit" size="hero" disabled={busy}>
              {busy ? "Checking…" : "Continue"}
            </Button>
            <Button variant="secondary" onClick={() => (setSent(null), setCode(""), setErrors({}))}>
              Use another email
            </Button>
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
            : "Type the email address the invitation was sent to. We will email you a code. If you don’t have a MoveMint account yet, this makes one. There is no password."}
        </p>
        {!devMode && (
          <TextField
            ref={emailRef}
            label="Work email"
            type="email"
            inputMode="email"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={errors.email}
          />
        )}
        <FormError>{errors.form}</FormError>
        <div className="flex flex-col gap-4 sm:flex-row">
          <Button type="submit" size="hero" disabled={busy}>
            {devMode ? "Continue" : busy ? "Sending…" : "Email me a code"}
          </Button>
          <Button to="/welcome" variant="secondary">
            Back
          </Button>
        </div>
      </form>
    </Page>
  );
}
