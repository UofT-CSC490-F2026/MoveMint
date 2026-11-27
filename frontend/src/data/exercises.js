// Exercise registry. Screens read everything about an exercise from here, so adding an
// Otago exercise means adding an entry (and a pictogram), not editing screens.
//
// kind:     "reps" (count repetitions) | "hold" (timed balance hold) | "walk" (steps or distance)
// perSide:  done on the left and right separately
// tracking: "live" = camera pose tracking and feedback exist (backend pipeline + model)
//           "manual" = no model yet; the patient taps to count or follows a timer
// defaultTarget: used only when today's plan cannot be loaded; the clinician's plan sets the real one
export const EXERCISES = {
  sit_to_stand: {
    id: "sit_to_stand",
    name: "Sit to stand",
    kind: "reps",
    perSide: false,
    tracking: "live",
    pictogram: "sit_to_stand",
    defaultTarget: { reps: 10 },
    instructions: "Sit near the front of a sturdy chair. Stand up tall, then sit down slowly.",
  },
  calf_raise: {
    id: "calf_raise",
    name: "Calf raises",
    kind: "reps",
    perSide: false,
    tracking: "manual",
    pictogram: "calf_raise",
    defaultTarget: { reps: 10 },
    instructions: "Hold the back of a chair. Rise up onto your toes, then lower slowly.",
  },
  one_leg_stand: {
    id: "one_leg_stand",
    name: "One leg stand",
    kind: "hold",
    perSide: true,
    tracking: "manual",
    pictogram: "one_leg_stand",
    defaultTarget: { seconds: 10 },
    instructions: "Hold the back of a chair. Lift one foot and balance, then switch sides.",
  },
};

export function getExercise(id) {
  return EXERCISES[id] ?? null;
}

/** Plain-language target, e.g. "10 times" or "10 seconds each side". */
export function describeTarget(exercise, target) {
  if (!exercise || !target) return "";
  const each = exercise.perSide ? " each side" : "";
  if (exercise.kind === "hold") return `${target.seconds} seconds${each}`;
  if (exercise.kind === "walk") return `${target.steps} steps`;
  return `${target.reps} times${each}`;
}
