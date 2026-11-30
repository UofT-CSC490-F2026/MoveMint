"""REHAB24 RGB recordings and dataset-supplied repetition annotations."""

from collections import defaultdict
import csv
import hashlib
import importlib.metadata
import json
import logging
from pathlib import Path
import re

from .youtube_pose import YouTubePoseMapper, decode_video, pose_detector
from ..shared.dataset_mapper import ClinicalDatasetMapper


EXERCISES = {1: "shoulder_abduction", 4: "side_leg_raise"}
VIDEO = re.compile(r"videos/Ex([14])/(C?PM_\d+)-Camera(17|18)-30fps\.mp4", re.IGNORECASE)
ORIENTATIONS = {"front": "front", "half-profile": "oblique", "profile": "side", "side": "side"}
LOGGER = logging.getLogger("movemint.rehab24")


def selected_video(path):
    """Only original 30 FPS Ex1/Ex4 videos; transposed files never match."""
    return VIDEO.fullmatch(str(path))


def load_annotations(path):
    by_video = defaultdict(list)
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        required = {"video_id", "repetition_number", "exercise_id", "person_id", "first_frame",
                    "last_frame", "cam17_orientation", "correctness"}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("Segmentation.csv is missing required columns")
        for row in reader:
            exercise = int(row["exercise_id"])
            if exercise not in EXERCISES:
                continue
            for name in ("repetition_number", "exercise_id", "person_id", "first_frame", "last_frame", "correctness"):
                row[name] = int(row[name])
            if (row["correctness"] not in (0, 1) or row["first_frame"] < 1
                    or row["last_frame"] < row["first_frame"] or row["repetition_number"] < 1
                    or row["person_id"] < 1 or row["cam17_orientation"] not in ORIENTATIONS):
                raise ValueError(f"Invalid annotation: {row}")
            by_video[row["video_id"]].append(row)
    for video_id, rows in by_video.items():
        rows.sort(key=lambda r: r["first_frame"])
        if (len({r["repetition_number"] for r in rows}) != len(rows)
                or len({(r["exercise_id"], r["person_id"]) for r in rows}) != 1
                or any(a["last_frame"] >= b["first_frame"] for a, b in zip(rows, rows[1:]))):
            raise ValueError(f"Duplicate, overlapping or inconsistent annotations: {video_id}")
    return dict(by_video)


def inventory(root, paths=None):
    """Validate selected paths against annotations, allowing partial video batches."""
    root = Path(root)
    annotations = load_annotations(root / "Segmentation.csv")
    paths = paths if paths is not None else (p.relative_to(root).as_posix() for p in root.rglob("*.mp4"))
    selected = []
    seen = set()
    for path in sorted(paths):
        match = selected_video(path)
        if not match:
            continue
        exercise, video_id, camera = match.groups()
        # CPM filenames are accepted only when explicitly present in the CSV; never guess an ID alias.
        rows = annotations.get(video_id)
        if not rows or rows[0]["exercise_id"] != int(exercise):
            raise ValueError(f"Video has no matching Ex{exercise} annotations: {path}")
        identity = (video_id, camera)
        if identity in seen:
            raise ValueError(f"Duplicate recording: {identity}")
        seen.add(identity)
        views = {ORIENTATIONS[r["cam17_orientation"]] for r in rows}
        view = views.pop() if len(views) == 1 else None
        if camera == "18":
            view = {"front": "side", "side": "front", "oblique": "oblique", None: None}[view]
        selected.append({"path": path, "video_id": video_id, "camera": camera,
                         "recording_id": f"rehab24:{video_id}:camera{camera}",
                         "exercise_id": EXERCISES[int(exercise)],
                         "participant_id": f"rehab24:{rows[0]['person_id']}",
                         "camera_view": view, "annotations": rows})
    if not selected:
        raise ValueError("No annotated non-transposed Ex1/Ex4 videos found")
    return selected


def validate_video_timeline(source, decoder, root):
    """Decode without inference so bad input fails before any expensive pose extraction."""
    count, previous = 0, -1
    for index, timestamp, duration, _ in decoder(Path(root) / source["path"]):
        if index != count or timestamp <= previous or duration < 1:
            raise ValueError("Decoder must preserve consecutive indices and increasing timestamps")
        if abs(timestamp - round(index * 1000 / 30)) > 2:
            raise ValueError("Video does not match the annotated 30 FPS timeline")
        count, previous = count + 1, timestamp
    # CSV numbers frames from 1 and includes both endpoints. Canonical end is last_frame.
    if not count or any(a["last_frame"] > count for a in source["annotations"]):
        raise ValueError(f"Empty video or annotations exceed decoded video: {source['path']} ({count} decoded frames)")
    return count


