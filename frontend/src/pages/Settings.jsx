import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { browserTimeZone, exportMyData, getTimeZone, setTimeZone } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import { AlertEmailSection, AuthenticatorSection, BirthYearSection, EmailSection, NameSection, PasswordSection } from "../components/AccountSettings.jsx";
import Button from "../components/Button.jsx";
import DisplaySettings from "../components/DisplaySettings.jsx";
import ReminderSettings from "../components/ReminderSettings.jsx";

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

/**
 * Settings for the signed-in person. Patients: reminder, text size and colours, time zone, password, their
 * information, sign out. Clinicians: where unwell alerts go, password, sign-in app, text size, sign out.
 * Help stays for help: what to do if unwell, and who to call.
 */
export default function Settings() {
  const { user, signOut } = useAuth();
  const { hash } = useLocation();

  // A link to one section (e.g. /settings#birth-year from Today) scrolls to it once it's there.
  useEffect(() => {
    if (!hash) return undefined;
    const timer = setTimeout(() => document.getElementById(hash.slice(1))?.scrollIntoView?.({ block: "start" }), 400);
    return () => clearTimeout(timer);
  }, [hash]);
  const patient = user.role === "patient";

  return (
    <section className="flex max-w-3xl flex-col gap-10">
      <header>
        <h1 className="text-display font-bold tracking-[-0.02em]">Settings</h1>
      </header>

      {patient ? (
        <>
          <ReminderSettings />
          <DisplaySettings />
          <TimeZoneSection />
          <NameSection />
          <BirthYearSection />
          <EmailSection />
          <PasswordSection />
          <YourInformation />
        </>
      ) : (
        <>
          <AlertEmailSection />
          <NameSection />
          <EmailSection />
          <PasswordSection />
          <AuthenticatorSection />
          <TimeZoneSection clinician />
          <DisplaySettings />
        </>
      )}

      <section aria-labelledby="account-heading" className="border-t-2 border-ink/15 pt-8">
        <h2 id="account-heading" className="text-title font-bold">
          Sign out
        </h2>
        <p className="mt-3 text-lead text-ink-soft">
          You are signed in as {user.firstName}. On a shared computer, sign out when you are done.
        </p>
        <Button variant="secondary" className="mt-6" onClick={() => signOut()}>
          Sign out
        </Button>
      </section>

      <Button to={patient ? "/" : "/clinician/patients"} variant="secondary" className="self-start">
        {patient ? "Back to Today" : "Back to Patients"}
      </Button>
    </section>
  );
}

/** Which calendar day counts as "today" for their plan and progress. */
function TimeZoneSection({ clinician = false }) {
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
      setMessage(clinician ? `Saved. Your alert emails now use ${zoneWords}.` : `Saved. Your days now follow ${zoneWords}.`);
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
      <h2 id="zone-heading" className="text-title font-bold">
        Your time zone
      </h2>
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
              <>Times in your alert emails are in <strong>{zoneName(zone)}</strong>.</>
            ) : (
              <>Your days follow <strong>{zoneName(zone)}</strong>. This decides which day your exercises count for.</>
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
      <p aria-live="polite" className="text-lead font-bold">{message}</p>
    </section>
  );
}

/** What MoveMint holds about them: who has seen it, download it, delete it. */
function YourInformation() {
  const [download, setDownload] = useState("");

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
      <h2 id="information-heading" className="text-title font-bold">
        Your information
      </h2>
      <p className="text-lead text-ink-soft [text-wrap:pretty]">
        Only you and your care team can see your information. Every look or change is written down.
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
