import { useEffect, useRef, useState } from "react";
import { useAuth, useHasCareTeam } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { CheckIcon } from "@/components/ui/Icons.jsx";
import { FormError } from "@/components/ui/TextField.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";

/**
 * Settings > Delete my account. Says exactly what goes and what stays, suggests downloading first, and
 * asks for a tick before the (vermilion) delete button does anything.
 */
export default function DeleteAccount() {
  const { deleteAccount } = useAuth();
  const hasCareTeam = useHasCareTeam();
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);

  async function remove() {
    if (!sure) {
      setError("Tick the box first, to show you understand.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await deleteAccount();
    } catch {
      setError("We couldn’t delete your account. Nothing was deleted. Check that your internet is on, then try again.");
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="delete-heading" className="flex max-w-3xl flex-col gap-6">
      <header>
        <PageTitle ref={headingRef} tabIndex={-1} id="delete-heading">
          Delete your account
        </PageTitle>
        {hasCareTeam && (
          <p className="mt-3 text-lead [text-wrap:pretty]">
            Think about talking to your care team first. They may want to pause your programme instead.
          </p>
        )}
      </header>
      <div className="flex flex-col gap-2 text-lead">
        <p className="font-bold">This deletes, and can’t be undone:</p>
        <ul className="flex list-disc flex-col gap-1 pl-7">
          <li>your sign-in, exercises, results and progress</li>
          <li>your emergency contact and reminders</li>
          {hasCareTeam && <li>your care team’s notes about you in MoveMint</li>}
        </ul>
        <p className="mt-2 text-ink-soft [text-wrap:pretty]">
          A record of who looked at your information is kept, as privacy law asks. You can download your information
          first from Settings.
        </p>
      </div>
      <label
        className={`flex min-h-20 cursor-pointer items-center gap-4 rounded-control border-4 px-5 py-3 has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink ${
          sure ? "border-vermilion" : "border-ink"
        }`}
      >
        <input type="checkbox" className="sr-only" checked={sure} onChange={(e) => setSure(e.target.checked)} />
        <span className="flex-1 text-lead font-bold">
          I understand that my account and information will be deleted for good
        </span>
        <span
          aria-hidden="true"
          className={`flex size-14 shrink-0 items-center justify-center rounded-marker border-4 ${
            sure ? "border-vermilion bg-vermilion text-ground" : "border-ink-soft"
          }`}
        >
          {sure && <CheckIcon className="size-9" />}
        </span>
      </label>
      <FormError>{error}</FormError>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button variant="danger" onClick={remove} disabled={busy}>
          {busy ? "Deleting…" : "Delete my account"}
        </Button>
        <Button to="/settings" variant="secondary">
          Keep my account
        </Button>
      </div>
    </section>
  );
}