class REHAB24Mapper(ClinicalDatasetMapper):
    dataset_name = "rehab24"
    _detect_frame = YouTubePoseMapper._detect_frame

    def __init__(self, root, model_path, *, source_uri=None, decoder=decode_video, detector_factory=pose_detector):
        super().__init__()
        self.root, self.model_path = Path(root), Path(model_path)
        self.sources = inventory(root)
        self.source_uri = source_uri
        self.decoder, self.detector_factory = decoder, detector_factory
        self._frames, self._durations = {}, {}

    def map_recordings(self):
        self._frames.clear()
        counts = {source["recording_id"]: validate_video_timeline(source, self.decoder, self.root)
                  for source in self.sources}
        LOGGER.info("Preflight passed for %d videos (%d frames)", len(counts), sum(counts.values()))
        for source in self.sources:
            rid = source["recording_id"]
            LOGGER.info("Extracting %s (%d annotated reps)", source["path"], len(source["annotations"]))
            rows = []
            duration = 0
            with self.detector_factory(self.model_path) as detect:
                for index, timestamp, frame_duration, rgb in self.decoder(self.root / source["path"]):
                    if index != len(rows) or (rows and timestamp <= rows[-1]["timestamp_ms"]):
                        raise ValueError("Decoder must preserve consecutive indices and increasing timestamps")
                    # Annotations index the published 30 FPS stream, not a resampled video.
                    if abs(timestamp - round(index * 1000 / 30)) > 2:
                        raise ValueError("Video does not match the annotated 30 FPS timeline")
                    rows.append(self._detect_frame(detect, rgb() if callable(rgb) else rgb,
                                                   timestamp, {"start_ms": 0}, rid, index))
                    duration = timestamp + frame_duration
            if len(rows) != counts[rid]:
                raise ValueError(f"Decoded frame count changed after preflight: {source['path']}")
            self._frames[rid], self._durations[rid] = rows, duration
            LOGGER.info("%s: %d/%d frames with an unambiguous pose", rid,
                        sum(row["pose_detected"] for row in rows), len(rows))
            yield {k: source[k] for k in ("recording_id", "exercise_id", "participant_id", "camera_view")} | {
                "source_dataset": self.dataset_name, "frame_count": len(rows), "duration_ms": duration,
                "video_uri": (self.source_uri.rstrip("/") + "/" + source["path"] if self.source_uri
                              else (self.root / source["path"]).resolve().as_uri())}

    def map_pose_frames(self, recordings):
        for recording in recordings:
            yield from self._frames[recording["recording_id"]]

    def map_rep_annotations(self, recordings):
        for source in self.sources:
            rid = source["recording_id"]
            frames = self._frames[rid]
            for index, rep in enumerate(source["annotations"]):
                first, end = rep["first_frame"] - 1, rep["last_frame"]
                yield {"recording_id": rid, "rep_index": index, "correct": bool(rep["correctness"]),
                       "start_frame": first, "end_frame": end, "start_ms": frames[first]["timestamp_ms"],
                       "end_ms": frames[end]["timestamp_ms"] if end < len(frames) else self._durations[rid],
                       "label_source": "dataset", "reviewed": None}

    def parquet_metadata(self):
        version = importlib.metadata.version("mediapipe")
        digest = hashlib.sha256(self.model_path.read_bytes()).hexdigest()
        return {"source_dataset": self.dataset_name, "sensor": "mediapipe_pose",
                "pose_model_version": f"mediapipe_{version}|model_{digest[:8]}", "model_sha256": digest,
                "landmark_mapping": "MediaPipe 33 (identity)", "world_unit": "m",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "coordinate_transform": "MediaPipe world axes; no body rotation or size scaling",
                "timestamp_source": "source_pts", "segmentation": "dataset_segmented",
                "annotation_frame_convention": "one-based inclusive source endpoints; canonical [first_frame-1, last_frame)",
                "annotation_fps": "30", "annotation_sha256": hashlib.sha256((self.root / "Segmentation.csv").read_bytes()).hexdigest(),
                "source_annotations": json.dumps(self.sources, sort_keys=True),
                "person_selection": "accept exactly one detected pose; reject zero/multiple; identity not verified",
                "decoder_version": importlib.metadata.version("av"), "mediapipe_version": version}
