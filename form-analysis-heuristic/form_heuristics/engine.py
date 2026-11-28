"""Extensible exercise registry with bounded, session-local mobility adaptation."""

from collections import OrderedDict
from dataclasses import dataclass, field
import os
import random
from threading import Lock
from time import monotonic

from . import sit_to_stand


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
        self.exercises = {"sit_to_stand": (sit_to_stand.measure, sit_to_stand.RESPONSES)}
        self.sessions = OrderedDict()
        self.lock = Lock()

    def register(self, exercise_id, measure, responses):
        """measure(rep_frames, calibration_frames, camera_view) returns scores in [0,1]."""
        self.exercises[exercise_id] = (measure, responses)

    def evaluate(self, payload, rep):
        assessment = rep.get("assessment", {})
        result = {"status": "local", "source": "heuristic", "summary": "", "scores": {},
                  "selected": None, "accommodated": [], "model": None}
        if assessment.get("status") != "assessed" or assessment.get("predicted_correct") is not False:
            return {**result, "reason": "classifier_not_incorrect"}
        exercise = payload["exercise_id"]
        if exercise not in self.exercises:
            return {**result, "reason": "unsupported_exercise"}
        key = (payload["participant_id"], payload["session_id"], exercise)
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
            rep_id = (rep["rep_index"], rep["start_ms"], rep["end_ms"])
            if rep_id in state["results"]:
                return state["results"][rep_id]
            calibration = payload.get("calibration") or {}
            frames = [f for f in payload["frames"] if rep["start_ms"] <= f["t_ms"] <= rep["end_ms"]]
            standing = [f for f in payload["frames"] if calibration.get("start_ms", 0) <= f["t_ms"] < calibration.get("end_ms", 0)]
            measure, responses = self.exercises[exercise]
            scores = measure(frames, standing, payload.get("camera_view"))
            if scores is None:
                return {**result, "reason": "insufficient_tracking"}
            index = rep["rep_index"]
            accommodated = [name for name, until in state["until"].items() if index <= until]
            eligible = {name: score for name, score in scores.items()
                        if score > self.config.thresholds.get(name, self.config.threshold) and name not in accommodated}
            suppressed = [name for name in accommodated if scores.get(name, 0) >
                          self.config.thresholds.get(name, self.config.threshold)]
            selected = max(eligible, key=eligible.get) if eligible else None
            result.update(scores=scores, selected=selected, accommodated=accommodated,
                          accepted_with_accommodation=bool(suppressed) and not eligible,
                          reason="below_threshold" if not selected else "selected")
            if selected:
                result.update(status="generated", summary=self.choose(responses[selected]))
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
