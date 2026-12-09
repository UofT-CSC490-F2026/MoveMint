"""In-memory live assessment; durable uploads continue through the full pipeline."""

from collections import OrderedDict
from copy import deepcopy
import json
from pathlib import Path
from threading import Lock
from time import monotonic, perf_counter
from uuid import uuid4

from data_pipeline.adapters.frontend import clean_frames, recording_id_for, analysis_payload
from data_pipeline.frontend import recording_rows
from data_pipeline.shared.calibration import calibrate, apply_rotation, reject_implausible
from data_pipeline.shared.features import compute_rep_features
from data_pipeline.shared.movement_features import compute_movement_features
from data_pipeline.shared.rep_screen import aspect_ratio, stays_in_place, NOT_IN_PLACE
from data_pipeline.shared.segmentation import segment_frames, standing_threshold
from data_pipeline.shared.abduction_live import (EXERCISES, abduction_observations,
                                               segment_abduction_observations, segment_exercise, measure_exercise)


class ContextExpired(ValueError):
    pass


class LiveInference:
    """Bounded caches scoped to patient, recording, view, and approved references.

    A token is only a cache hint: the authenticated participant and server-selected
    reference IDs are checked on every request. No raw recording is persisted.
    """

    def __init__(self, processor, *, ttl=1800, limit=128):
        self.processor = processor
        self.contexts = OrderedDict()
        self.references = OrderedDict()
        self.lock = Lock()
        self.ttl, self.limit = ttl, limit

    def _trim(self, cache):
        now = monotonic()
        for key in list(cache):
            if now - cache[key]["touched"] > self.ttl:
                del cache[key]
        while len(cache) > self.limit:
            cache.popitem(last=False)

    def _reference_rows(self, payload, reference_sessions):
        from form_analysis.references import select_references
        payload = analysis_payload(payload)

        key = (payload["participant_id"], payload["exercise_id"], payload.get("camera_view"), tuple(sorted(reference_sessions or ())))
        self._trim(self.references)
        cached = self.references.get(key)
        if cached is not None:
            cached["touched"] = monotonic()
            self.references.move_to_end(key)
            return cached["rows"], cached["sources"]
        rows, sources, recordings = [], {}, {}
        # Only server-selected clinician or verified patient references enter. No scan of
        # unrelated history, no baseline tables rebuilt for changing snapshots.
        root = Path(self.processor.config.landing_uri) / payload["participant_id"]
        for session in reference_sessions or ():
            path = root / (session + ".json")
            if not path.is_file() or path.resolve().parent != root.resolve():
                continue
            approved = analysis_payload(json.loads(path.read_bytes()))
            if approved["participant_id"] != payload["participant_id"] or approved["exercise_id"] != payload["exercise_id"]:
                continue
            recording = recording_id_for(approved)
            frames, _ = clean_frames(recording, approved["frames"])
            source = {"calibration": approved.get("calibration"), "client": approved["client"], "side": approved.get("side"),
                      "captured_at": approved["captured_at"], "session_id": session}
            metadata = {"pose_model_version": "live", "schema_version": "1", "sensor": "mediapipe_pose_web"}
            _, measured = recording_rows(
                {"recording_id": recording, "participant_id": "frontend:" + payload["participant_id"],
                 "exercise_id": approved["exercise_id"], "source_dataset": "frontend",
                 "camera_view": approved.get("camera_view")}, frames, source, metadata, "live")
            sources[recording] = source
            recordings[recording] = approved
            rows.extend(measured)
        selected = select_references(rows, sources, "frontend:" + payload["participant_id"], payload.get("camera_view"), payload["exercise_id"])
        engine = self.processor.analysis.heuristics
        profile = engine.baseline_profile([(recordings[row["recording_id"]], row) for row in selected]) if engine else None
        self.references[key] = {"rows": selected, "sources": sources, "profile": profile, "touched": monotonic()}
        self._trim(self.references)
        return selected, sources

    def heuristic_baseline(self, payload, reference_sessions):
        """Reuse the same bounded, participant/view/reference-scoped cache as live assessment."""
        payload = analysis_payload(payload)
        with self.lock:
            self._reference_rows(payload, reference_sessions)
            key = (payload["participant_id"], payload["exercise_id"], payload.get("camera_view"), tuple(sorted(reference_sessions or ())))
            return deepcopy(self.references[key]["profile"])

    def validate_context(self, payload, reference_sessions):
        payload = analysis_payload(payload)
        token = payload.get("live_context_token")
        if not token:
            return
        if not isinstance(token, str) or len(token) != 32:
            raise ContextExpired("Live context expired; resend calibration")
        key = (payload["participant_id"], payload["session_id"], payload["exercise_id"],
               payload.get("camera_view"), tuple(sorted(reference_sessions or ())), payload.get("side"),
               payload.get("demo_self_baseline") is True)
        with self.lock:
            self._trim(self.contexts)
            state = self.contexts.get(key)
            if state is None or state["token"] != token:
                raise ContextExpired("Live context expired; resend calibration")

    def prepare(self, participant_id, exercise_id, camera_view, reference_sessions):
        with self.lock:
            rows, _ = self._reference_rows({"participant_id": participant_id, "exercise_id": exercise_id,
                                            "camera_view": camera_view}, reference_sessions)
            return len(rows)

    def preview(self, payload, *, reference_sessions):
        payload = analysis_payload(payload)
        demo = payload.get("demo_self_baseline") is True
        started = perf_counter()
        key = (payload["participant_id"], payload["session_id"], payload["exercise_id"],
               payload.get("camera_view"), tuple(sorted(reference_sessions or ())), payload.get("side"), demo)
        # Protect retry/state updates independently of the durable upload lock.
        with self.lock:
            self._trim(self.contexts)
            state = self.contexts.get(key)
            token = payload.get("live_context_token")
            if token and (state is None or token != state["token"]):
                raise ContextExpired("Live context expired; resend calibration")
            recording = recording_id_for(payload)
            clean, _ = clean_frames(recording, payload["frames"])
            clean, _ = reject_implausible(clean)
            if state is None:
                window = payload.get("calibration") or {}
                calibration = calibrate(clean, window.get("start_ms"), window.get("end_ms"))
                raw_calibration = [f for f in payload["frames"]
                                   if window.get("start_ms", 0) <= f["t_ms"] < window.get("end_ms", 0)]
                state = {"token": uuid4().hex, "calibration": calibration, "raw_calibration": raw_calibration,
                         "window": window, "next_index": 0, "last_end": -1, "last_rep": None,
                         "touched": monotonic(), "captured_at": payload["captured_at"], "client": payload["client"]}
                self.contexts[key] = state
            elif payload["captured_at"] != state["captured_at"] or payload["client"] != state["client"]:
                # live_rep_estimate can change; it is not a camera/model setting.
                stable_client = lambda c: {k: v for k, v in c.items() if k != "live_rep_estimate"}
                if payload["captured_at"] != state["captured_at"] or stable_client(payload["client"]) != stable_client(state["client"]):
                    raise ValueError("Live recording metadata changed; start a new recording")
            state["touched"] = monotonic()
            self.contexts.move_to_end(key)
            self._trim(self.contexts)
            calibration = state["calibration"]
            window = state["window"]
            rotated = apply_rotation(clean, calibration["rotation"])
            reference_frames, _ = clean_frames(recording, state["raw_calibration"])
            reference_frames = apply_rotation(reference_frames, calibration["rotation"])
            # Keep a short standing hold after calibration to establish the cycle.
            rotated = [f for f in rotated if f["timestamp_ms"] >= window.get("end_ms", 0)]
            abduction = payload["exercise_id"] in EXERCISES
            if abduction:
                # A transport window is not a new movement: retain smoothing,
                # return and rest history using only compact timestamped angles.
                observations = state.setdefault("abduction_observations", [])
                after = observations[-1]["timestamp_ms"] if observations else -1
                fresh = [f for f in rotated if f["timestamp_ms"] > after]
                if fresh:
                    state.setdefault("movement_frame_offset", fresh[0]["frame_index"])
                for observation in abduction_observations(fresh, payload["exercise_id"], reference_frames):
                    observation["frame_index"] = state["movement_frame_offset"] + len(observations)
                    observations.append(observation)
                segments = segment_abduction_observations(observations, payload["exercise_id"], payload.get("side"))
            else:
                segments = segment_exercise(rotated, payload["exercise_id"],
                                            standing_deg=standing_threshold(calibration.get("knee_stand_ref_deg")),
                                            calibration_frames=reference_frames, side=payload.get("side"))
            if demo:
                references = state.setdefault("demo_references", [])
                sources = {}
                profile = state.get("demo_profile")
            else:
                references, sources = self._reference_rows(payload, reference_sessions)
                reference_key = (payload["participant_id"], payload["exercise_id"], payload.get("camera_view"), tuple(sorted(reference_sessions or ())))
                profile = self.references[reference_key]["profile"]
            sources = {**sources, recording: {"captured_at": payload["captured_at"], "session_id": payload["session_id"]}}
            reps = []
            for segment in segments:
                if segment["end_ms"] <= state["last_end"] + 100:
                    continue
                frames = ([f for f in rotated if segment["start_ms"] <= f["timestamp_ms"] < segment["end_ms"]]
                          if abduction else [f for f in rotated if segment["start_frame"] <= f["frame_index"] < segment["end_frame"]])
                values = measure_exercise(frames, payload["exercise_id"], segment["start_ms"], segment["end_ms"])
                values.update(compute_movement_features(frames, segment["start_ms"], segment["end_ms"]))
                if stays_in_place(frames, aspect=aspect_ratio(payload["client"]), standing_start=values["start_posture"] != "seated") is False:
                    values.update(is_usable=False, exclusion_reason=NOT_IN_PLACE)
                row = {**values, **segment, "recording_id": recording, "participant_id": "frontend:" + payload["participant_id"],
                       "exercise_id": payload["exercise_id"], "camera_view": payload.get("camera_view"),
                       "rep_index": state["next_index"], "calibration_status": calibration["calibration_status"]}
                heuristic_payload = {**payload, "calibration": window,
                                     "frames": state["raw_calibration"] + [f for f in payload["frames"] if f["t_ms"] >= window.get("end_ms", 0)]}
                if demo and len(references) < 3:
                    from form_analysis.references import reference_eligible
                    if reference_eligible(row):
                        references.append(deepcopy(row))
                        # Retain only the three reference movements until their profile is built.
                        # Later requests need their feature rows and profile, not their raw frames.
                        engine = self.processor.analysis.heuristics
                        if engine is not None:
                            reference_payload = {**heuristic_payload, "frames": state["raw_calibration"] + [
                                f for f in payload["frames"] if row["start_ms"] <= f["t_ms"] <= row["end_ms"]]}
                            captures = state.setdefault("demo_captures", [])
                            captures.append((reference_payload, deepcopy(row)))
                            if len(references) == 3:
                                profile = engine.baseline_profile(captures)
                                state["demo_profile"] = profile
                                del state["demo_captures"]
                        assessment = {"status": "calibration_reference", "message": "Learning your movement baseline."}
                    else:
                        assessment = {"status": "awaiting_reference",
                                      "message": "Complete three well-tracked repetitions to set your baseline."}
                else:
                    assessment = self.processor.analysis._assess_rep(row, references, sources, threshold=.5, llm=False,
                                                                   approved_baseline=bool(reference_sessions))
                rep = {**row, "assessment": assessment}
                self.processor.analysis.attach_heuristic_feedback({"reps": [rep]}, heuristic_payload, baseline=profile)
                reps.append(rep)
                state["next_index"] += 1
                state["last_end"] = segment["end_ms"]
                state["last_rep"] = deepcopy(rep)
            new_reps = len(reps)
            if not reps and state["last_rep"] is not None:
                reps = [deepcopy(state["last_rep"])]
            # Start at the previous arrival plateau: enough standing dwell for
            # segmentation, without any prior exercise frames or calibration.
            next_start = max(window.get("end_ms", 0), state["last_end"])
            result = {"session_id": payload["session_id"], "recording_id": recording,
                      "participant_id": "frontend:" + payload["participant_id"], "reps": reps,
                      "form_analysis": {**self.processor.analysis.settings(payload["exercise_id"]), "reference_reps_used": len(references)},
                      "timings_s": {"assessment": round(perf_counter() - started, 6)},
                      "attempt_status": "assessed" if new_reps else "awaiting_completed_rep",
                      "coaching_transport": {"fast": True, "context_token": state["token"], "next_start_ms": next_start}}
            result["form_analysis"].update(heuristic_baseline=profile,
                                           heuristic_baseline_reps=(profile or {}).get("rep_count", 0))
            if demo:
                result["form_analysis"]["demo_self_baseline"] = True
            if self.processor.analysis.heuristic_only or len(references) < 3:
                result["form_analysis"].update(reference_reps_required=0, baseline_used=False,
                                               assessment_basis="heuristic_only" if self.processor.analysis.heuristic_only else "heuristic_without_baseline")
            else:
                result["form_analysis"]["baseline_used"] = True
            if (profile or {}).get("rep_count") == 3:
                result["form_analysis"]["baseline_used"] = True
            return result
