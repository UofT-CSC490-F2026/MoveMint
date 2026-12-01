// Camera counters, one file per counter (named by the "camera.counter" in exercises/<id>.json).
// Each file's default export:
//   id                       the counter's name, the same as its file name
//   startMessage             what to do for calibration, e.g. "Stand tall and still in front of your chair"
//   notInStartMessage        said when they hold still but not in that position
//   inStartPosition(world)   true when MediaPipe's world landmarks show the start position
//   setup                    how the exercise is set up and described, so the screens match it:
//                              getReady     count-in caption and spoken line ("Stand tall in front of your chair")
//                              place        where they stand, to the patient ("with your chair behind you")
//                              clinicSpace  what the camera faces, to the clinician ("a clear space and a sturdy chair")
//                              clinicPlace  how the patient stands, to the clinician ("in front of the chair")
//                              repsName     the reps, plural ("sit-to-stands")
//                              chair        where their chair or support is: "behind" or "beside" them, or null for none
//                              supportName  what it is, in words ("chair", "sturdy support"), or null for none
//                              measures     [[rep field, label], ...] shown when a clinician reviews a baseline
//   create()                 a fresh counter: { update(world, tMs) → reps so far, atStart }
//                            atStart: back in the start position, so the next rep must end here
//                            (a rep that ends somewhere else was walking, and isn't counted)
// liveSession.js does the rest for every exercise: framing, holding still, losing and finding the
// person, the raised-hand stop and the recording. The pipeline needs the matching exercise too
// (data_pipeline); backend/tests/test_exercises.py checks both exist.
const modules = import.meta.glob("./*.js", { eager: true, import: "default" });

export const COUNTERS = Object.fromEntries(
  Object.entries(modules)
    .filter(([path]) => !path.endsWith("/index.js"))
    .map(([path, counter]) => {
      const name = path.split("/").at(-1).replace(/\.js$/, "");
      if (counter?.id !== name) throw new Error(`lib/pose/counters/${name}.js must export a counter with id "${name}"`);
      return [name, counter];
    }),
);

// For a counter without setup wording: nothing exercise-specific (no chair).
const GENERIC_SETUP = {
  getReady: "Stand tall and get ready",
  place: "with clear space around you",
  clinicSpace: "a clear space",
  clinicPlace: "in the middle of the space",
  repsName: "reps",
  chair: null,
  supportName: null,
  measures: [],
};

/** The camera setup wording for an exercise (its counter's setup), e.g. cameraSetup(exercise).getReady. */
export const cameraSetup = (exercise) => COUNTERS[exercise?.camera?.counter]?.setup ?? GENERIC_SETUP;
