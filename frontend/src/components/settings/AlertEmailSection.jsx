import { useEffect, useRef, useState } from "react";
import { ApiError, getAlertEmail, setAlertEmail } from "@/api/index.js";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";
import TextField, { FormError, Notice } from "@/components/ui/TextField.jsx";
import { EMAIL, message } from "@/components/settings/accountFields.js";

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
    else if (again.trim().toLowerCase() !== next.toLowerCase())
      found.again = "This doesn’t match. Type the email again.";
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
      <Heading id="alerts-heading">Unwell alerts</Heading>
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
            <FormError>
              No alert email is set, so you won’t be emailed when a patient feels unwell. Add one now.
            </FormError>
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
          <TextField
            ref={draftRef}
            label="Alert email"
            hint="Use an inbox someone checks every working day."
            type="email"
            autoComplete="email"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            error={errors.draft}
          />
          <TextField
            ref={againRef}
            label="Alert email again"
            type="email"
            autoComplete="off"
            value={again}
            onChange={(e) => setAgain(e.target.value)}
            error={errors.again}
          />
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
