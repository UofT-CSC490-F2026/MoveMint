import { useEffect, useRef, useState } from "react";
import { setMyName } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";
import TextField, { Notice } from "@/components/ui/TextField.jsx";
import { message } from "@/components/settings/accountFields.js";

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
      <Heading id="name-heading">Your name</Heading>
      {open ? (
        <form onSubmit={submit} noValidate className="flex flex-col gap-6">
          <TextField
            ref={fieldRef}
            label="Your first name"
            autoComplete="given-name"
            maxLength={100}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            error={error}
            inputClassName="max-w-xl"
          />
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
          <Button
            ref={changeRef}
            variant="secondary"
            className="self-start"
            onClick={() => (setDraft(auth.user?.firstName ?? ""), setDone(""), setOpen(true))}
          >
            Change name
          </Button>
        </>
      )}
    </section>
  );
}
