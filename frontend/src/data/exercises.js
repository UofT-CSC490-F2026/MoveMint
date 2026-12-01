// @ts-check
// The exercise registry, read from exercises/*.json at the repo root: one file per exercise, shared
// with the backend (backend/app/exercises.py checks the same files). Screens read everything about an
// exercise from here, so adding one means adding a JSON file (and, for the camera, a counter in
// lib/pose/counters/), not editing screens. How to add one: exercises/README.md.
//
// Each exercise, as screens use it:
//   id, name, bodyArea ("upper" | "lower"), kind ("reps" | "hold" | "walk"), instructions,
//   sides ("none" | "each"), positions, loads, defaultTarget, camera ({ counter, view } or null)
// and, worked out from those:
//   perSide:   done on the left and right separately (sides === "each")
//   tracking:  "live" = the camera counts it (camera is set); "manual" = tap to count or follow a timer
//   pictogram: its drawing in components/ui/Pictogram.jsx (a plain figure until it has one)
const files = import.meta.glob(["../../../exercises/*.json", "!../../../exercises/*.schema.json"], {
  eager: true,
  import: "default",
});

function fromFile(data) {
  const { $schema, ...exercise } = data;
  return {
    ...exercise,
    perSide: exercise.sides === "each",
    tracking: exercise.camera ? "live" : "manual",
    pictogram: exercise.id,
  };
}

export const EXERCISES = Object.fromEntries(
  Object.values(files)
    .map(fromFile)
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((exercise) => [exercise.id, exercise]),
);

export function getExercise(id) {
  return EXERCISES[id] ?? null;
}

export function cameraInstruction(exercise) {
  return (
    {
      front: "Face the camera and keep your whole body in view.",
      side: "Turn sideways to the camera and keep your whole body in view.",
      oblique: "Turn slightly so the camera can see your front and side. Keep your whole body and raised limb in view.",
    }[exercise?.camera?.view] ?? ""
  );
}

/** Plain-language target, e.g. "10 times" or "10 seconds each side". */
export function describeTarget(exercise, target) {
  if (!exercise || !target) return "";
  const each = exercise.perSide ? " each side" : "";
  if (exercise.kind === "hold") return `${target.seconds} seconds${each}`;
  if (exercise.kind === "walk") return `${target.steps} steps`;
  return `${target.reps} times${each}`;
}
