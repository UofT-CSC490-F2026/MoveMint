import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { browserTimeZone, exportMyData, getEmergencyContact, getTimeZone, setTimeZone } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";
import DisplaySettings from "../components/DisplaySettings.jsx";
import ReminderSettings from "../components/ReminderSettings.jsx";
import { Notice } from "../components/TextField.jsx";

const SAVED = { contact: "Saved. This is who we will show when you feel unwell.", removed: "Your emergency contact was removed." };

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

/** Open to everyone. Signed-in patients also see their emergency contact and can sign out here. */
export default function Help() {
  const { status, user, signOut } = useAuth();
  const location = useLocation();
  const signedIn = status === "signedIn";
  const patient = signedIn && user.role === "patient";

  return (
    <section className="flex max-w-3xl flex-col gap-10">
      <header>
        <h1 className="text-display font-bold tracking-[-0.02em]">Help</h1>
        {SAVED[location.state?.saved] && (
          <div className="mt-6">
            <Notice>{SAVED[location.state.saved]}</Notice>
          </div>
        )}
      </header>

      <section aria-labelledby="unwell-heading" className="flex flex-col gap-4">
        <h2 id="unwell-heading" className="text-title font-bold">
          If you feel unwell
        </h2>
        <p className="text-lead [text-wrap:pretty]">Stop exercising and sit down on your chair. Rest until you feel better.</p>
        <div className="rounded-control border-4 border-ink p-6">
          <p className="text-title font-bold [text-wrap:balance]">Call 911 now if you have:</p>
          <ul className="mt-3 flex list-disc flex-col gap-1 pl-7 text-lead">
            <li>chest pain or pressure</li>
            <li>trouble breathing</li>
            <li>a sudden bad headache, or you feel faint</li>
            <li>a fall where you are hurt</li>
          </ul>
        </div>
      </section>

      {patient && <ContactSection />}
      {patient && <ReminderSettings />}
      <DisplaySettings />
      {patient && <TimeZoneSection />}

      {patient && <YourInformation />}

      {(signedIn || status === "needsCode") && (
        <section aria-labelledby="account-heading" className="border-t-2 border-ink/15 pt-8">
          <h2 id="account-heading" className="text-title font-bold">
            Your account
          </h2>
          <p className="mt-3 text-lead text-ink-soft">
            {signedIn ? `You are signed in as ${user.firstName}.` : "You are signed in."} On a shared computer, sign
            out when you are done.
          </p>
          <Button variant="secondary" className="mt-6" onClick={() => signOut()}>
            Sign out
          </Button>
        </section>
      )}

      <Button to={signedIn ? "/" : "/welcome"} variant="secondary" className="self-start">
        {patient ? "Back to Today" : signedIn ? "Back to Patients" : "Back"}
      </Button>
    </section>
  );
}

function ContactSection() {
  const [state, setState] = useState({ status: "loading", contact: null });
  useEffect(() => {
    let current = true;
    getEmergencyContact()
      // Anything without a name and phone counts as no contact, so a bad answer can't break Help.
      .then((contact) => current && setState({ status: "ready", contact: contact?.name && contact?.phone ? contact : null }))
      .catch(() => current && setState({ status: "error", contact: null }));
    return () => {
      current = false;
    };
  }, []);
  const { status, contact } = state;

  return (
    <section aria-labelledby="contact-heading" className="flex flex-col gap-4">
      <h2 id="contact-heading" className="text-title font-bold">
        Your emergency contact
      </h2>
      {status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting your contact…
        </p>
      )}
      {status === "error" && (
        <p role="alert" className="text-lead">
          We could not load your contact right now. Check that your internet is on.
        </p>
      )}
      {status === "ready" && contact && (
        <div className="flex flex-col gap-4 rounded-control border-4 border-mint bg-mint-pale p-6 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-lead font-bold">
              {contact.name}
              {contact.relationship ? ` (${contact.relationship})` : ""}
            </p>
            <a
              href={`tel:${contact.phone.replace(/[^\d+]/g, "")}`}
              className="tabular inline-flex min-h-14 items-center text-title font-bold text-mint"
            >
              {contact.phone}
            </a>
            <p className="text-body text-ink-soft">
              {contact.textWhenUnwell
                ? "We text them if you press “I feel unwell”."
                : "We don’t text them. You can change this."}
            </p>
          </div>
          <Button to="/help/contact" variant="secondary">
            Change
          </Button>
        </div>
      )}
      {status === "ready" && !contact && (
        <div className="flex flex-col items-start gap-4">
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            You haven’t added anyone yet. Add a family member, friend or neighbour you would call if you don’t feel well.
          </p>
          <Button to="/help/contact" variant="secondary">
            Add someone to call
          </Button>
        </div>
      )}
    </section>
  );
}

/** Which calendar day counts as "today" for their plan and progress. */
function TimeZoneSection() {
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
      setMessage(`Saved. Your days now follow ${zoneName(saved).replace(/ \(.*\)$/, "")}.`);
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
            Your days follow <strong>{zoneName(zone)}</strong>. This decides which day your exercises count for.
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
        <Button to="/help/history" variant="secondary">
          Who has seen your information
        </Button>
        <Button variant="secondary" onClick={save}>
          Download my information
        </Button>
      </div>
      <p aria-live="polite" className="text-body font-bold">
        {download}
      </p>
      <Button to="/help/delete" variant="secondary" className="self-start">
        Delete my account
      </Button>
    </section>
  );
}
