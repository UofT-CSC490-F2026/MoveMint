import { useEffect, useRef } from "react";
import { JoinCareTeam } from "@/components/join/JoinCareTeam.jsx";

/** Settings > Your care team > Add my clinician: a free account joins a clinician with the code they gave. */
export default function AddClinician() {
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);
  return <JoinCareTeam headingRef={headingRef} cancelTo="/settings#care-team" />;
}
