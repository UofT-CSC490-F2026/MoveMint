// Camera counters, one file per counter (named by the "camera.counter" in exercises/<id>.json).
// Each file's default export:
//   id                       the counter's name, the same as its file name
//   startMessage             what to do for calibration, e.g. "Stand tall and still beside your chair"
//   notInStartMessage        said when they hold still but not in that position
//   inStartPosition(world)   true when MediaPipe's world landmarks show the start position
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
      if (counter?.id !== name) throw new Error(`lib/counters/${name}.js must export a counter with id "${name}"`);
      return [name, counter];
    }),
);
