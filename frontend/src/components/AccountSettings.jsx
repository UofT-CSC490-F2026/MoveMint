import { useEffect, useRef, useState } from "react";
import { ApiError, getAlertEmail, getMyBirthYear, setAlertEmail, setMyBirthYear, setMyName } from "../api/index.js";
import { signedInEmail } from "../auth/tokens.js";
import { useAuth } from "../auth/AuthContext.jsx";
import { AuthFailure, PASSWORD_MIN_LENGTH } from "../auth/providers.js";
import Button from "./Button.jsx";
import TextField, { FormError, Notice } from "./TextField.jsx";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const SIX_DIGITS = /^\d{6}$/;
const message = (failure) =>
  failure instanceof AuthFailure || failure instanceof ApiError ? failure.message : "Something went wrong. Please try again.";

/** Settings > Password: change it while signed in (current password, then the new one twice). */
export function PasswordSection() {
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ current: "", next: "", again: "" });
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const currentRef = useRef(null);
  const nextRef = useRef(null);
  const againRef = useRef(null);
  const changeRef = useRef(null);

  useEffect(() => {
    if (open) currentRef.current?.focus();
  }, [open]);

  const set = (field) => (event) => setForm((f) => ({ ...f, [field]: event.target.value }));

  function close(notice = "") {
    setOpen(false);
    setForm({ current: "", next: "", again: "" });
    setErrors({});
    setFormError("");
    setDone(notice);
    setTimeout(() => changeRef.current?.focus());
  }

  async function submit(event) {
    event.preventDefault();
    const found = {};
    if (!form.current) found.current = "Type your current password.";
    if (form.next.length < PASSWORD_MIN_LENGTH) found.next = `Use at least ${PASSWORD_MIN_LENGTH} characters.`;
    else if (form.next === form.current) found.next = "Your new password must be different from your current one.";
    if (!found.next && form.again !== form.next) found.again = "This doesn’t match the new password. Type it again.";
    setErrors(found);
    setFormError("");
    const first = found.current ? currentRef : found.next ? nextRef : found.again ? againRef : null;
    if (first) {
      first.current?.focus();
      return;
    }
    setBusy(true);
    try {
      await auth.changePassword({ currentPassword: form.current, newPassword: form.next });
      close("Your password was changed. Use the new one next time you sign in.");
    } catch (failure) {
      if (failure instanceof AuthFailure && failure.code === "wrong_current_password") {
        setErrors({ current: failure.message });
        currentRef.current?.focus();
      } else if (failure instanceof AuthFailure && failure.code === "weak_password") {
        setErrors({ next: failure.message });
        nextRef.current?.focus();
      } else {
        setFormError(message(failure));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="password-heading" className="flex flex-col gap-4">
      <h2 id="password-heading" className="text-title font-bold">
        Your password
      </h2>
      {!auth.canChangePassword ? (
        <p className="text-lead text-ink-soft">Passwords can’t be changed on this computer.</p>
      ) : open ? (
        <form onSubmit={submit} noValidate className="flex flex-col gap-6">
          <FormError>{formError}</FormError>
          <TextField ref={currentRef} label="Current password" type="password" autoComplete="current-password"
            value={form.current} onChange={set("current")} error={errors.current} />
          <TextField ref={nextRef} label="New password" hint={`At least ${PASSWORD_MIN_LENGTH} characters.`}
            type="password" autoComplete="new-password" value={form.next} onChange={set("next")} error={errors.next} />
          <TextField ref={againRef} label="New password again" type="password" autoComplete="new-password"
            value={form.again} onChange={set("again")} error={errors.again} />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Changing…" : "Change password"}
            </Button>
            <Button variant="secondary" onClick={() => close()}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <>
          <Notice>{done}</Notice>
          <Button ref={changeRef} variant="secondary" className="self-start" onClick={() => (setDone(""), setOpen(true))}>
            Change password
          </Button>
        </>
      )}
    </section>
  );
}

/**
 * Settings > Sign-in app (clinicians): move the 6-digit codes to a new authenticator app, e.g. on a new
 * phone. Step 1 proves who they are with their password and a code from the current app; step 2 adds
 * MoveMint to the new app and checks one of its codes. The old app works until step 2 succeeds.
 */
export function AuthenticatorSection() {
  const auth = useAuth();
  const [step, setStep] = useState("idle"); // idle | prove | add
  const [form, setForm] = useState({ password: "", oldCode: "", newCode: "" });
  const [secret, setSecret] = useState("");
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const passwordRef = useRef(null);
  const oldCodeRef = useRef(null);
  const newCodeRef = useRef(null);
  const addHeadingRef = useRef(null);
  const changeRef = useRef(null);

  useEffect(() => {
    if (step === "prove") passwordRef.current?.focus();
    if (step === "add") addHeadingRef.current?.focus();
  }, [step]);

  const setField = (field, digitsOnly) => (event) =>
    setForm((f) => ({ ...f, [field]: digitsOnly ? event.target.value.replace(/\D/g, "") : event.target.value }));

  function reset(notice = "") {
    setStep("idle");
    setForm({ password: "", oldCode: "", newCode: "" });
    setSecret("");
    setErrors({});
    setFormError("");
    setDone(notice);
    setTimeout(() => changeRef.current?.focus());
  }

  async function prove(event) {
    event.preventDefault();
    const found = {};
    if (!form.password) found.password = "Type your password.";
    if (!SIX_DIGITS.test(form.oldCode)) found.oldCode = "Type the 6 numbers your current app shows, with no spaces.";
    setErrors(found);
    setFormError("");
    if (found.password) return passwordRef.current?.focus();
    if (found.oldCode) return oldCodeRef.current?.focus();
    setBusy(true);
    try {
      const result = await auth.startMfaChange({ password: form.password, code: form.oldCode });
      setSecret(result.secret);
      setForm((f) => ({ ...f, password: "", oldCode: "" }));
      setStep("add");
    } catch (failure) {
      const code = failure instanceof AuthFailure ? failure.code : null;
      if (code === "wrong_current_password") {
        setErrors({ password: failure.message });
        passwordRef.current?.focus();
      } else if (code === "wrong_mfa_code") {
        setErrors({ oldCode: failure.message });
        oldCodeRef.current?.focus();
      } else {
        setFormError(message(failure));
      }
    } finally {
      setBusy(false);
    }
  }

  async function finish(event) {
    event.preventDefault();
    if (!SIX_DIGITS.test(form.newCode)) {
      setErrors({ newCode: "Type the 6 numbers the new app shows, with no spaces." });
      return newCodeRef.current?.focus();
    }
    setErrors({});
    setFormError("");
    setBusy(true);
    try {
      await auth.finishMfaChange(form.newCode);
      reset("Done. From now on, use the code from your new app to sign in. You can remove MoveMint from the old one.");
    } catch (failure) {
      if (failure instanceof AuthFailure && failure.code === "wrong_mfa_code") {
        setErrors({ newCode: "That code didn’t match. Check the key was typed exactly, then type the code the new app shows now." });
        newCodeRef.current?.focus();
      } else {
        setFormError(message(failure));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="authenticator-heading" className="flex flex-col gap-4">
      <h2 id="authenticator-heading" className="text-title font-bold">
        Your sign-in app
      </h2>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        You sign in with a 6-digit code from an authenticator app. Got a new phone? Move MoveMint to it here while you
        still have the old one.
      </p>

      {!auth.canChangeMfa && <p className="text-lead text-ink-soft">The sign-in app can’t be changed on this computer.</p>}

      {auth.canChangeMfa && step === "idle" && (
        <>
          <Notice>{done}</Notice>
          <Button ref={changeRef} variant="secondary" className="self-start" onClick={() => (setDone(""), setStep("prove"))}>
            Use a new sign-in app
          </Button>
        </>
      )}

      {step === "prove" && (
        <form onSubmit={prove} noValidate aria-label="Check it’s you" className="flex flex-col gap-6">
          <p className="text-lead font-bold">Step 1 of 2: check it’s you</p>
          <FormError>{formError}</FormError>
          <TextField ref={passwordRef} label="Your password" type="password" autoComplete="current-password"
            value={form.password} onChange={setField("password")} error={errors.password} />
          <TextField ref={oldCodeRef} label="6-digit code from your current app" inputMode="numeric"
            autoComplete="one-time-code" maxLength={6} value={form.oldCode} onChange={setField("oldCode", true)}
            error={errors.oldCode} inputClassName="max-w-xs tabular tracking-widest" />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Checking…" : "Continue"}
            </Button>
            <Button variant="secondary" onClick={() => reset()}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      {step === "add" && (
        <form onSubmit={finish} noValidate aria-labelledby="add-app-heading" className="flex flex-col gap-6">
          <p ref={addHeadingRef} tabIndex={-1} id="add-app-heading" className="text-lead font-bold outline-none">
            Step 2 of 2: add MoveMint to your new app
          </p>
          <ol className="flex list-decimal flex-col gap-3 pl-7 text-lead">
            <li>On your new phone, open an authenticator app, such as Google Authenticator or Microsoft Authenticator.</li>
            <li>
              Add an account and choose to type a key. Name it MoveMint, and type this key:
              <code className="tabular mt-2 block w-fit select-all rounded-control bg-ground-deep px-4 py-3 text-title font-bold tracking-widest">
                {secret.match(/.{1,4}/g)?.join(" ")}
              </code>
            </li>
            <li>Type the 6-digit code the new app shows.</li>
          </ol>
          <FormError>{formError}</FormError>
          <TextField ref={newCodeRef} label="6-digit code from your new app" inputMode="numeric"
            autoComplete="one-time-code" maxLength={6} value={form.newCode} onChange={setField("newCode", true)}
            error={errors.newCode} inputClassName="max-w-xs tabular tracking-widest" />
          <p className="text-body text-ink-soft [text-wrap:pretty]">
            Until this step is done, your old app keeps working.
          </p>
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Checking…" : "Switch to the new app"}
            </Button>
            <Button variant="secondary" onClick={() => reset()}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      <div className="rounded-control border-4 border-ink/20 p-5">
        <p className="text-lead font-bold">Lost your phone?</p>
        <p className="mt-1 text-lead text-ink-soft [text-wrap:pretty]">
          You can’t do this without the old app. Ask your MoveMint administrator to reset your sign-in app. Next time
          you sign in, you’ll set up the new one.
        </p>
      </div>
    </section>
  );
}

/** Settings > Unwell alerts (clinicians): the email that gets an alert when a patient reports feeling unwell. */
export function AlertEmailSection() {
  const [status, setStatus] = useState("loading"); // loading | ready | error
  const [email, setEmail] = useState(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [again, setAgain] = useState("");
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const draftRef = useRef(null);
  const againRef = useRef(null);
  const changeRef = useRef(null);

  useEffect(() => {
    let current = true;
    getAlertEmail()
      .then((data) => current && (setEmail(data?.email || null), setStatus("ready")))
      .catch(() => current && setStatus("error"));
    return () => {
      current = false;
    };
  }, []);

  useEffect(() => {
    if (open) draftRef.current?.focus();
  }, [open]);

  function close(notice = "") {
    setOpen(false);
    setErrors({});
    setFormError("");
    setDone(notice);
    setTimeout(() => changeRef.current?.focus());
  }

  async function submit(event) {
    event.preventDefault();
    const next = draft.trim();
    const found = {};
    if (!EMAIL.test(next)) found.draft = "Type a full email address, like name@clinic.ca.";
    else if (again.trim().toLowerCase() !== next.toLowerCase()) found.again = "This doesn’t match. Type the email again.";
    setErrors(found);
    setFormError("");
    if (found.draft) return draftRef.current?.focus();
    if (found.again) return againRef.current?.focus();
    setBusy(true);
    try {
      const saved = await setAlertEmail(next);
      setEmail(saved.email);
      close(`Saved. Unwell alerts now go to ${saved.email}.`);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 422) {
        setErrors({ draft: failure.message });
        draftRef.current?.focus();
      } else {
        setFormError(message(failure));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="alerts-heading" className="flex flex-col gap-4">
      <h2 id="alerts-heading" className="text-title font-bold">
        Unwell alerts
      </h2>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        When one of your patients presses “I feel unwell”, we email this address straight away.
      </p>
      {status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting your alert email…
        </p>
      )}
      {status === "error" && (
        <p role="alert" className="text-lead">
          We could not load your alert email right now. Check that your internet is on.
        </p>
      )}
      {status === "ready" && !open && (
        <>
          {email ? (
            <p className="text-lead">
              Alerts go to <strong className="break-all">{email}</strong>.
            </p>
          ) : (
            <FormError>No alert email is set, so you won’t be emailed when a patient feels unwell. Add one now.</FormError>
          )}
          <Notice>{done}</Notice>
          <Button
            ref={changeRef}
            variant="secondary"
            className="self-start"
            onClick={() => (setDraft(email ?? ""), setAgain(""), setDone(""), setOpen(true))}
          >
            {email ? "Change alert email" : "Add alert email"}
          </Button>
        </>
      )}
      {status === "ready" && open && (
        <form onSubmit={submit} noValidate className="flex flex-col gap-6">
          <FormError>{formError}</FormError>
          <TextField ref={draftRef} label="Alert email" hint="Use an inbox someone checks every working day."
            type="email" autoComplete="email" value={draft} onChange={(e) => setDraft(e.target.value)} error={errors.draft} />
          <TextField ref={againRef} label="Alert email again" type="email" autoComplete="off" value={again}
            onChange={(e) => setAgain(e.target.value)} error={errors.again} />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save alert email"}
            </Button>
            <Button variant="secondary" onClick={() => close()}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

/**
 * Settings > Year of birth (patients): add it if they joined before it was asked, or fix a mistake.
 * Their care team uses their age; only the year is kept.
 */
export function BirthYearSection() {
  const [status, setStatus] = useState("loading"); // loading | ready | error
  const [year, setYear] = useState(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const fieldRef = useRef(null);
  const changeRef = useRef(null);

  useEffect(() => {
    let current = true;
    getMyBirthYear()
      .then((data) => current && (setYear(data?.birthYear ?? null), setStatus("ready")))
      .catch(() => current && setStatus("error"));
    return () => {
      current = false;
    };
  }, []);

  useEffect(() => {
    if (open) fieldRef.current?.focus();
  }, [open]);

  function close(notice = "") {
    setOpen(false);
    setError("");
    setDone(notice);
    setTimeout(() => changeRef.current?.focus());
  }

  async function submit(event) {
    event.preventDefault();
    const value = draft.trim();
    if (!/^\d{4}$/.test(value)) {
      setError("Type the year you were born, with 4 numbers, like 1948.");
      return fieldRef.current?.focus();
    }
    setBusy(true);
    setError("");
    try {
      const saved = await setMyBirthYear(Number(value));
      setYear(saved.birthYear);
      close(`Saved. Your care team will see that you were born in ${saved.birthYear}.`);
    } catch (failure) {
      setError(message(failure));
      fieldRef.current?.focus();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="birth-year-heading" id="birth-year" className="flex flex-col gap-4">
      <h2 id="birth-year-heading" className="text-title font-bold">
        Your year of birth
      </h2>
      {status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting your year of birth…
        </p>
      )}
      {status === "error" && (
        <p role="alert" className="text-lead">
          We could not load this right now. Check that your internet is on.
        </p>
      )}
      {status === "ready" && !open && (
        <>
          <p className="text-lead [text-wrap:pretty]">
            {year ? (
              <>You were born in <strong>{year}</strong>. Your care team uses your age to choose exercises that suit you.</>
            ) : (
              "You haven’t added it yet. Your care team uses your age to choose exercises that suit you. We only keep the year."
            )}
          </p>
          <Notice>{done}</Notice>
          <Button ref={changeRef} variant="secondary" className="self-start"
            onClick={() => (setDraft(year ? String(year) : ""), setDone(""), setOpen(true))}>
            {year ? "Change year of birth" : "Add year of birth"}
          </Button>
        </>
      )}
      {status === "ready" && open && (
        <form onSubmit={submit} noValidate className="flex flex-col gap-6">
          <TextField ref={fieldRef} label="Year you were born" hint="4 numbers, like 1948" inputMode="numeric"
            autoComplete="bday-year" maxLength={4} value={draft} onChange={(e) => setDraft(e.target.value)}
            error={error} inputClassName="tabular max-w-xs" />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save year of birth"}
            </Button>
            <Button variant="secondary" onClick={() => close()}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

/** Settings > Your name (patients and clinicians): what MoveMint calls them, and what their care team sees. */
export function NameSection() {
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const fieldRef = useRef(null);
  const changeRef = useRef(null);
  const patient = auth.user?.role === "patient";

  useEffect(() => {
    if (open) fieldRef.current?.focus();
  }, [open]);

  function close(notice = "") {
    setOpen(false);
    setError("");
    setDone(notice);
    setTimeout(() => changeRef.current?.focus());
  }

  async function submit(event) {
    event.preventDefault();
    const name = draft.trim().replace(/\s+/g, " ");
    if (!name) {
      setError("Type your first name.");
      return fieldRef.current?.focus();
    }
    setBusy(true);
    setError("");
    try {
      await setMyName(name);
      await auth.retry(); // everywhere the app shows their name, at once
      close(`Saved. We’ll call you ${name}.`);
    } catch (failure) {
      setError(message(failure));
      fieldRef.current?.focus();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="name-heading" className="flex flex-col gap-4">
      <h2 id="name-heading" className="text-title font-bold">
        Your name
      </h2>
      {open ? (
        <form onSubmit={submit} noValidate className="flex flex-col gap-6">
          <TextField ref={fieldRef} label="Your first name" autoComplete="given-name" maxLength={100} value={draft}
            onChange={(e) => setDraft(e.target.value)} error={error} inputClassName="max-w-xl" />
          <div className="flex flex-wrap gap-4">
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save name"}
            </Button>
            <Button variant="secondary" onClick={() => close()}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <>
          <p className="text-lead [text-wrap:pretty]">
            We call you <strong>{auth.user?.firstName}</strong>.
            {patient ? " Your care team sees this name too." : " Your patients’ alerts and notes show this name."}
          </p>
          <Notice>{done}</Notice>
          <Button ref={changeRef} variant="secondary" className="self-start"
            onClick={() => (setDraft(auth.user?.firstName ?? ""), setDone(""), setOpen(true))}>
            Change name
          </Button>
        </>
      )}
    </section>
  );
}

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
      reset(`Done. Sign in with ${saved ?? draft.trim().toLowerCase()} from now on.`);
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
      <h2 id="email-heading" className="text-title font-bold">
        Your email
      </h2>
      {!auth.canChangeEmail ? (
        <p className="text-lead text-ink-soft">Your email can’t be changed on this computer.</p>
      ) : step === "idle" ? (
        <>
          <p className="text-lead [text-wrap:pretty]">
            {email ? <>You sign in with <strong className="break-all">{email}</strong>.</> : "You sign in with your email."}
            {clinician && " This isn’t where unwell alerts go: that’s “Unwell alerts”, above."}
          </p>
          <Notice>{done}</Notice>
          <Button ref={changeRef} variant="secondary" className="self-start" onClick={() => (setDone(""), setStep("email"))}>
            Change email
          </Button>
        </>
      ) : step === "email" ? (
        <form onSubmit={sendCode} noValidate className="flex flex-col gap-6">
          <p className="text-lead font-bold">Step 1 of 2: your new email</p>
          <FormError>{formError}</FormError>
          <TextField ref={emailRef} label="New email" type="email" inputMode="email" autoComplete="email"
            autoCapitalize="none" spellCheck={false} value={draft} onChange={(e) => setDraft(e.target.value)} error={error} />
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
            We sent a code with 6 numbers to <strong className="break-all">{draft.trim()}</strong>. Until you type it here,
            you still sign in with your old email.
          </p>
          <FormError>{formError}</FormError>
          <Notice>{done}</Notice>
          <TextField ref={codeRef} label="Code from the email" inputMode="numeric" autoComplete="one-time-code" maxLength={6}
            value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} error={error}
            inputClassName="max-w-xs tabular tracking-widest" />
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
