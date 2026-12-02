# Exercises

One JSON file per exercise. The frontend (`frontend/src/data/exercises.js`) and the backend
(`backend/app/exercises.py`) both read these files, so an exercise is defined once. The rules for a
file are in `exercise.schema.json`; editors that understand JSON Schema check them as you type, and
the backend refuses to start with a bad file, naming it.

| File | What it is |
|---|---|
| `<id>.json` | one exercise |
| `exercise.schema.json` | the rules every exercise file follows |

## Add an exercise

### 1. The JSON file (always)

Copy an existing file to `exercises/<id>.json` and change it. The id is snake_case and never changes
once used: plans and results keep it.

```json
{
  "$schema": "./exercise.schema.json",
  "id": "arm_raise",
  "name": "Arm raises",
  "bodyArea": "upper",
  "kind": "reps",
  "sides": "each",
  "positions": ["seated", "standing_with_support", "standing"],
  "loads": true,
  "defaultTarget": { "reps": 10 },
  "instructions": "Sit tall. Lift your arm forward and up, then lower it slowly.",
  "camera": null
}
```

| Field | Values |
|---|---|
| `name` | What patients and clinicians see. Up to 60 characters. |
| `bodyArea` | `upper` or `lower` |
| `kind` | `reps` (count them), `hold` (a timed hold) or `walk` (steps) |
| `sides` | `none`, or `each`: done on the left and the right separately |
| `positions` | Which of `seated`, `standing_with_support`, `standing` the clinician may choose. Empty: the exercise has its own position (sit to stand). |
| `loads` | `true` if the clinician may add something to hold or wear: a weight, a band, a water bottle |
| `defaultTarget` | `{ "reps": n }`, `{ "seconds": n }` or `{ "steps": n }`, matching `kind`. Only used if the plan can't load. |
| `instructions` | One or two short sentences, at a grade 6 reading level |
| `camera` | `null` for tap-to-count, or `{ "counter": "<name>", "view": "front" \| "side" \| "oblique" }` |
| `camera.positions` | Optional supported camera positions. Other prescribed positions use tap-to-count. |
| `catalog` | Optional boolean, default true. False preserves a compatibility ID without offering it for new plans. |
| `instructionsByPosition` | Optional. `{ "<position>": "..." }`: the instructions worded for one of its positions (e.g. seated). Positions not listed use `instructions`. |
| `demo` | Optional. The "How to do it" picture: `{ "<position>" or "default": picture }`. A picture is `{ "src": "<name>.gif", "alt": "..." }`, or `{ "left": picture, "right": picture }` for exercises done on each side. |

### Demo pictures

Put the looping GIF in `frontend/public/exercises/` and a still frame next to it with the same name as a
`.png` (shown for reduced motion and when paused). Name them `<id>-<side>.gif`, or `<id>.gif` with no side.
Pictures are **mirror images** of the patient, like the mirrored camera view: the `left` picture moves the
limb on the left of the picture. Say so in the alt text ("Copy it with your left arm").
`backend/tests/test_exercises.py` checks every picture and still frame exists.

That's enough for the plan editor, Today, tap-to-count, progress and the backend's plan checks.

> `positions` and `loads` are recorded now but used from the prescription work (sets, sides,
> position, load) onwards.

### 2. A pictogram (when you can)

Add a drawing keyed by the id to `FIGURES` in `frontend/src/components/ui/Pictogram.jsx` (64-unit grid,
round strokes). Until then the exercise shows a plain standing figure.

### 3. Camera counting (only if the camera counts it)

Set `camera` in the JSON, then add both halves:

- **Frontend counter:** `frontend/src/lib/pose/counters/<counter>.js`. `sit_to_stand.js` is the example.
  Its default export:

  | Part | What it does |
  |---|---|
  | `id` | the counter's name, the same as the file name |
  | `startMessage` | what to do for calibration, e.g. "Stand tall and still beside your chair" |
  | `notInStartMessage` | said when they hold still but not in that position |
  | `inStartPosition(world)` | true when MediaPipe's world landmarks show the start position |
  | `create()` | a fresh counter: `update(world, tMs)` returns the reps so far; `atStart` is true when they're back in the start position |

  `lib/session/liveSession.js` does everything else for every exercise: framing, holding still, losing and
  finding the person, the raised-hand stop, not counting a rep that ends somewhere else (walking),
  and the recording.

`arm_abduction` is the stable plan ID and uses the `shoulder_abduction` counter and
analysis alias. The `shoulder_abduction` registry file remains a hidden compatibility
entry. Add new model artifacts to `form-analysis-model/exercise_models.json` (or a
deployment-mounted registry); the shared API and frontend transport need no
exercise-specific endpoints. See `backend/README.md`, "Exercise coaching and deployment".
- **Pipeline:** add the id to `EXERCISE_IDS` in `data_pipeline/shared/schema.py` and to
  `EXERCISE_ALIASES` in `data_pipeline/shared/gold_schema.py`, with the segmentation and features
  that measure it.

## Retire an exercise

Delete its JSON file (and its pictogram and counter, if it had them). Plans can't use it after that,
so add an Alembic migration that moves the plan items still running onto another exercise:
`backend/migrations/versions/0020_replace_retired_exercises.py` is the example. To remove it from
the app entirely, add a second migration that deletes its old results, unwell reports, baselines,
sessions and ended plan items, and drops it from plan history (`0021_delete_retired_exercise_records.py`).
If a plan still names it, the plan editor leaves it out and says so.

Tests in `frontend/test` and `backend/tests` should use exercises from this folder. To test a kind
the folder has none of right now (a timed hold, or tap-to-count with no sides), add a test-only
exercise: `hold_exercise` in `backend/tests/conftest.py`, or a `vi.mock` of `src/data/exercises.js`
as in `frontend/test/prescription.test.jsx`.

## Checks

- `npm test` in `frontend/` (`test/exercises.test.jsx`): every exercise loads with what screens need
  and has a pictogram or the plain figure; every exercise with `camera` has a counter, and every
  counter has the same shape.
- `pytest` in `backend/` (`tests/test_exercises.py`): every file follows the rules and is named by
  its id; every exercise with `camera` has a frontend counter and is known to the pipeline; every
  counter file belongs to an exercise; the dev seed only uses registered exercises.
- Plans can only use exercises in this folder, measured the way their `kind` says (reps or seconds).

## Deploying

The API image needs this folder next to `backend/` (`infra/containers/api/Dockerfile` copies it; release steps in
`infra/DEPLOYMENT.md`). Set
`EXERCISES_DIR` to read it from somewhere else.
