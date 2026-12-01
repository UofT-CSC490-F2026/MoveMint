import { useState } from "react";
import { saveDisplaySettings } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Heading from "@/components/ui/Heading.jsx";
import { CheckIcon } from "@/components/ui/Icons.jsx";
import {
  CONTRASTS,
  TEXT_SIZES,
  effectiveCaptions,
  effectiveContrast,
  readDisplay,
  saveDisplay,
  showOutline,
  showSkeleton,
} from "@/lib/display.js";
import { canSpeak, isSoundOn, setSoundOn } from "@/lib/speech/speech.js";

const SIZE_LABELS = { standard: "Standard", large: "Large", largest: "Largest" };
const SIZE_SAMPLE = { standard: "text-body", large: "text-lead", largest: "text-title" };
const CAPTION_LABELS = {
  show: { label: "Show", detail: "What MoveMint says is also written on the screen" },
  hide: { label: "Hide", detail: "Only the camera, your count and how to stop" },
};
// The camera view's drawings, each shown or hidden on its own.
const DRAWINGS = [
  {
    name: "skeleton",
    title: "Skeleton",
    show: "Lines over your arms, legs and body, so you see what the camera sees",
    hide: "Only your camera picture",
    isShown: showSkeleton,
  },
  {
    name: "outline",
    title: "Body outline",
    show: "A shape to stand inside while you find your spot",
    hide: "No shape. The words still tell you where to stand",
    isShown: showOutline,
  },
];
const SOUND_LABELS = {
  on: { label: "Sound on", detail: "MoveMint speaks to you" },
  off: { label: "Sound off", detail: "No talking. Words stay on the screen" },
};
const CONTRAST_LABELS = {
  standard: { label: "Standard colours", detail: "Soft cream and dark blue" },
  high: { label: "High contrast", detail: "Brighter background, darker text and lines" },
};

/**
 * Settings > Text size and colours. Each choice applies at once (so it can be judged right there), is
 * remembered on this computer, and, when signed in, saved to their account so it follows them.
 * Plain radio buttons underneath: keyboard and screen readers work as usual.
 * camera: also offer the exercise screen choices (patients): words on screen, and sound. Words can be hidden
 * only while sound is on, so there is always some feedback.
 */
