import { useCallback, useState } from "react";
import { saveDisplaySettings } from "../api/index.js";
import { useSignedIn } from "../auth/AuthContext.jsx";
import { effectiveCameraLayout, readDisplay, saveDisplay } from "./display.js";

/**
 * The camera exercise layout ("side" | "big" | "mirror") and a way to change it. A change is remembered on
 * this computer at once and, when signed in, saved to the account so it follows the person (like text size).
 */
export default function useCameraLayout() {
  const signedIn = useSignedIn();
  const [layout, setLayout] = useState(() => effectiveCameraLayout(readDisplay()));
  const choose = useCallback(
    (next) => {
      setLayout(next);
      saveDisplay({ ...readDisplay(), cameraLayout: next });
      if (signedIn) saveDisplaySettings({ cameraLayout: next }).catch(() => {}); // this device keeps it anyway
    },
    [signedIn],
  );
  return [layout, choose];
}
