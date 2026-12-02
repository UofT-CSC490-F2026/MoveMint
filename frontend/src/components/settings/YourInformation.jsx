import { useState } from "react";
import { exportMyData } from "@/api/index.js";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";

/** What MoveMint holds about them: who has seen it, download it, delete it. */
export function YourInformation() {
  const [download, setDownload] = useState("");
  const hasCareTeam = useHasCareTeam();

  async function save() {
    setDownload("Getting your information…");
    try {
      const data = await exportMyData();
      const file = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = `movemint-my-information-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(link.href);
      setDownload("Downloaded. Look in your Downloads folder for a file starting with “movemint”.");
    } catch {
      setDownload("We couldn’t get your information. Check that your internet is on, then try again.");
    }
  }

  return (
    <section aria-labelledby="information-heading" className="flex flex-col gap-4">
      <Heading id="information-heading">Your information</Heading>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        Only you{hasCareTeam ? " and your care team" : ""} can see your information. Every look or change is written
        down.
      </p>
      <div className="flex flex-wrap gap-4">
        <Button to="/settings/history" variant="secondary">
          Who has seen your information
        </Button>
        <Button variant="secondary" onClick={save}>
          Download my information
        </Button>
      </div>
      <p aria-live="polite" className="text-body font-bold">
        {download}
      </p>
      <Button to="/settings/delete" variant="secondary" className="self-start">
        Delete my account
      </Button>
    </section>
  );
}
