"""The exercise registry: one JSON file per exercise in exercises/ at the repo root.

The frontend reads the same files (frontend/src/data/exercises.js), so an exercise is defined once.
Each file is checked here against the rules in exercises/exercise.schema.json, and a bad file stops
the app from starting rather than failing later with a patient. How to add one: exercises/README.md.

  EXERCISES          {id: exercise} for every file
  CAMERA_EXERCISES   ids the camera can count (camera is set)
"""

import json
import os
from pathlib import Path
import re

ID = re.compile(r"^[a-z0-9_]{1,64}$")
BODY_AREAS = frozenset({"upper", "lower"})
KINDS = {"reps": "reps", "hold": "seconds", "walk": "steps"}  # kind -> its target's key
SIDES = frozenset({"none", "each"})
POSITIONS = frozenset({"seated", "standing_with_support", "standing"})
CAMERA_VIEWS = frozenset({"front", "side", "oblique"})
TARGET_MAX = {"reps": 100, "seconds": 600, "steps": 10000}
FIELDS = {"id", "name", "bodyArea", "kind", "sides", "positions", "loads", "defaultTarget", "instructions", "camera"}
OPTIONAL = {"$schema", "catalog", "instructionsByPosition", "demo"}
DEMO_SRC = re.compile(r"^[a-z0-9_-]{1,80}\.gif$")

# backend/app/exercises.py -> the repo root. In the API image, exercises/ is copied next to backend/.
REGISTRY_DIR = Path(os.environ.get("EXERCISES_DIR") or Path(__file__).resolve().parents[2] / "exercises")


class RegistryError(ValueError):
    pass


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value.strip()) <= limit


def check(data, filename=None):
    """The problems with one exercise, in words ([] when it's fine). Same rules as exercise.schema.json."""
    if not isinstance(data, dict):
        return ["must be a JSON object"]
    problems = []
    missing = FIELDS - data.keys()
    extra = data.keys() - FIELDS - OPTIONAL
    if missing:
        problems.append(f"missing {sorted(missing)}")
    if extra:
        problems.append(f"unknown fields {sorted(extra)}")
    exercise_id = data.get("id")
    if not (isinstance(exercise_id, str) and ID.fullmatch(exercise_id)):
        problems.append("id must be snake_case: a-z, 0-9 and _")
    elif filename is not None and filename != f"{exercise_id}.json":
        problems.append(f"file must be named {exercise_id}.json")
    if "name" in data and not _text(data["name"], 60):
        problems.append("name must be 1-60 characters")
    if "instructions" in data and not _text(data["instructions"], 300):
        problems.append("instructions must be 1-300 characters")
    if "bodyArea" in data and data["bodyArea"] not in BODY_AREAS:
        problems.append(f"bodyArea must be one of {sorted(BODY_AREAS)}")
    kind = data.get("kind")
    if "kind" in data and kind not in KINDS:
        problems.append(f"kind must be one of {sorted(KINDS)}")
    if "sides" in data and data["sides"] not in SIDES:
        problems.append(f"sides must be one of {sorted(SIDES)}")
    positions = data.get("positions")
    if "positions" in data and not (isinstance(positions, list) and all(p in POSITIONS for p in positions)
                                    and len(set(positions)) == len(positions)):
        problems.append(f"positions must be a list of different values from {sorted(POSITIONS)}")
    if "loads" in data and not isinstance(data["loads"], bool):
        problems.append("loads must be true or false")
    if "catalog" in data and not isinstance(data["catalog"], bool):
        problems.append("catalog must be true or false")
    target = data.get("defaultTarget")
    if "defaultTarget" in data and kind in KINDS:
        key = KINDS[kind]
        value = target.get(key) if isinstance(target, dict) else None
        if not (isinstance(target, dict) and set(target) == {key} and type(value) is int
                and 1 <= value <= TARGET_MAX[key]):
            problems.append(f"defaultTarget must be {{\"{key}\": 1-{TARGET_MAX[key]}}} for kind {kind}")
    camera = data.get("camera")
    if camera is not None and "camera" in data:
        if not (isinstance(camera, dict) and {"counter", "view"} <= set(camera) <= {"counter", "view", "positions"}
                and isinstance(camera["counter"], str) and ID.fullmatch(camera["counter"])
                and camera["view"] in CAMERA_VIEWS):
            problems.append(f"camera must be null or {{counter, view}}, view one of {sorted(CAMERA_VIEWS)}")
        elif "positions" in camera and not (isinstance(camera["positions"], list) and camera["positions"]
                                             and all(p in POSITIONS for p in camera["positions"])
                                             and len(set(camera["positions"])) == len(camera["positions"])):
            problems.append("camera positions must be distinct supported positions")
    problems += _check_position_text(data.get("instructionsByPosition"), positions)
    problems += _check_demo(data.get("demo"), data.get("sides"))
    return problems


def _check_position_text(by_position, positions):
    if by_position is None:
        return []
    allowed = set(positions) if isinstance(positions, list) else set()
    if not (isinstance(by_position, dict) and set(by_position) <= allowed
            and all(_text(text, 300) for text in by_position.values())):
        return ["instructionsByPosition must map the exercise's own positions to 1-300 characters"]
    return []


def _picture(value):
    return (isinstance(value, dict) and set(value) == {"src", "alt"} and isinstance(value["src"], str)
            and DEMO_SRC.fullmatch(value["src"]) is not None and _text(value["alt"], 300))


def _check_demo(demo, sides):
    """The "How to do it" pictures: {position or "default": picture}, a picture per side for sides "each"."""
    if demo is None:
        return []
    if not (isinstance(demo, dict) and demo and set(demo) <= POSITIONS | {"default"}):
        return [f"demo must map positions or \"default\" to pictures, keys from {sorted(POSITIONS | {'default'})}"]
    for key, value in demo.items():
        sided = isinstance(value, dict) and set(value) == {"left", "right"} and all(map(_picture, value.values()))
        if not (sided if sides == "each" else _picture(value)):
            shape = "{left, right} of {src, alt}" if sides == "each" else "{src, alt}"
            return [f"demo {key} must be {shape}, src a .gif file name"]
    return []


def load(directory=REGISTRY_DIR):
    """Every exercise in the folder, by id. Raises RegistryError naming each bad file."""
    directory = Path(directory)
    files = sorted(p for p in directory.glob("*.json") if not p.name.endswith(".schema.json"))
    if not files:
        raise RegistryError(f"No exercises found in {directory}")
    exercises, problems = {}, []
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            problems.append(f"{path.name}: not valid JSON ({error})")
            continue
        found = check(data, path.name)
        if found:
            problems.append(f"{path.name}: {'; '.join(found)}")
            continue
        data.pop("$schema", None)
        exercises[data["id"]] = data
    if problems:
        raise RegistryError("Bad exercise files:\n  " + "\n  ".join(problems))
    return exercises


EXERCISES = load()
CAMERA_EXERCISES = frozenset(exercise_id for exercise_id, e in EXERCISES.items() if e["camera"])


def target_key(exercise_id):
    """"reps", "seconds" or "steps": the target an exercise is measured by."""
    return KINDS[EXERCISES[exercise_id]["kind"]]
