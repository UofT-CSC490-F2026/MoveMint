import { useEffect, useRef, useState } from "react";
import { getMyBirthYear, setMyBirthYear } from "@/api/index.js";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";
import TextField, { Notice } from "@/components/ui/TextField.jsx";
import { message } from "@/components/settings/accountFields.js";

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
      <Heading id="birth-year-heading">Your year of birth</Heading>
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
              <>
                You were born in <strong>{year}</strong>. Your care team uses your age to choose exercises that suit
                you.
              </>
            ) : (
              "You haven’t added it yet. Your care team uses your age to choose exercises that suit you. We only keep the year."
            )}
          </p>
          <Notice>{done}</Notice>
          <Button
            ref={changeRef}
            variant="secondary"
            className="self-start"
            onClick={() => (setDraft(year ? String(year) : ""), setDone(""), setOpen(true))}
          >
            {year ? "Change year of birth" : "Add year of birth"}
          </Button>
        </>
      )}
      {status === "ready" && open && (
        <form onSubmit={submit} noValidate className="flex flex-col gap-6">
          <TextField
            ref={fieldRef}
            label="Year you were born"
            hint="4 numbers, like 1948"
            inputMode="numeric"
            autoComplete="bday-year"
            maxLength={4}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            error={error}
            inputClassName="tabular max-w-xs"
          />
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
