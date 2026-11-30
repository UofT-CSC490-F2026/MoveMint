"""Map landmark sessions posted by the React frontend to canonical pose tables.

The browser runs MediaPipe Tasks (tasks-vision) and sends landmarks only, no
video. Each payload is one session = one recording. Silver keeps every received
frame in time order, hip-centres world landmarks and never smooths, interpolates
or guesses reps; calibration and segmentation happen in the frontend gold step.
Sessions are unlabeled, so rep_annotations is empty and segmentation is none.
"""

from datetime import datetime, timezone
import hashlib
import json
import math
import re

from ..shared.coordinates import normalize_world_landmarks
from ..shared.dataset_mapper import ClinicalDatasetMapper
from ..shared.schema import CAMERA_VIEWS, EXERCISE_IDS
from ..shared.gold_schema import EXERCISE_ALIASES


def analysis_payload(payload):
    """Resolve app IDs for analysis without changing plan/session persistence IDs."""
    exercise_id = payload.get("exercise_id")
    return {**payload, "exercise_id": EXERCISE_ALIASES.get(exercise_id, exercise_id)} if exercise_id else dict(payload)


PAYLOAD_VERSION = "1"
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
LANDMARK_FIELDS = ("x", "y", "z", "visibility", "presence")
REQUIRED_KEYS = ("payload_version", "session_id", "participant_id", "exercise_id", "captured_at",
                 "client", "frames")


def _fail(path, message):
    raise ValueError(f"{path}: {message}")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def parse_captured_at(value, path="payload.captured_at"):
    """Timezone-aware ISO 8601 capture time, converted to UTC."""
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        _fail(path, "expected an ISO 8601 timestamp with a timezone, e.g. 2026-10-23T14:00:00Z")
    return parsed.astimezone(timezone.utc)


def _validate_landmarks(value, path):
    """33 [x, y, z, visibility, presence] rows; null coordinates are cleaned later, not rejected."""
    if value is None:
        return
    if not isinstance(value, list) or len(value) != 33:
        _fail(path, "expected null or 33 landmarks")
    for index, point in enumerate(value):
        if not isinstance(point, list) or len(point) != 5:
            _fail(f"{path}[{index}]", "expected [x, y, z, visibility, presence]")
        for name, number in zip(LANDMARK_FIELDS, point):
            if number is not None and not _number(number):
                _fail(f"{path}[{index}].{name}", "expected a finite number or null")
            if name in ("visibility", "presence") and number is not None and not 0 <= number <= 1:
                _fail(f"{path}[{index}].{name}", "must be between 0 and 1")


def validate_payload(payload, path="payload"):
    """Check the frontend contract (payload_version 1); raise ValueError on the first problem."""
    if not isinstance(payload, dict):
        _fail(path, "expected a JSON object")
    missing = [key for key in REQUIRED_KEYS if key not in payload]
    if missing:
        _fail(path, f"missing keys {missing}")
    if payload["payload_version"] != PAYLOAD_VERSION:
        _fail(f"{path}.payload_version", f"unsupported version {payload['payload_version']!r}")
    for key in ("session_id", "participant_id"):
        if not isinstance(payload[key], str) or not ID_PATTERN.fullmatch(payload[key]):
            _fail(f"{path}.{key}", "expected 1-64 letters, digits, '_', '.' or '-' (pseudonymous, no PII)")
    if EXERCISE_ALIASES.get(payload["exercise_id"], payload["exercise_id"]) not in EXERCISE_IDS:
        _fail(f"{path}.exercise_id", f"must be one of {sorted(EXERCISE_IDS)}")
    parse_captured_at(payload["captured_at"], f"{path}.captured_at")
    if payload.get("side") not in (None, "left", "right"):
        _fail(f"{path}.side", "must be left, right or null")
    if payload.get("camera_view") is not None and payload["camera_view"] not in CAMERA_VIEWS:
        _fail(f"{path}.camera_view", f"must be one of {sorted(CAMERA_VIEWS)} or null")
    client = payload["client"]
    if not isinstance(client, dict):
        _fail(f"{path}.client", "expected an object")
    for key in ("tasks_vision_version", "model"):
        if not isinstance(client.get(key), str) or not client[key].strip():
            _fail(f"{path}.client.{key}", "required nonempty string")
    frames = payload["frames"]
    if not isinstance(frames, list) or not frames:
        _fail(f"{path}.frames", "expected a nonempty list")
    for index, frame in enumerate(frames):
        frame_path = f"{path}.frames[{index}]"
        if not isinstance(frame, dict):
            _fail(frame_path, "expected an object")
        if not _number(frame.get("t_ms")) or frame["t_ms"] < 0:
            _fail(f"{frame_path}.t_ms", "expected a finite number >= 0")
        n_poses = frame.get("n_poses")
        if isinstance(n_poses, bool) or not isinstance(n_poses, int) or n_poses < 0:
            _fail(f"{frame_path}.n_poses", "expected an integer >= 0")
        _validate_landmarks(frame.get("image"), f"{frame_path}.image")
        _validate_landmarks(frame.get("world"), f"{frame_path}.world")
    calibration = payload.get("calibration")
    if calibration is not None:
        if (not isinstance(calibration, dict) or not _number(calibration.get("start_ms"))
                or not _number(calibration.get("end_ms"))
                or not 0 <= calibration["start_ms"] < calibration["end_ms"]):
            _fail(f"{path}.calibration", "expected null or {start_ms, end_ms} with 0 <= start_ms < end_ms")
        if calibration["start_ms"] > max(frame["t_ms"] for frame in frames):
            _fail(f"{path}.calibration", "starts after the last frame")


