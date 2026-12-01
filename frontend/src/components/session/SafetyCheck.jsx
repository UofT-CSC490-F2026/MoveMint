import { useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import ReadAloudButton from "@/components/session/ReadAloudButton.jsx";
import { ArrowIcon, ChairIcon, CheckIcon, ClearSpaceIcon, PhoneIcon, ShoeIcon } from "@/components/ui/Icons.jsx";
import { stopSpeaking } from "@/lib/speech/speech.js";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";

const CHAIR = {
  id: "chair",
  label: "Sturdy chair",
  detail: "A solid chair with no wheels, close by.",
  Icon: ChairIcon,
};
// Something to hold. A walker counts: not everyone who uses one has a chair they can hold.
const SUPPORT = {
  id: "support",
  label: "Sturdy support",
  detail: "A solid chair, or a walker with the brakes on, close by.",
  Icon: ChairIcon,
};

/** The four things to check. Sit to stand needs a real chair to sit on; the others need something sturdy to hold. */
function itemsFor(exercise) {
  return [
    {
      id: "space",
      label: "Clear space",
      detail: "Move rugs, cords and furniture out of the way.",
      Icon: ClearSpaceIcon,
    },
    exercise.id === "sit_to_stand" ? CHAIR : SUPPORT,
    { id: "shoes", label: "Proper shoes", detail: "Flat shoes that fit well. Not socks or slippers.", Icon: ShoeIcon },
    { id: "phone", label: "Phone nearby", detail: "Keep your phone where you can reach it.", Icon: PhoneIcon },
  ];
}

const STOP_NOTE = "Stop if you feel pain, dizzy or short of breath. “I feel unwell” is always on screen.";

const readAloud = (items) =>
  [
    "Before you start, check these four things.",
    ...items.map((item) => `${item.label}. ${item.detail}`),
    STOP_NOTE,
    "Tick each one, then press I’m ready.",
  ].join(" ");

/** "a", "a and b", "a, b and c" */
function listNames(names) {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/**
 * Step 1 of a session: four things to check before moving, then "I'm ready". With fall checks on, the
 * patient can also have their emergency contact told this session; fallContactBy says how ("email" or
 * "text"), and null means they can't be told (no email saved), so it isn't offered.
 */
export default function SafetyCheck({
  exercise,
  stepLabel,
  onReady,
  fallMonitoring = false,
  notifyFallContact = false,
  onNotifyFallContact,
  fallContactBy = null,
}) {
  const items = itemsFor(exercise);
  const hasCareTeam = useHasCareTeam();
  const [checked, setChecked] = useState({});
  const [missing, setMissing] = useState([]);
  const inputs = useRef({});

  useEffect(() => stopSpeaking, []);

  const toggle = (id) => {
    const next = { ...checked, [id]: !checked[id] };
    setChecked(next);
    if (missing.length) setMissing(missing.filter((m) => !next[m]));
  };

  const handleReady = () => {
    const left = items.filter((item) => !checked[item.id]).map((item) => item.id);
    if (left.length) {
      setMissing(left);
      inputs.current[left[0]]?.focus();
      return;
    }
    stopSpeaking();
    onReady();
  };

  const missingNames = items.filter((item) => missing.includes(item.id)).map((item) => item.label.toLowerCase());

  return (
    // Fits a 1280×720 laptop with "I'm ready" in view: compact cards, one short safety line.
    <section aria-labelledby="safety-heading" className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <PageTitle id="safety-heading">Before you start</PageTitle>
          <p className="mt-2 text-lead text-ink-soft">
            {exercise.name} · {stepLabel}
          </p>
        </header>
        <ReadAloudButton text={readAloud(items)} />
      </div>

      <fieldset>
        <legend className="text-lead font-bold">Tick each one when it is true</legend>
        <ul className="mt-3 grid gap-3 md:grid-cols-2">
          {items.map(({ id, label, detail, Icon }) => {
            const on = Boolean(checked[id]);
            return (
              <li key={id}>
                <label
                  className={[
                    "relative flex h-full min-h-20 cursor-pointer items-center gap-4 rounded-control border-4 bg-ground px-5 py-2",
                    "transition-[background-color] duration-150",
                    "has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink",
                    on ? "border-mint" : "border-ink hover:bg-ground-deep",
                  ].join(" ")}
                >
                  <input
                    ref={(el) => {
                      inputs.current[id] = el;
                    }}
                    type="checkbox"
                    className="sr-only"
                    checked={on}
                    onChange={() => toggle(id)}
                    aria-describedby={`safety-${id}-detail`}
                  />
                  <Icon className="size-12 shrink-0 text-mint" />
                  <span className="flex-1">
                    <span className="block text-lead font-bold">{label}</span>
                    <span id={`safety-${id}-detail`} className="block text-body text-ink-soft [text-wrap:pretty]">
                      {detail}
                    </span>
                  </span>
                  <span
                    aria-hidden="true"
                    className={[
                      "flex size-14 shrink-0 items-center justify-center rounded-marker border-4",
                      on ? "border-mint bg-mint text-ground" : "border-ink-soft bg-ground",
                    ].join(" ")}
                  >
                    {on && <CheckIcon className="size-9" />}
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      </fieldset>

      {fallMonitoring && (
        <div className="flex flex-col gap-3 text-body">
          <p>
            During active camera exercise, MoveMint checks for possible falls. It can miss falls or mistake other
            movements for a fall. Checks stop when paused, resting, or the camera is off.
          </p>
          <p>
            If a possible fall is detected, the exercise stops and asks if you are okay. You can answer by pressing a
            button or by saying “I’m okay” or “help”, so your browser may ask to use your microphone.{" "}
            {hasCareTeam
              ? "If you need help or do not answer within a minute and a half, we will try to notify your care team."
              : "You don’t have a care team, so only your emergency contact can be told, if you choose that below."}{" "}
            MoveMint does not call emergency services.
          </p>
          {fallContactBy ? (
            <label className="flex min-h-14 cursor-pointer items-center gap-3">
              <input
                type="checkbox"
                className="size-6"
                checked={notifyFallContact}
                onChange={(event) => onNotifyFallContact(event.target.checked)}
              />
              {hasCareTeam ? "Also try" : "Try"} to {fallContactBy === "text" ? "text" : "email"} my saved emergency
              contact if I need help or do not answer within a minute and a half, for this session.
            </label>
          ) : (
            <p className={hasCareTeam ? "text-ink-soft" : "font-bold"}>
              {hasCareTeam
                ? "To have your emergency contact emailed too, add their email address in Settings after your exercise."
                : "Nobody will be told if you fall. To have someone emailed, add an emergency contact with an email address in Settings after your exercise."}
            </p>
          )}
        </div>
      )}

      <div className="flex flex-col gap-1">
        <p className="max-w-4xl text-body font-bold text-ink [text-wrap:pretty]">{STOP_NOTE}</p>
        <p aria-live="polite" className="text-lead font-bold text-ink">
          {missingNames.length > 0 && `Please tick ${listNames(missingNames)} first.`}
        </p>
      </div>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button size="hero" onClick={handleReady} className="justify-between! sm:min-w-[22rem]">
          <span>I’m ready</span>
          <ArrowIcon className="size-10 shrink-0" />
        </Button>
        <Button to="/" variant="secondary">
          Not now
        </Button>
      </div>
    </section>
  );
}
