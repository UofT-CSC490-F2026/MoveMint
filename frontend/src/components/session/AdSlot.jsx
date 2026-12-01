import { useState } from "react";
import { useHasCareTeam } from "@/auth/AuthContext.jsx";
import { KEYS, getItem } from "@/lib/storage.js";

// Placeholder house ads: first-party and fixed, with no third-party scripts on a page where the camera is on
// (the CSP stays strict). Never chosen from health data: not the exercise just done, not the self-check answers.
const HOUSE_ADS = [
  { title: "Exercise with a friend", text: "MoveMint is free. Tell a friend or family member about it." },
  {
    title: "Have a physiotherapist?",
    text: "Add them in Settings with their code, and they can follow your progress.",
  },
  { title: "A daily reminder helps", text: "Choose a time in Settings, and we’ll email you on exercise days." },
];

/**
 * An ad during the rest between sets, for free accounts after their first saved session (KEYS.sessionSaved, per
 * person on this device). In the page's flow below the countdown, so it never covers "I'm ready", Pause, Stop or
 * "I feel unwell", and it never delays anything: it has no timers, sound, movement or links of its own.
 */
export function AdSlot() {
  const free = !useHasCareTeam();
  const [ad] = useState(() => HOUSE_ADS[Math.floor(Math.random() * HOUSE_ADS.length)]);
  if (!free || getItem(KEYS.sessionSaved) !== "1") return null;
  return (
    <aside aria-label="Advertisement" className="rounded-control border-2 border-dashed border-ink-soft p-4">
      <p className="text-body font-bold uppercase tracking-wide text-ink-soft">Advertisement</p>
      <p className="mt-1 text-lead font-bold">{ad.title}</p>
      <p className="text-body [text-wrap:pretty]">{ad.text}</p>
    </aside>
  );
}
