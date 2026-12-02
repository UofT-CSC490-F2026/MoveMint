import { useEffect, useState } from "react";
import Button from "@/components/ui/Button.jsx";
import { SpeakerIcon } from "@/components/ui/Icons.jsx";
import { canSpeak, speak, stopSpeaking } from "@/lib/speech/speech.js";

/** "Read this to me": reads a step's text aloud on request, even when sound is turned off. */
export default function ReadAloudButton({ text, className = "" }) {
  const [reading, setReading] = useState(false);
  useEffect(() => () => stopSpeaking(), []);
  if (!canSpeak()) return null;

  const toggle = () => {
    if (reading) {
      stopSpeaking();
      setReading(false);
      return;
    }
    setReading(true);
    speak(text, { force: true, onEnd: () => setReading(false) });
  };

  return (
    <Button variant="secondary" onClick={toggle} className={className}>
      <SpeakerIcon className="size-8" />
      {reading ? "Stop reading" : "Read this to me"}
    </Button>
  );
}
