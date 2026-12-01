import { useEffect, useState } from "react";
import { getMyCareTeam } from "@/api/index.js";

/** Patients: who looks after them, by first name. Being open about who can see their information. */
export function CareTeamSection() {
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
  if (!team)
    return (
      <p aria-busy="true" className="text-lead text-ink-soft">
        Loading…
      </p>
    );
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
