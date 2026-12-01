import { useState } from "react";
import { joinCareTeam } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";
import ErrorText from "@/components/ui/ErrorText.jsx";
import { useAction } from "@/hooks/useAction.js";

/** Why the change buttons are off: view-only access, or a head who isn't on the care team (who can join it). */
export function AccessNote({ access, patient, onJoined }) {
  const add = useAction(() => joinCareTeam(patient.id));
  const [joined, setJoined] = useState(false); // stays disabled until the page reloads with their new access
  const busy = add.busy || joined;
  const error = add.error && (add.error.message || "Couldn’t add you. Try again.");
  async function join() {
    if (!(await add.run()).ok) return;
    setJoined(true);
    onJoined();
  }
  return (
    <div
      role="note"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ink/25 bg-ground-deep px-4 py-3"
    >
      <p>
        {access === "view"
          ? `You have view-only access to ${patient.firstName}: you can read their record and add notes. A head of the clinic can give you full access.`
          : `You can see ${patient.firstName} as a head of the clinic. To change anything, add yourself to their care team first.`}
      </p>
      {access === "head" && (
        <SmallButton variant="primary" onClick={join} disabled={busy}>
          {busy ? "Adding…" : "Add me to the care team"}
        </SmallButton>
      )}
      {error && <ErrorText className="w-full">{error}</ErrorText>}
    </div>
  );
}
