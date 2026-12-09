"""Build a JSON session summary for API and demo consumers."""
import json
from pathlib import Path
import pyarrow.parquet as pq

REP_COLUMNS = ("rep_index", "start_ms", "end_ms", "rep_duration_ms", "start_posture", "rise_duration_ms",
               "knee_angle_min_deg", "knee_angle_max_deg", "knee_rom_deg", "hip_rom_deg",
               "trunk_lean_max_deg", "pelvis_rise_m", "knee_asymmetry_max_deg", "signal_leg",
               "detection_rate", "is_usable", "exclusion_reason", "knee_rom_ratio_to_baseline",
               "trunk_lean_delta_deg", "rep_duration_ratio_to_baseline")
# Arm and leg raise measurements (shared/arm_features.py, shared/leg_features.py), shown in the clinician's
# baseline review. Null for sit-to-stand, so a rep carries them only when they were measured.
EXERCISE_COLUMNS = ("arm_peak_elevation_deg", "arm_elbow_min_deg", "arm_plane_deg", "arm_shoulder_hike_norm",
                    "arm_trunk_side_lean_deg", "leg_peak_abduction_deg", "leg_knee_min_deg", "leg_forward_deg",
                    "leg_hip_hike_norm", "leg_trunk_side_lean_deg", "moving_side")


def _rounded(value):
    return round(value, 3) if isinstance(value, float) else value


def summarize(payload, landed, silver_run, gold_paths, timings, *, analysis=None,
              joint_flag_threshold=0.5, llm=True, sources_override=None, reference_sessions=None,
              heuristic_baseline=None):
    """Plain-JSON view of what each stage produced for one session."""
    silver_dir = Path(silver_run) / "frontend"
    metadata = pq.read_schema(silver_dir / "recordings.parquet").metadata
    sources = sources_override if sources_override is not None else json.loads(metadata[b"session_sources"])
    recording_id = next(rid for rid, source in sources.items() if source["session_id"] == payload["session_id"])
    source = sources[recording_id]
    recording = next(row for row in pq.read_table(silver_dir / "recordings.parquet").to_pylist()
                     if row["recording_id"] == recording_id)
    frames = pq.read_table(silver_dir / "pose_frames.parquet", columns=["timestamp_ms", "pose_detected"],
                           filters=[("recording_id", "=", recording_id)])
    times = frames["timestamp_ms"].to_pylist()
    detected = sum(frames["pose_detected"].to_pylist())
    intervals = sorted(b - a for a, b in zip(times, times[1:]))
    median_interval = intervals[len(intervals) // 2] if intervals else None
    calibration = next(row for row in pq.read_table(gold_paths["session_calibrations"]).to_pylist()
                       if row["recording_id"] == recording_id)
    reps = [row for row in pq.read_table(gold_paths["session_rep_features"]).to_pylist()
            if row["recording_id"] == recording_id]
    baselines = [row for row in pq.read_table(gold_paths["rep_baselines"]).to_pylist()
                 if row["participant_id"] == recording["participant_id"]]
    summary = {
        "session_id": payload["session_id"],
        "recording_id": recording["recording_id"],
        "participant_id": recording["participant_id"],
        "camera_view": recording.get("camera_view"),
        "timings_s": timings,
        "silver": {
            "frames_received": source["frames_received"],
            "frames_kept": recording["frame_count"],
            "frames_detected": detected,
            "detection_rate": round(detected / recording["frame_count"], 3) if recording["frame_count"] else 0,
            "frames_dropped_duplicate_time": source["frames_dropped_duplicate_time"],
            "frames_multi_or_no_pose": source["frames_multi_or_no_pose"],
            "frames_incomplete_landmarks": source["frames_incomplete_landmarks"],
            "duration_ms": recording["duration_ms"],
            "median_fps": round(1000 / median_interval, 1) if median_interval else None,
            "max_frame_gap_ms": intervals[-1] if intervals else None,
            "pose_model_version": metadata[b"pose_model_version"].decode(),
        },
        "calibration": {key: _rounded(value) for key, value in calibration.items()
                        if key not in ("rotation", "gold_run_id", "recording_id", "participant_id")},
        "reps": [{**{key: _rounded(rep[key]) for key in REP_COLUMNS},
                  **{key: _rounded(rep[key]) for key in EXERCISE_COLUMNS if rep.get(key) is not None}}
                 for rep in reps],
        "baseline": {key: _rounded(value) for key, value in baselines[0].items()} if baselines else None,
        "sessions_in_run": len(sources),
        "paths": {"landed": landed, "silver_run": str(silver_run), **gold_paths},
    }
    if analysis is not None:
        demo_references = []
        if payload.get("demo_self_baseline") is True:
            from form_analysis.references import reference_eligible
            demo_references = sorted((rep for rep in reps if reference_eligible(rep)),
                                     key=lambda rep: rep["start_ms"])[:3]
            reference_sessions = [payload["session_id"]]
            engine = getattr(analysis, "heuristics", None)
            if engine is not None and len(demo_references) == 3:
                from data_pipeline.adapters.frontend import analysis_payload
                heuristic_baseline = engine.baseline_profile([(analysis_payload(payload), rep) for rep in demo_references])
        analysis.assess(summary, gold_paths, sources, joint_flag_threshold=joint_flag_threshold, llm=llm,
                        reference_sessions=reference_sessions)
        if payload.get("demo_self_baseline") is True:
            reference_indices = {rep["rep_index"] for rep in demo_references}
            for rep in summary["reps"]:
                if rep["rep_index"] in reference_indices:
                    rep["assessment"] = {"status": "calibration_reference",
                                         "message": "Learning your movement baseline."}
                elif len(demo_references) < 3:
                    rep["assessment"] = {"status": "awaiting_reference",
                                         "message": "Complete three well-tracked repetitions to set your baseline."}
            summary["form_analysis"].update(demo_self_baseline=True, reference_reps_used=len(demo_references))
        if hasattr(analysis, "attach_heuristic_feedback"):
            if heuristic_baseline is not None:
                analysis.attach_heuristic_feedback(summary, payload, baseline=heuristic_baseline)
            else:
                analysis.attach_heuristic_feedback(summary, payload)
    else:
        summary["form_analysis"] = {"status": "unavailable", "error": "Form analysis dependencies are unavailable on this backend.",
                                    "reference_reps_required": 3, "reference_reps_used": 0,
                                    "joint_flag_threshold": joint_flag_threshold, "llm_enabled": llm}
        for rep in summary["reps"]:
            rep["assessment"] = {"status": "unavailable", "message": summary["form_analysis"]["error"]}
    return summary
