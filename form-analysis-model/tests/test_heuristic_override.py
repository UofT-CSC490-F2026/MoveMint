"""A clear heuristic fault can fail a rep the exercise model passed (shoulder abduction elbow bend)."""

from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.exercise_model import RECIPES
from form_analysis.session_analysis import SessionAnalysis


class StubEngine:
    config = SimpleNamespace(threshold=.35, thresholds={})

    def __init__(self, selected):
        self.selected, self.calls = selected, []

    def evaluate(self, payload, rep, *, baseline=None, checks=None):
        self.calls.append(checks)
        return {"scores": {"elbow_bent": .9}, "selected": self.selected, "summary": "Straighten your elbow."}


def analysis(engine):
    out = SessionAnalysis.__new__(SessionAnalysis)
    out.heuristics, out.exercise_recipes = engine, RECIPES
    return out


def summary(predicted_correct=True, basis="exercise_classifier"):
    return {"reps": [{"rep_index": 0, "start_ms": 0, "end_ms": 1, "assessment": {
        "status": "assessed", "exercise_id": "shoulder_abduction", "predicted_correct": predicted_correct,
        "needs_review": not predicted_correct, "assessment_basis": basis, "cause": None}}]}


def run(engine, data):
    import form_analysis.session_analysis as module
    original, module.analysis_payload = module.analysis_payload, lambda payload: payload
    try:
        analysis(engine).attach_heuristic_feedback(data, {"exercise_id": "shoulder_abduction"})
    finally:
        module.analysis_payload = original
    return data["reps"][0]["assessment"]


def test_a_clear_elbow_bend_fails_a_rep_the_model_passed_and_stays_failed_on_the_next_snapshot():
    engine, data = StubEngine("elbow_bent"), summary()
    assessment = run(engine, data)
    assert engine.calls == [RECIPES["shoulder_abduction"]["heuristic_overrides"]]
    assert (assessment["predicted_correct"], assessment["cause"], assessment["heuristic_override"]) == \
        (False, "elbow_bent", "elbow_bent")
    run(engine, data)
    assert engine.calls[-1] == RECIPES["shoulder_abduction"]["heuristic_overrides"]
    assert assessment["predicted_correct"] is False


def test_no_override_when_the_check_passes_or_the_model_already_failed_the_rep():
    assessment = run(StubEngine(None), summary())
    assert assessment["predicted_correct"] is True and "heuristic_override" not in assessment
    engine = StubEngine("too_low")
    assessment = run(engine, summary(predicted_correct=False))
    assert engine.calls == [None] and assessment["predicted_correct"] is False
