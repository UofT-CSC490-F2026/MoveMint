import { useState } from "react";
import { saveDisplaySettings } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import Heading from "./Heading.jsx";
import { CheckIcon } from "./Icons.jsx";
import { CONTRASTS, TEXT_SIZES, effectiveCameraLayout, effectiveContrast, readDisplay, saveDisplay } from "../lib/display.js";
import { LAYOUT_LABELS, LAYOUT_ORDER, LayoutPicture } from "./session/CameraLayoutChoice.jsx";

const SIZE_LABELS = { standard: "Standard", large: "Large", largest: "Largest" };
const SIZE_SAMPLE = { standard: "text-body", large: "text-lead", largest: "text-title" };
const CONTRAST_LABELS = {
  standard: { label: "Standard colours", detail: "Soft cream and dark blue" },
  high: { label: "High contrast", detail: "Brighter background, darker text and lines" },
};

/**
 * Settings > Text size and colours. Each choice applies at once (so it can be judged right there), is
 * remembered on this computer, and, when signed in, saved to their account so it follows them.
 * Plain radio buttons underneath: keyboard and screen readers work as usual.
 * camera: also offer the camera exercise layout (patients; it can be changed during the exercise too).
 */
export default function DisplaySettings({ camera = false }) {
  const [settings, setSettings] = useState(readDisplay);
  const [said, setSaid] = useState("");
  const { status } = useAuth();
  const contrast = effectiveContrast(settings);
  const layout = effectiveCameraLayout(settings);

  const choose = (change, words) => {
    const next = { ...settings, ...change };
    setSettings(next);
    saveDisplay(next);
    setSaid(words);
    if (status === "signedIn") saveDisplaySettings(next).catch(() => {}); // this device keeps it anyway
  };

  return (
    <section aria-labelledby="display-heading" className="flex flex-col gap-6">
      <div>
        <Heading id="display-heading">
          {camera ? "Text size, colours and camera view" : "Text size and colours"}
        </Heading>
        <p className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">
          Changes show straight away.{" "}
          {status === "signedIn" ? "They are saved to your account, so they follow you to other computers." : "They are kept on this computer."}
        </p>
      </div>

      <fieldset>
        <legend className="text-lead font-bold">Text size</legend>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          {TEXT_SIZES.map((size) => (
            <Choice
              key={size}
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

      <fieldset>
        <legend className="text-lead font-bold">Colours</legend>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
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
          <p className="mt-2 text-body text-ink-soft">This follows your computer’s contrast setting until you choose.</p>
        )}
      </fieldset>

      {camera && (
        <fieldset>
          <legend className="text-lead font-bold">Camera view during exercises</legend>
          <p className="mt-1 text-body text-ink-soft">You can also change this during an exercise.</p>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            {LAYOUT_ORDER.map((value) => (
              <Choice
                key={value}
                name="camera-layout"
                checked={layout === value}
                onChange={() => choose({ cameraLayout: value }, `Camera view: ${LAYOUT_LABELS[value].label}.`)}
              >
                <LayoutPicture layout={value} className="mb-2 h-14 w-24" />
                <span className="block text-lead font-bold">{LAYOUT_LABELS[value].label}</span>
                <span className="block text-body text-ink-soft">{LAYOUT_LABELS[value].detail}</span>
              </Choice>
            ))}
          </div>
        </fieldset>
      )}

      <p aria-live="polite" className="text-body font-bold">
        {said}
      </p>
    </section>
  );
}

/** One big choice card around a real radio button (the card is its label). */
function Choice({ name, checked, onChange, children }) {
  return (
    <label
      className={[
        "flex min-h-20 cursor-pointer items-center gap-4 rounded-control border-4 bg-ground px-5 py-3",
        "has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink",
        checked ? "border-mint" : "border-ink hover:bg-ground-deep",
      ].join(" ")}
    >
      <input type="radio" name={name} className="sr-only" checked={checked} onChange={onChange} />
      <span className="flex-1">{children}</span>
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