export default function DisplaySettings({ camera = false }) {
  const [settings, setSettings] = useState(readDisplay);
  const [said, setSaid] = useState("");
  const { status } = useAuth();
  const contrast = effectiveContrast(settings);
  const [soundOn, setSound] = useState(isSoundOn);
  const captions = effectiveCaptions(settings, soundOn);

  const choose = (change, words) => {
    const next = { ...settings, ...change };
    setSettings(next);
    saveDisplay(next);
    setSaid(words);
    if (status === "signedIn") saveDisplaySettings(next).catch(() => {}); // this device keeps it anyway
  };

  return (
    <section aria-labelledby="display-heading" className="@container flex flex-col gap-6">
      <div>
        <Heading id="display-heading">
          {camera ? "Text size, colours and exercise screen" : "Text size and colours"}
        </Heading>
        <p className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">
          Changes show straight away.{" "}
          {status === "signedIn"
            ? "They are saved to your account, so they follow you to other computers."
            : "They are kept on this computer."}
        </p>
      </div>

      {/* Text size beside colours when there is room; each sizes its cards to its own width. */}
      <div className="grid gap-6 @4xl:grid-cols-2 @4xl:gap-10">
        <fieldset className="@container">
          <legend className="text-lead font-bold">Text size</legend>
          {/* Three small cards side by side whenever they fit: sample and name on top, tick underneath. */}
          <div className="mt-3 grid gap-3 @sm:grid-cols-3">
            {TEXT_SIZES.map((size) => (
              <Choice
                key={size}
                stacked
                name="text-size"
                checked={settings.textSize === size}
                onChange={() => choose({ textSize: size }, `Text size: ${SIZE_LABELS[size]}.`)}
              >
                <span aria-hidden="true" className={`block font-bold leading-none ${SIZE_SAMPLE[size]}`}>
                  Aa
                </span>
                <span className="block text-lead font-bold">{SIZE_LABELS[size]}</span>
              </Choice>
            ))}
          </div>
        </fieldset>

        <fieldset className="@container">
          <legend className="text-lead font-bold">Colours</legend>
          <div className="mt-3 grid gap-3 @xl:grid-cols-2">
            {CONTRASTS.map((value) => (
              <Choice
                key={value}
                name="contrast"
                checked={contrast === value}
                onChange={() => choose({ contrast: value }, `${CONTRAST_LABELS[value].label}.`)}
              >
                <span className="block text-lead font-bold">{CONTRAST_LABELS[value].label}</span>
                <span className="block text-body text-ink-soft">{CONTRAST_LABELS[value].detail}</span>
              </Choice>
            ))}
          </div>
          {!settings.contrast && (
            <p className="mt-2 text-body text-ink-soft">
              This follows your computer’s contrast setting until you choose.
            </p>
          )}
        </fieldset>
      </div>

      {camera && (
        <fieldset>
          <legend className="text-lead font-bold">Exercise screen</legend>
          <p className="mt-1 text-body text-ink-soft [text-wrap:pretty]">
            During camera exercises your camera fills the screen. Your count and how to stop are always shown.
          </p>
          <p id="captions-label" className="mt-4 text-body font-bold">
            Words on screen
          </p>
          <div role="radiogroup" aria-labelledby="captions-label" className="mt-2 grid gap-3 @xl:grid-cols-2">
            {["show", "hide"].map((value) => (
              <Choice
                key={value}
                name="captions"
                checked={captions === (value === "show")}
                disabled={value === "hide" && !soundOn}
                onChange={() =>
                  choose({ captions: value === "show" }, `Words on screen: ${CAPTION_LABELS[value].label}.`)
                }
              >
                <span className="block text-lead font-bold">{CAPTION_LABELS[value].label}</span>
                <span className="block text-body text-ink-soft">{CAPTION_LABELS[value].detail}</span>
              </Choice>
            ))}
          </div>
          {!soundOn && <p className="mt-2 text-body text-ink-soft">Words on screen stay on while sound is off.</p>}
          {DRAWINGS.map(({ name, title, show, hide, isShown }) => (
            <div key={name}>
              <p id={`${name}-label`} className="mt-4 text-body font-bold">
                {title}
              </p>
              <div role="radiogroup" aria-labelledby={`${name}-label`} className="mt-2 grid gap-3 @xl:grid-cols-2">
                {[
                  ["show", "Show", show],
                  ["hide", "Hide", hide],
                ].map(([value, label, detail]) => (
                  <Choice
                    key={value}
                    name={name}
                    checked={isShown(settings) === (value === "show")}
                    onChange={() => choose({ [name]: value === "show" }, `${title}: ${label}.`)}
                  >
                    <span className="block text-lead font-bold">{label}</span>
                    <span className="block text-body text-ink-soft">{detail}</span>
                  </Choice>
                ))}
              </div>
            </div>
          ))}
          {canSpeak() && (
            <>
              <p id="sound-label" className="mt-4 text-body font-bold">
                Sound
              </p>
              <div role="radiogroup" aria-labelledby="sound-label" className="mt-2 grid gap-3 @xl:grid-cols-2">
                {["on", "off"].map((value) => (
                  <Choice
                    key={value}
                    name="sound"
                    checked={soundOn === (value === "on")}
                    onChange={() => {
                      setSoundOn(value === "on");
                      setSound(value === "on");
                      setSaid(`${SOUND_LABELS[value].label}.`);
                    }}
                  >
                    <span className="block text-lead font-bold">{SOUND_LABELS[value].label}</span>
                    <span className="block text-body text-ink-soft">{SOUND_LABELS[value].detail}</span>
                  </Choice>
                ))}
              </div>
            </>
          )}
        </fieldset>
      )}

      <p aria-live="polite" className="text-body font-bold">
        {said}
      </p>
    </section>
  );
}

/** One big choice card around a real radio button (the card is its label). */
function Choice({ name, checked, onChange, disabled = false, stacked = false, children }) {
  return (
    <label
      className={[
        "flex min-h-20 items-center gap-4 rounded-control border-4 bg-ground",
        // Stacked (narrow cards): content over the tick, centred. Wide enough again, it sits in a row.
        stacked ? "px-5 py-3 @sm:flex-col @sm:gap-3 @sm:px-3 @sm:py-4 @sm:text-center" : "px-5 py-3",
        "has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink",
        disabled ? "cursor-not-allowed border-dashed border-ink-soft" : "cursor-pointer",
        checked ? "border-mint" : disabled ? "" : "border-ink hover:bg-ground-deep",
      ].join(" ")}
    >
      <input type="radio" name={name} className="sr-only" checked={checked} onChange={onChange} disabled={disabled} />
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</span>
      <span
        aria-hidden="true"
        className={[
          "flex size-12 shrink-0 items-center justify-center rounded-full border-4",
          checked ? "border-mint bg-mint text-ground" : "border-ink-soft bg-ground",
        ].join(" ")}
      >
        {checked && <CheckIcon className="size-7" />}
      </span>
    </label>
  );
}
