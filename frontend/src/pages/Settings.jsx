import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { browserTimeZone, exportMyData, getMyCareTeam, getTimeZone, setTimeZone } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AlertEmailSection, BirthYearSection, EmailSection, NameSection } from "@/components/settings/AccountSettings.jsx";
import Button from "@/components/ui/Button.jsx";
import DisplaySettings from "@/components/settings/DisplaySettings.jsx";
import EmergencyContactSection from "@/components/settings/EmergencyContactSection.jsx";
import Heading, { HeadingLevel } from "@/components/ui/Heading.jsx";
import SignOutConfirm from "@/components/settings/SignOutConfirm.jsx";
import ReminderSettings from "@/components/settings/ReminderSettings.jsx";
import { Notice } from "@/components/ui/TextField.jsx";
import { CONTACT_SAVED } from "@/pages/EmergencyContact.jsx";
import { BACK_TO_TODAY } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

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
 * Settings for the signed-in person, in groups with a list of them at the top ("On this page").
 * Patients: how MoveMint looks (text size first, so the rest is readable), about them (name, year of birth,
 * email), safety (emergency contact), their exercises (reminder, time zone), care team, privacy, sign out. Clinicians: alerts (alert
 * email, time zone), about them (name, email), how MoveMint looks, sign out. There are no passwords:
 * everyone signs in with a code sent to their email. Help stays for help: what to do if unwell, and who to call.
 * Clinicians get their own layout (ClinicianSettings), sized like their other screens; the patient one is unchanged.
 */
export default function Settings() {
  const { user, signOut } = useAuth();
  const { hash, state } = useLocation();

  // A link to one part (e.g. /settings#birth-year from Today, #safety after saving the contact) scrolls to it
  // once it's there.
  useEffect(() => {
    if (!hash) return undefined;
    const timer = setTimeout(() => goTo(hash.slice(1)), 400);
    return () => clearTimeout(timer);
  }, [hash]);
  const patient = user.role === "patient";
  const [confirmingSignOut, setConfirmingSignOut] = useState(false);

  const signOutGroup = {
    id: "sign-out",
    title: "Sign out",
    body: (
      <>
        <p className="text-lead text-ink-soft">
          You are signed in as {user.firstName}. On a shared computer, sign out when you are done.
        </p>
        <Button variant="secondary" className="self-start" onClick={() => setConfirmingSignOut(true)}>
          Sign out
        </Button>
        {confirmingSignOut && (
          <SignOutConfirm
            audience={patient ? "patient" : "clinician"}
            onCancel={() => setConfirmingSignOut(false)}
            onConfirm={() => signOut()}
          />
        )}
      </>
    ),
  };
  // Patients, in the order people tend to look: make it easy to read first, then who they are, who to call if
  // something happens, their daily exercises, the people who can see their information, then privacy and leaving.
  const groups = patient
    ? [
        { id: "display", title: "How MoveMint looks", body: <DisplaySettings camera /> },
        { id: "about-you", title: "About you", body: <><NameSection /><BirthYearSection /><EmailSection /></> },
        {
          id: "safety",
          title: "Safety",
          body: (
            <>
              <Notice>{CONTACT_SAVED[state?.saved]}</Notice>
              <EmergencyContactSection />
            </>
          ),
        },
        { id: "exercises", title: "Your exercises", body: <><ReminderSettings /><TimeZoneSection /></> },
        { id: "care-team", title: "Your care team", body: <CareTeamSection /> },
        { id: "privacy", title: "Privacy", body: <YourInformation /> },
        signOutGroup,
      ]
    : [
        { id: "alerts", title: "Alerts", body: <><AlertEmailSection /><TimeZoneSection clinician /></> },
        { id: "about-you", title: "About you", body: <><NameSection /><EmailSection /></> },
        { id: "display", title: "How MoveMint looks", body: <DisplaySettings /> },
        signOutGroup,
      ];

  if (!patient) return <ClinicianSettings groups={groups} />;

  return (
    <section className="flex flex-col gap-8">
      <PageTitle id="group-top" tabIndex={-1} className="scroll-mt-6">
        Settings
      </PageTitle>

      {/* Wide screens: the list sits beside the settings and stays in view. Narrower: it's at the top. */}
      <div className="flex flex-col gap-14 lg:grid lg:grid-cols-[17rem_minmax(0,48rem)] lg:items-start lg:gap-12">
        <Contents groups={groups} />
        <div className="flex flex-col gap-14">
          {groups.map(({ id, title, body }) => (
            <Group key={id} id={id} title={title}>
              {body}
            </Group>
          ))}

          <Button to="/" variant="secondary" className="self-start">
            {BACK_TO_TODAY}
          </Button>
        </div>
      </div>
    </section>
  );
}