def _landmark_rows(points):
    """Landmark dicts, or None when any coordinate is missing (JSON null for NaN)."""
    if points is None or any(value is None for point in points for value in point[:3]):
        return None
    return [{"joint_id": index, "x": float(x), "y": float(y), "z": float(z),
             "visibility": None if visibility is None else float(visibility),
             "presence": None if presence is None else float(presence)}
            for index, (x, y, z, visibility, presence) in enumerate(points)]


def clean_frames(recording_id, frames):
    """Time-ordered PoseFrame rows plus cleaning counts.

    Frames are sorted by t_ms and rounded to ms; duplicate or non-increasing
    timestamps are dropped (browsers can repeat a video frame). Only exactly one
    pose with complete world landmarks counts as detected, as in the YouTube adapter.
    """
    rows, stats = [], {"frames_received": len(frames), "frames_dropped_duplicate_time": 0,
                       "frames_multi_or_no_pose": 0, "frames_incomplete_landmarks": 0}
    previous = -1
    for frame in sorted(frames, key=lambda frame: frame["t_ms"]):
        timestamp = int(round(frame["t_ms"]))
        if timestamp <= previous:
            stats["frames_dropped_duplicate_time"] += 1
            continue
        previous = timestamp
        image = world = None
        if frame["n_poses"] != 1:
            stats["frames_multi_or_no_pose"] += 1
        else:
            world = _landmark_rows(frame.get("world"))
            world = None if world is None else normalize_world_landmarks(world)
            image = _landmark_rows(frame.get("image")) if world is not None else None
            if world is None:
                stats["frames_incomplete_landmarks"] += 1
        rows.append({"recording_id": recording_id, "frame_index": len(rows), "timestamp_ms": timestamp,
                     "pose_detected": world is not None, "image_landmarks": image,
                     "world_landmarks": world, "hip_world_offset": None})
    return rows, stats


def recording_id_for(payload):
    """Dataset-qualified ID that sorts by participant, then capture time (baseline order)."""
    captured = parse_captured_at(payload["captured_at"]).strftime("%Y%m%dT%H%M%SZ")
    return f"frontend:{payload['participant_id']}:{captured}:{payload['session_id']}"


def payload_sha256(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class FrontendSessionMapper(ClinicalDatasetMapper):
    """One recording per posted session. All payloads in a run share one pose model version."""

    dataset_name = "frontend"

    def __init__(self, payloads):
        super().__init__()
        self.payloads = list(payloads)
        if not self.payloads:
            raise ValueError("No frontend sessions to map")
        sessions, versions = set(), set()
        for index, payload in enumerate(self.payloads):
            validate_payload(payload, f"payload[{index}]")
            if payload["session_id"] in sessions:
                raise ValueError(f"payload[{index}].session_id: duplicate {payload['session_id']!r}")
            sessions.add(payload["session_id"])
            versions.add(self._pose_model_version(payload))
        if len(versions) != 1:
            raise ValueError(f"Sessions mix pose model versions {sorted(versions)}; ingest them in separate runs")
        self.pose_model_version = versions.pop()
        self._frames = {}
        self._sources = {}

    @staticmethod
    def _pose_model_version(payload):
        client = payload["client"]
        return f"tasks_vision_{client['tasks_vision_version']}|{client['model']}"

    def map_recordings(self):
        self._frames.clear()
        self._sources.clear()
        for payload in sorted(self.payloads, key=recording_id_for):
            recording_id = recording_id_for(payload)
            if recording_id in self._frames:
                raise ValueError(f"{recording_id}: duplicate recording")
            frames, stats = clean_frames(recording_id, payload["frames"])
            intervals = [b["timestamp_ms"] - a["timestamp_ms"] for a, b in zip(frames, frames[1:])]
            last_frame_ms = sorted(intervals)[len(intervals) // 2] if intervals else 1
            self._frames[recording_id] = frames
            calibration = payload.get("calibration")
            self._sources[recording_id] = {
                "session_id": payload["session_id"],
                "captured_at": parse_captured_at(payload["captured_at"]).isoformat(),
                "calibration": None if calibration is None else {
                    "start_ms": int(round(calibration["start_ms"])), "end_ms": int(round(calibration["end_ms"]))},
                "client": payload["client"],
                "side": payload.get("side"),
                "payload_sha256": payload_sha256(payload),
                **stats,
            }
            yield {"recording_id": recording_id, "exercise_id": analysis_payload(payload)["exercise_id"],
                   "participant_id": f"frontend:{payload['participant_id']}",
                   "source_dataset": self.dataset_name, "video_uri": None,
                   "frame_count": len(frames), "duration_ms": frames[-1]["timestamp_ms"] + last_frame_ms,
                   "camera_view": payload.get("camera_view")}

    def map_pose_frames(self, recordings):
        for recording in recordings:
            yield from self._frames[recording["recording_id"]]

    def map_rep_annotations(self, recordings):
        return []

    def parquet_metadata(self):
        return {"source_dataset": self.dataset_name, "sensor": "mediapipe_pose_web",
                "pose_model_version": self.pose_model_version,
                "landmark_mapping": "MediaPipe 33 (identity)",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "world_unit": "m",
                "coordinate_transform": "MediaPipe world axes; no tilt correction, rotation or size scaling in silver",
                "timestamp_source": "source_pts",
                "timestamp_provenance": "browser video-frame time (requestVideoFrameCallback mediaTime) "
                                        "relative to session start; rounded to ms; duplicates dropped",
                "segmentation": "none",
                "session_sources": json.dumps(self._sources, sort_keys=True),
                "person_selection": "accept exactly one detected pose; reject zero/multiple; identity not verified"}
