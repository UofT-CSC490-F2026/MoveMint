import { useEffect, useRef, useState } from "react";
import { signedInEmail } from "@/auth/tokens.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AuthFailure } from "@/auth/providers.js";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";
import TextField, { FormError, Notice } from "@/components/ui/TextField.jsx";
import { EMAIL, SIX_DIGITS, message } from "@/components/settings/accountFields.js";

/**
 * Settings > Your email (patients and clinicians): the email they sign in with. Step 1: the new email;
 * Cognito sends a 6-digit code to it. Step 2: the code. Nothing changes until the code is right.
 * For clinicians this isn't where unwell alerts go (that's "Unwell alerts").
 */
export function EmailSection() {
  const auth = useAuth();
  const [step, setStep] = useState("idle"); // idle | email | code
  const [email, setEmail] = useState(() => signedInEmail());
  const [draft, setDraft] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const emailRef = useRef(null);
  const codeRef = useRef(null);
  const changeRef = useRef(null);
  const clinician = auth.user?.role === "clinician";

  useEffect(() => {
    if (step === "email") emailRef.current?.focus();
    if (step === "code") codeRef.current?.focus();
  }, [step]);

  function reset(notice = "") {
    setStep("idle");
    setDraft("");
    setCode("");
    setError("");
    setFormError("");
    setDone(notice);
    setTimeout(() => changeRef.current?.focus());
  }

  async function sendCode(event) {
    event.preventDefault();
    const next = draft.trim();
    if (!EMAIL.test(next)) {
      setError("Type a full email address, like name@example.com.");
      return emailRef.current?.focus();
    }
    if (next.toLowerCase() === (email ?? "").toLowerCase()) {
      setError("That’s the email you use now. Type a different one.");
      return emailRef.current?.focus();
    }
    setBusy(true);
    setError("");
    setFormError("");
    try {
      await auth.changeEmail(next);
      setStep("code");
    } catch (failure) {
      const code_ = failure instanceof AuthFailure ? failure.code : null;
      if (code_ === "email_in_use" || code_ === "bad_email") {
        setError(failure.message);
        emailRef.current?.focus();
      } else setFormError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function confirm(event) {
    event.preventDefault();
    if (!SIX_DIGITS.test(code.trim())) {
      setError("The code in the email has 6 numbers.");
      return codeRef.current?.focus();
    }
    setBusy(true);
    setError("");
    setFormError("");
    try {
      const saved = await auth.confirmEmail(code.trim());
      setEmail(saved ?? draft.trim().toLowerCase());
      reset(`Done. Sign in with ${saved ?? draft.trim().toLowerCase()} from now on. Your sign-in codes will go there.`);
    } catch (failure) {
      const code_ = failure instanceof AuthFailure ? failure.code : null;
      if (code_ === "wrong_code" || code_ === "code_expired") {
        setError(failure.message);
        codeRef.current?.focus();
      } else setFormError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function resend() {
    setFormError("");
    try {
      await auth.resendEmailCode();
      setDone("We sent a new code.");
    } catch (failure) {
      setFormError(message(failure));
    }
  }

  return (
    <section aria-labelledby="email-heading" className="flex flex-col gap-4">
      <Heading id="email-heading">Your email</Heading>
      {!auth.canChangeEmail ? (
        <p className="text-lead text-ink-soft">Your email can’t be changed while signed in with a test account.</p>
      ) : step === "idle" ? (
        <>
          <p className="text-lead [text-wrap:pretty]">
            {email ? (
              <>
                You sign in with <strong className="break-all">{email}</strong>.
              </>
            ) : (
              "You sign in with your email."
            )}
            {" Your sign-in codes are sent there."}
            {clinician && " This isn’t where unwell alerts go: that’s “Unwell alerts”, above."}
          </p>
          <Notice>{done}</Notice>
          <Button
            ref={changeRef}
            variant="secondary"
            className="self-start"
            onClick={() => (setDone(""), setStep("email"))}
          >
            Change email
          </Button>
        </>
      ) : step === "email" ? (
        <form onSubmit={sendCode} noValidate className="flex flex-col gap-6">
          <p className="text-lead font-bold">Step 1 of 2: your new email</p>
          <FormError>{formError}</FormError>
          <TextField
            ref={emailRef}
            label="New email"
            type="email"
            inputMode="email"
            autoComplete="email"
            autoCapitalize="none"
            spellCheck={false}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            error={error}
          />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Sending…" : "Send me a code"}
            </Button>
            <Button variant="secondary" onClick={() => reset()}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <form onSubmit={confirm} noValidate className="flex flex-col gap-6">
          <p className="text-lead font-bold">Step 2 of 2: check your new email</p>
          <p className="text-lead [text-wrap:pretty]">
            We sent a code with 6 numbers to <strong className="break-all">{draft.trim()}</strong>. Until you type it
            here, you still sign in with your old email, and your sign-in codes still go there.
          </p>
          <FormError>{formError}</FormError>
          <Notice>{done}</Notice>
          <TextField
            ref={codeRef}
            label="Code from the email"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            error={error}
            inputClassName="max-w-xs tabular tracking-widest"
          />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Checking…" : "Change my email"}
            </Button>
            <Button variant="secondary" onClick={resend}>
              Send the code again
            </Button>
            <Button variant="secondary" onClick={() => reset()}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