/**
 * Clinicians: the same groups, laid out like the other clinician pages (page header, cards, base text). The
 * shared setting sections inside step down to the clinician scale through .clinician-compact (index.css).
 */
function ClinicianSettings({ groups }) {
  const [current, setCurrent] = useCurrentGroup(groups.map(({ id }) => id));
  return (
    <div className="flex flex-col gap-6 text-base">
      <header>
        <PageTitle id="group-top" tabIndex={-1} audience="clinician" className="scroll-mt-6">
          Settings
        </PageTitle>
        <p className="mt-1 max-w-3xl text-ink-soft">
          Where unwell alerts go, your details, how MoveMint looks, and signing out.
        </p>
      </header>

      <div className="flex flex-col gap-6 lg:grid lg:grid-cols-[14rem_minmax(0,1fr)] lg:items-start">
        <nav aria-labelledby="contents-heading" className="rounded-xl border border-ink/15 bg-white/70 p-4 lg:sticky lg:top-6">
          <h2 id="contents-heading" className="text-sm font-bold text-ink-soft">
            On this page
          </h2>
          <ul className="mt-2 flex flex-wrap gap-2 lg:flex-col lg:gap-1">
            {groups.map(({ id, title }) => {
              const here = id === current;
              return (
                <li key={id}>
                  <a
                    href={`#${id}`}
                    onClick={(event) => (setCurrent(id), jump(id)(event))}
                    aria-current={here ? "location" : undefined}
                    className={[
                      "flex min-h-11 items-center rounded-lg px-3 font-bold no-underline",
                      here ? "bg-mint-pale text-mint" : "text-ink hover:bg-ground-deep",
                    ].join(" ")}
                  >
                    {title}
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="clinician-compact flex flex-col gap-6">
          {groups.map(({ id, title, body }) => (
            <section
              key={id}
              id={id}
              aria-labelledby={`group-${id}`}
              className="flex scroll-mt-6 flex-col gap-5 rounded-xl border border-ink/15 bg-white/70 p-5"
            >
              <h2 id={`group-${id}`} tabIndex={-1} className="scroll-mt-6 text-xl font-bold outline-none">
                {title}
              </h2>
              <div className="flex max-w-3xl flex-col gap-6">
                <HeadingLevel level={3}>{body}</HeadingLevel>
              </div>
            </section>
          ))}
          <Link to="/clinician/patients" className="self-start font-bold text-mint">
            Back to Patients
          </Link>
        </div>
      </div>
    </div>
  );
}

/** The group being read: the last one whose top has scrolled past the top third of the window. */
function useCurrentGroup(ids) {
  const [current, setCurrent] = useState(ids[0]);
  const key = ids.join(" ");
  useEffect(() => {
    let frame = 0;
    const check = () => {
      frame = 0;
      const line = window.innerHeight / 3;
      let found = ids[0];
      for (const id of ids) {
        const top = document.getElementById(id)?.getBoundingClientRect().top;
        if (top !== undefined && top <= line) found = id;
      }
      // At the very bottom, the last group can't scroll up far enough, so count it as current.
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) found = ids.at(-1);
      setCurrent(found);
    };
    const onScroll = () => (frame ||= requestAnimationFrame(check));
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return [current, setCurrent];
}

/** Scroll to a group (or any section with that id) and, for a group, move focus to its heading. */
function goTo(id) {
  const heading = document.getElementById(`group-${id}`);
  (heading ?? document.getElementById(id))?.scrollIntoView?.({ block: "start" });
  if (heading?.hasAttribute("tabindex")) heading.focus({ preventScroll: true });
}
const jump = (id) => (event) => {
  event.preventDefault();
  goTo(id);
};

/**
 * The list of groups, as large links: at the top on narrow screens, a sticky column on wide ones, marking the
 * group being read. Real links, so they also work opened in a new tab.
 */
function Contents({ groups }) {
  const [current, setCurrent] = useCurrentGroup(groups.map(({ id }) => id));
  return (
    <nav
      aria-labelledby="contents-heading"
      className={[
        "rounded-control border-4 border-ink/15 p-6",
        "lg:sticky lg:top-6 lg:max-h-[calc(100dvh-3rem)] lg:overflow-y-auto lg:border-0 lg:p-0",
      ].join(" ")}
    >
      <h2 id="contents-heading" className="text-lead font-bold">
        On this page
      </h2>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-1">
        {groups.map(({ id, title }) => {
          const here = id === current;
          return (
            <li key={id}>
              <a
                href={`#${id}`}
                onClick={(event) => (setCurrent(id), jump(id)(event))}
                aria-current={here ? "location" : undefined}
                className={[
                  "flex min-h-16 items-center rounded-control border-4 px-5 text-lead font-bold text-ink no-underline",
                  here ? "lg:border-mint lg:bg-mint-pale" : "",
                  "border-ink bg-ground hover:bg-ground-deep",
                ].join(" ")}
              >
                {title}
              </a>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** One group of settings. Its sections' headings become h3, under the group's h2. */
function Group({ id, title, children }) {
  return (
    <section id={id} aria-labelledby={`group-${id}`} className="flex flex-col gap-10 border-t-4 border-mint pt-8">
      <h2
        id={`group-${id}`}
        tabIndex={-1}
        className="scroll-mt-6 text-[2.5rem] leading-tight font-bold tracking-[-0.01em] outline-none"
      >
        {title}
      </h2>
      <div className="flex flex-col gap-10">
        <HeadingLevel level={3}>{children}</HeadingLevel>
      </div>
      {/* Wide screens keep the list in view, so this is only for narrower ones. */}
      <a
        href="#top"
        onClick={jump("top")}
        className="inline-flex min-h-14 items-center self-start text-lead font-bold text-ink underline underline-offset-4 lg:hidden"
      >
        Back to the top
      </a>
    </section>
  );
}

/** Patients: who looks after them, by first name. Being open about who can see their information. */
function CareTeamSection() {
  const [team, setTeam] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    getMyCareTeam()
      .then((value) => current && (Array.isArray(value) ? setTeam(value) : setFailed(true)))
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, []);
  if (failed) return <p className="text-lead">We couldn’t load your care team. Try again later.</p>;
  if (!team) return <p aria-busy="true" className="text-lead text-ink-soft">Loading…</p>;
  if (team.length === 0) return <p className="text-lead">You don’t have a care team yet.</p>;
  const main = team.find((m) => m.isMain);
  const names = team.map((m) => m.firstName);
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  return (
    <div className="flex flex-col gap-3 text-lead [text-wrap:pretty]">
      <p>
        <strong>{list}</strong> {names.length === 1 ? "looks" : "look"} after your exercises.
        {main && names.length > 1 && <> {main.firstName} is your main clinician.</>}
      </p>
      <p className="text-ink-soft">
        They can see your exercises and progress. When this changes, you’ll see it in “Who has seen your information”.
      </p>
    </div>
  );
}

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
      <Heading id="zone-heading">
        Your time zone
      </Heading>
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
      <Heading id="information-heading">
        Your information
      </Heading>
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
