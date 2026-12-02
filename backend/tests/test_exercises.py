"""The exercise registry (exercises/*.json at the repo root), shared by the frontend and the backend.

Also checks that every exercise the camera counts is supported everywhere it has to be: a counter in
the frontend and the pipeline's own list. A missing piece fails here, not with a patient.
"""

import copy
import json
from pathlib import Path

import pytest

from data_pipeline.shared.gold_schema import EXERCISE_ALIASES
from data_pipeline.shared.schema import EXERCISE_IDS
from backend.app import exercises
from backend.app.baselines import CAMERA_EXERCISES

ROOT = Path(__file__).resolve().parents[2]
COUNTERS = ROOT / "frontend" / "src" / "lib" / "pose" / "counters"

DEMOS = ROOT / "frontend" / "public" / "exercises"

GOOD = {"id": "arm_raise", "name": "Arm raises", "bodyArea": "upper", "kind": "reps", "sides": "each",
        "positions": ["seated", "standing"], "loads": True, "defaultTarget": {"reps": 10},
        "instructions": "Sit tall. Lift your arm forward and up, then lower it slowly.", "camera": None}


def test_the_registry_loads_with_each_file_named_by_its_id():
    assert set(exercises.EXERCISES) == {"sit_to_stand", "arm_abduction", "shoulder_abduction", "side_leg_raise"}
    for path in exercises.REGISTRY_DIR.glob("*.json"):
        if not path.name.endswith(".schema.json"):
            assert path.name == f"{json.loads(path.read_text())['id']}.json"
    assert CAMERA_EXERCISES == {"sit_to_stand", "arm_abduction", "shoulder_abduction", "side_leg_raise"}
    assert exercises.target_key("arm_abduction") == "reps"


def test_every_camera_exercise_has_a_frontend_counter_and_the_pipeline_knows_it():
    for exercise_id in CAMERA_EXERCISES:
        counter = exercises.EXERCISES[exercise_id]["camera"]["counter"]
        assert (COUNTERS / f"{counter}.js").is_file(), f"add frontend/src/lib/pose/counters/{counter}.js"
        canonical = EXERCISE_ALIASES.get(exercise_id, exercise_id)
        assert canonical in EXERCISE_IDS, f"add {canonical} to data_pipeline/shared/schema.py EXERCISE_IDS"
        assert canonical in EXERCISE_ALIASES.values(), f"add {canonical} to EXERCISE_ALIASES in gold_schema.py"


def test_every_counter_file_belongs_to_an_exercise():
    used = {e["camera"]["counter"] for e in exercises.EXERCISES.values() if e["camera"]}
    files = {p.stem for p in COUNTERS.glob("*.js")} - {"index"}
    assert files <= used, f"counters no exercise uses: {sorted(files - used)}"


def test_the_seed_only_uses_registered_exercises():
    from backend.app import seed

    assert {item["exercise_id"] for item in seed.MARGARET_PLAN} <= set(exercises.EXERCISES)


def test_every_demo_picture_and_its_still_frame_exist():
    for exercise in exercises.EXERCISES.values():
        for picture in (exercise.get("demo") or {}).values():
            for one in picture.values() if "left" in picture else [picture]:
                assert (DEMOS / one["src"]).is_file(), f"add frontend/public/exercises/{one['src']}"
                still = one["src"].removesuffix(".gif") + ".png"
                assert (DEMOS / still).is_file(), f"add the still frame frontend/public/exercises/{still}"


def test_a_good_new_exercise_passes():
    assert exercises.check(GOOD, "arm_raise.json") == []
    assert exercises.check({**GOOD, "camera": {"counter": "arm_raise", "view": "side"}}) == []
    picture = {"src": "arm_raise-left.gif", "alt": "A person lifts their arm."}
    assert exercises.check({**GOOD, "instructionsByPosition": {"seated": "Sit tall."},
                            "demo": {"default": {"left": picture, "right": picture}}}) == []
    assert exercises.check({**GOOD, "sides": "none", "demo": {"seated": picture}}) == []


@pytest.mark.parametrize("change, problem", [
    ({"id": "Arm Raise"}, "snake_case"),
    ({"name": ""}, "name"),
    ({"bodyArea": "middle"}, "bodyArea"),
    ({"kind": "stretch"}, "kind"),
    ({"sides": "both"}, "sides"),
    ({"positions": ["lying"]}, "positions"),
    ({"positions": ["seated", "seated"]}, "positions"),
    ({"loads": "yes"}, "loads"),
    ({"defaultTarget": {"seconds": 10}}, "defaultTarget"),
    ({"defaultTarget": {"reps": 0}}, "defaultTarget"),
    ({"instructions": "x" * 301}, "instructions"),
    ({"camera": {"counter": "arm_raise"}}, "camera"),
    ({"camera": {"counter": "arm_raise", "view": "above"}}, "camera"),
    ({"colour": "red"}, "unknown fields"),
    ({"instructionsByPosition": {"standing_with_support": "Hold on."}}, "instructionsByPosition"),
    ({"instructionsByPosition": {"seated": ""}}, "instructionsByPosition"),
    ({"demo": {}}, "demo"),
    ({"demo": {"lying": {"src": "a.gif", "alt": "A"}}}, "demo"),
    ({"demo": {"default": {"src": "a.gif", "alt": "A"}}}, "demo default must be {left, right}"),
    ({"demo": {"default": {"left": {"src": "a.mp4", "alt": "A"}, "right": {"src": "b.gif", "alt": "B"}}}}, "demo"),
    ({"demo": {"default": {"left": {"src": "a.gif", "alt": ""}, "right": {"src": "b.gif", "alt": "B"}}}}, "demo"),
], ids=lambda value: value if isinstance(value, str) else None)
def test_mistakes_are_named(change, problem):
    data = {**copy.deepcopy(GOOD), **change}
    found = exercises.check(data, "arm_raise.json")
    assert any(problem in p for p in found), found


def test_a_missing_field_and_a_wrong_file_name_are_named():
    data = {k: v for k, v in GOOD.items() if k != "camera"}
    assert exercises.check(data, "arm_raise.json") == ["missing ['camera']"]
    assert exercises.check(GOOD, "arm_raises.json") == ["file must be named arm_raise.json"]


def test_a_bad_file_stops_loading_and_says_which(tmp_path):
    (tmp_path / "arm_raise.json").write_text(json.dumps(GOOD))
    (tmp_path / "squat.json").write_text(json.dumps({**GOOD, "id": "squat", "kind": "stretch"}))
    (tmp_path / "broken.json").write_text("{")
    (tmp_path / "exercise.schema.json").write_text("{}")  # the schema isn't an exercise
    with pytest.raises(exercises.RegistryError) as error:
        exercises.load(tmp_path)
    assert "squat.json: kind must be one of" in str(error.value)
    assert "broken.json: not valid JSON" in str(error.value)
    (tmp_path / "squat.json").unlink()
    (tmp_path / "broken.json").unlink()
    assert list(exercises.load(tmp_path)) == ["arm_raise"]
    with pytest.raises(exercises.RegistryError, match="No exercises"):
        exercises.load(tmp_path / "missing")
