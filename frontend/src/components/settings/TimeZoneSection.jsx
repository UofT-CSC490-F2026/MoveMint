import { useEffect, useState } from "react";
import { browserTimeZone, getTimeZone, setTimeZone } from "@/api/index.js";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";

// Canada's zones, by the city people know. Anything else (from the browser) is named by its city.
const ZONES = [
  ["America/Vancouver", "Pacific time (Vancouver)"],
  ["America/Edmonton", "Mountain time (Edmonton, Calgary)"],
  ["America/Regina", "Saskatchewan time (Regina)"],
  ["America/Winnipeg", "Central time (Winnipeg)"],
  ["America/Toronto", "Eastern time (Toronto, Ottawa)"],
  ["America/Halifax", "Atlantic time (Halifax)"],
  ["America/St_Johns", "Newfoundland time (St. John’s)"],
];

const city = (zone) => zone.split("/").at(-1).replaceAll("_", " ");

const zoneName = (zone) => ZONES.find(([id]) => id === zone)?.[1] ?? `${city(zone)} time`;

/** Which calendar day counts as "today" for their plan and progress. */
export function TimeZoneSection({ clinician = false }) {
  const [zone, setZone] = useState(null);
  const [status, setStatus] = useState("loading"); // loading | ready | error | saving
  const [choosing, setChoosing] = useState(false);
  const [choice, setChoice] = useState("");
  const [message, setMessage] = useState("");
  const here = browserTimeZone();

  useEffect(() => {
    let current = true;
    getTimeZone()
      .then((value) => current && (setZone(value), setStatus("ready")))
      .catch(() => current && setStatus("error"));
    return () => {
      current = false;
    };
  }, []);

  async function save(next) {
    setStatus("saving");
    setMessage("");
    try {
      const saved = await setTimeZone(next);
      setZone(saved);
      setChoosing(false);
      const zoneWords = zoneName(saved).replace(/ \(.*\)$/, "");
      setMessage(
        clinician ? `Saved. Your alert emails now use ${zoneWords}.` : `Saved. Your days now follow ${zoneWords}.`,
      );
      setStatus("ready");
    } catch {
      setMessage("We couldn’t save that. Check that your internet is on, then try again.");
      setStatus("ready");
    }
  }

  // The saved zone and this computer's zone are always choices, even when they aren't Canadian.
  const extra = [...new Set([zone, here])].filter((id) => id && !ZONES.some(([known]) => known === id));
  const options = [...extra.map((id) => [id, zoneName(id)]), ...ZONES];
  return (
    <section aria-labelledby="zone-heading" className="flex flex-col gap-4">
      <Heading id="zone-heading">Your time zone</Heading>
      {status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting your time zone…
        </p>
      )}
      {status === "error" && (
        <p role="alert" className="text-lead">
          We could not load your time zone right now.
        </p>
      )}
      {zone && status !== "loading" && (
        <>
          <p className="text-lead [text-wrap:pretty]">
            {clinician ? (
              <>
                Times in your alert emails are in <strong>{zoneName(zone)}</strong>.
              </>
            ) : (
              <>
                Your days follow <strong>{zoneName(zone)}</strong>. This decides which day your exercises count for.
              </>
            )}
          </p>
          {here && here !== zone && !choosing && (
            <div className="flex flex-col items-start gap-3 rounded-control border-4 border-mint bg-mint-pale p-5">
              <p className="text-lead font-bold [text-wrap:pretty]">This computer is set to {zoneName(here)}.</p>
              <Button variant="secondary" onClick={() => save(here)} disabled={status === "saving"}>
                Use {city(here)} time
              </Button>
            </div>
          )}
          {choosing ? (
            <form
              onSubmit={(event) => (event.preventDefault(), save(choice))}
              className="flex flex-col items-start gap-4"
            >
              <label className="flex flex-col gap-2 text-lead font-bold">
                Choose your time zone
                <select
                  value={choice}
                  onChange={(event) => setChoice(event.target.value)}
                  className="min-h-16 rounded-control border-4 border-ink bg-ground px-4 text-lead font-normal"
                >
                  {options.map(([id, label]) => (
                    <option key={id} value={id}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex flex-wrap gap-4">
                <Button type="submit" disabled={status === "saving"}>
                  {status === "saving" ? "Saving…" : "Save"}
                </Button>
                <Button variant="secondary" onClick={() => setChoosing(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <Button variant="secondary" className="self-start" onClick={() => (setChoice(zone), setChoosing(true))}>
              Change time zone
            </Button>
          )}
        </>
      )}
      <p aria-live="polite" className="text-lead font-bold">
        {message}
      </p>
    </section>
  );
}
