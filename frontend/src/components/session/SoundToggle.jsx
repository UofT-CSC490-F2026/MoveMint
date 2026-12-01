import { useState } from "react";
import Button from "@/components/ui/Button.jsx";
import { SoundOffIcon, SpeakerIcon } from "@/components/ui/Icons.jsx";
import { canSpeak, isSoundOn, setSoundOn } from "@/lib/speech/speech.js";

/** Turns spoken coaching on or off. Messages always stay on screen either way. */
export default function SoundToggle({ className = "" }) {
  const [on, setOn] = useState(isSoundOn);
  if (!canSpeak()) return null;
  const toggle = () => {
    setSoundOn(!on);
    setOn(!on);
  };
  return (
    <Button variant="secondary" onClick={toggle} className={className}>
      {on ? <SpeakerIcon className="size-8" /> : <SoundOffIcon className="size-8" />}
      {on ? "Sound on" : "Sound off"}
    </Button>
  );
}
