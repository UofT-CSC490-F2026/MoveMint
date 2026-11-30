"""Extensible exercise registry with bounded, session-local mobility adaptation."""

from collections import OrderedDict
from dataclasses import dataclass, field
from statistics import mean
import os
import random
from threading import Lock
from time import monotonic

from . import shoulder_abduction, side_leg_raise, sit_to_stand


@dataclass(frozen=True)
class Config:
    threshold: float = .35
    thresholds: dict[str, float] = field(default_factory=dict)
    failed_attempts: int = 3
    accommodation_reps: int = 5
    session_ttl_s: float = 1800
    max_sessions: int = 128

    def __post_init__(self):
        if any(not 0 <= v <= 1 for v in [self.threshold, *self.thresholds.values()]):
            raise ValueError("Heuristic thresholds must be between zero and one")
        if min(self.failed_attempts, self.accommodation_reps, self.max_sessions, self.session_ttl_s) <= 0:
            raise ValueError("Heuristic adaptation and cache limits must be positive")

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        return cls(threshold=float(env.get("FORM_HEURISTIC_THRESHOLD", ".35")),
                   accommodation_reps=int(env.get("FORM_HEURISTIC_ACCOMMODATION_REPS", "5")))


class FeedbackEngine:
    def __init__(self, config=None, *, choose=random.choice):
        self.config = config or Config.from_env()
        self.choose = choose
        self.exercises = {"sit_to_stand": (self._measure_sit_to_stand, sit_to_stand.RESPONSES),
                          "side_leg_raise": (self._measure_side_leg_raise, side_leg_raise.RESPONSES),
                          "shoulder_abduction": (self._measure_shoulder_abduction, shoulder_abduction.RESPONSES)}
        self.sessions = OrderedDict()
        self.lock = Lock()

    def register(self, exercise_id, measure, responses):
        """measure(rep_frames, calibration_frames, camera_view) returns nonnegative deviations."""
        self.exercises[exercise_id] = (measure, responses)

    @staticmethod
    def _measure_sit_to_stand(frames, standing, view):
        # Subtract the personal baseline before clipping, so severe deviations
        # do not all saturate at 1 and conceal further deterioration.
        return sit_to_stand.measure(frames, standing, view, score_limit=None)

    @staticmethod
    def _measure_side_leg_raise(frames, standing, view):
        return side_leg_raise.measure(frames, standing, view, score_limit=None)

    @staticmethod
    def _measure_shoulder_abduction(frames, standing, view):
        return shoulder_abduction.measure(frames, standing, view, score_limit=None, signed=True)

    def measure_rep(self, payload, rep):
        exercise = self.exercises.get(payload["exercise_id"])
        if exercise is None:
            return None
        calibration = payload.get("calibration") or {}
        frames = [f for f in payload["frames"] if rep["start_ms"] <= f["t_ms"] <= rep["end_ms"]]
        standing = [f for f in payload["frames"] if calibration.get("start_ms", 0) <= f["t_ms"] < calibration.get("end_ms", 0)]
        return exercise[0](frames, standing, payload.get("camera_view"))

    def baseline_profile(self, recordings):
        """Average three independently measured reference reps; omit incomplete checks."""
        if len(recordings) != 3:
            return {"rep_count": 0, "scores": {}}
        measured = [self.measure_rep(payload, rep) for payload, rep in recordings]
        if any(not scores for scores in measured):
            return {"rep_count": 0, "scores": {}}
        common = set.intersection(*(set(scores) for scores in measured))
        return {"rep_count": 3,
                "scores": {name: mean(scores[name] for scores in measured) for name in sorted(common)}}

    def evaluate(self, payload, rep, *, baseline=None, checks=None):
        """Cue for a rep the classifier called incorrect.

        checks limits the review to those check names. As a dict ({name: threshold}) it also runs on a
        rep the classifier passed, each check at its own (stricter) threshold: a clear fault the
        classifier missed.
        """
        assessment = rep.get("assessment", {})
        result = {"status": "local", "source": "heuristic", "summary": "", "scores": {},
                  "selected": None, "accommodated": [], "model": None}
        if assessment.get("status") != "assessed" or (assessment.get("predicted_correct") is not False and not checks):
            return {**result, "reason": "classifier_not_incorrect"}
        thresholds = dict(checks) if isinstance(checks, dict) else {}
        if thresholds:
            result["override_checks"] = thresholds
        exercise = payload["exercise_id"]
        if exercise not in self.exercises:
            return {**result, "reason": "unsupported_exercise"}
        offsets = (baseline or {}).get("scores", {}) if (baseline or {}).get("rep_count") == 3 else {}
        key = (payload["participant_id"], payload["session_id"], exercise, tuple(sorted(offsets.items())),
               None if checks is None else tuple(sorted(checks)))
        with self.lock:
            now = monotonic()
            for old in list(self.sessions):
                if now - self.sessions[old]["touched"] > self.config.session_ttl_s:
                    del self.sessions[old]
            state = self.sessions.setdefault(key, {"touched": now, "results": {}, "failures": {}, "until": {}})
            state["touched"] = now
            self.sessions.move_to_end(key)
            while len(self.sessions) > self.config.max_sessions:
                self.sessions.popitem(last=False)
            # Cumulative snapshots and HTTP retries never count as new failed attempts.
            rep_id = (rep["rep_index"], rep["start_ms"], rep["end_ms"], tuple(sorted(thresholds.items())))
            if rep_id in state["results"]:
                return state["results"][rep_id]
            _, responses = self.exercises[exercise]
            raw_scores = self.measure_rep(payload, rep)
            if raw_scores is None:
                return {**result, "reason": "insufficient_tracking"}
            if checks is not None:
                raw_scores = {name: value for name, value in raw_scores.items() if name in checks}
            scores = {name: round(min(1., max(0., value - offsets.get(name, 0.))), 6)
                      for name, value in raw_scores.items()}
            index = rep["rep_index"]
            accommodated = [name for name, until in state["until"].items() if index <= until
                            and not (exercise == "side_leg_raise" and name == "too_low")]
            def limit(name):
                return thresholds.get(name, self.config.thresholds.get(name, self.config.threshold))
            eligible = {name: score for name, score in scores.items()
                        if score > limit(name) and name not in accommodated}
            suppressed = [name for name in accommodated if scores.get(name, 0) > limit(name)]
            selected = max(eligible, key=eligible.get) if eligible else None
            result.update(scores=scores, raw_scores=raw_scores, baseline_scores=offsets,
                          baseline_reps_used=3 if offsets else 0, selected=selected, accommodated=accommodated,
                          accepted_with_accommodation=bool(suppressed) and not eligible,
                          reason="below_threshold" if not selected else "selected")
            if selected:
                result.update(status="generated", summary=self.choose(responses[selected]))
                # Range below the leg-height requirement must not start counting
                # merely because the same low lift was repeated three times.
                if not (exercise == "side_leg_raise" and selected == "too_low"):
                    failures = state["failures"].get(selected, 0) + 1
                    state["failures"][selected] = failures
                    if failures >= self.config.failed_attempts:
                        state["until"][selected] = index + self.config.accommodation_reps
                        state["failures"][selected] = 0
                        result["accommodation_starts_next_rep"] = selected
            state["results"][rep_id] = result
            # Bound retained retry results even for unusually long sessions.
            if len(state["results"]) > 256:
                del state["results"][next(iter(state["results"]))]
            return result
