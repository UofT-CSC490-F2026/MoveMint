import { useState } from "react";
import { setTrainingConsent } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Heading from "@/components/ui/Heading.jsx";

/**
 * Settings > Privacy (free accounts): whether their recordings may be used to improve MoveMint. Asked at
 * sign-up; changed here, saved at once.
 */
export function TrainingConsentSection() {
  const { user, updateUser } = useAuth();
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  async function change(event) {
    const agreed = event.target.checked;
    setSaving(true);
    setMessage("");
    try {
      updateUser(await setTrainingConsent(agreed));
      setMessage(agreed ? "Saved. Thank you for helping." : "Saved. Your recordings won’t be used.");
    } catch {
      setMessage("We couldn’t save that. Check that your internet is on, then try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-labelledby="training-heading" className="flex flex-col gap-4">
      <Heading id="training-heading">Help improve MoveMint</Heading>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        Only the positions of your joints are kept, never video. They help us improve how MoveMint counts and coaches.
      </p>
      <label className="flex min-h-14 cursor-pointer items-center gap-4 text-lead">
        <input
          type="checkbox"
          className="size-8 shrink-0"
          checked={Boolean(user?.trainingConsent)}
          disabled={saving}
          onChange={change}
        />
        MoveMint can use my exercise recordings to get better
      </label>
      <p aria-live="polite" className="text-body font-bold">
        {message}
      </p>
    </section>
  );
}
