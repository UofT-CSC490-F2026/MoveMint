import { useEffect, useRef, useState } from "react";
import Button from "../Button.jsx";
import { ArrowIcon, ChairIcon, CheckIcon, ClearSpaceIcon, PhoneIcon, ShoeIcon, SpeakerIcon } from "../Icons.jsx";
import { canSpeak, speak, stopSpeaking } from "../../lib/speech.js";

const ITEMS = [
  { id: "space", label: "Clear space", detail: "Move rugs, cords and furniture out of the way.", Icon: ClearSpaceIcon },
  { id: "chair", label: "Sturdy chair", detail: "A solid chair with no wheels, close by.", Icon: ChairIcon },
  { id: "shoes", label: "Proper shoes", detail: "Flat shoes that fit well. Not socks or slippers.", Icon: ShoeIcon },
  { id: "phone", label: "Phone nearby", detail: "Keep your phone where you can reach it.", Icon: PhoneIcon },
];

const STOP_NOTE =
  "Stop if you feel pain, dizzy or short of breath. The “I feel unwell” button stays on screen the whole time.";

/** "a", "a and b", "a, b and c" */
function listNames(names) {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** Step 1 of a session: four things to check before moving, then "I'm ready". */
export default function SafetyCheck({ exercise, stepLabel, onReady }) {
  const [checked, setChecked] = useState({});
  const [missing, setMissing] = useState([]);
  const [reading, setReading] = useState(false);
  const inputs = useRef({});

  useEffect(() => stopSpeaking, []);

  const toggle = (id) => {
    const next = { ...checked, [id]: !checked[id] };
    setChecked(next);
    if (missing.length) setMissing(missing.filter((m) => !next[m]));
  };

  const handleReady = () => {
    const left = ITEMS.filter((item) => !checked[item.id]).map((item) => item.id);
    if (left.length) {
      setMissing(left);
      inputs.current[left[0]]?.focus();
      return;
    }
    stopSpeaking();
    onReady();
  };

  const readAloud = () => {
    if (reading) {
      stopSpeaking();
      setReading(false);
      return;
    }
    const text = [
      "Before you start, check these four things.",
      ...ITEMS.map((item) => `${item.label}. ${item.detail}`),
      STOP_NOTE,
      "Tick each one, then press I’m ready.",
    ].join(" ");
    setReading(true);
    speak(text, { force: true, onEnd: () => setReading(false) });
  };

  const missingNames = ITEMS.filter((item) => missing.includes(item.id)).map((item) => item.label.toLowerCase());

  return (
    <section aria-labelledby="safety-heading" className="flex flex-col gap-6 md:gap-8">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <h1 id="safety-heading" className="text-display font-bold tracking-[-0.02em]">
            Before you start
          </h1>
          <p className="mt-2 text-lead text-ink-soft">
            {exercise.name} · {stepLabel}
          </p>
        </header>
        {canSpeak() && (
          <Button variant="secondary" onClick={readAloud}>
            <SpeakerIcon className="size-8" />
            {reading ? "Stop reading" : "Read this to me"}
          </Button>
        )}
      </div>

      <fieldset>
        <legend className="text-lead font-bold">Tick each one when it is true</legend>
        <ul className="mt-4 grid gap-4 md:grid-cols-2">
          {ITEMS.map(({ id, label, detail, Icon }) => {
            const on = Boolean(checked[id]);
            return (
              <li key={id}>
                <label
                  className={[
                    "relative flex h-full min-h-24 cursor-pointer items-center gap-4 rounded-control border-4 bg-ground px-5 py-3",
                    "transition-[background-color] duration-150",
                    "has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink",
                    on ? "border-mint" : "border-ink hover:bg-ground-deep",
                  ].join(" ")}
                >
                  <input
                    ref={(el) => (inputs.current[id] = el)}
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

      <div className="flex flex-col gap-2">
        <p className="max-w-4xl text-body text-ink [text-wrap:pretty]">{STOP_NOTE}</p>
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
