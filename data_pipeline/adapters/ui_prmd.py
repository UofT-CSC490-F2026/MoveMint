"""UI-PRMD Kinect exercise adapter."""

import math
import posixpath
import re

import pyarrow.fs as fs

from ..shared.coordinates import (
    UI_PRMD_TO_MEDIAPIPE, hip_midpoint, kinect_to_mediapipe_axes, normalize_world_landmarks,
    ui_prmd_world_positions,
)
from ..shared.dataset_mapper import ClinicalDatasetMapper, resolve_filesystem


EXERCISE_MOVEMENTS = {"sit_to_stand": "m05", "standing_straight_leg_raise": "m06",
                      "shoulder_abduction": "m07"}


class UIPRMDMapper(ClinicalDatasetMapper):
    """Map selected UI-PRMD Kinect m05, m06 or m07 into canonical Parquet tables.

    Accepts the extraction root or a Kinect directory, local or on S3. Only
    Positions files below Kinect are read; Vicon and other exercises are ignored.
    Full and segmented recordings are alternatives: select one with segmented.
    The supplied local export has centimetre-sized bones despite the paper's
    millimetre description; source_unit is explicit and recorded in metadata.
    """

    def __init__(self, source_dir, *, filesystem=None, source_unit="cm",
                 sample_rate_hz=30, segmented=False, exercise_id="sit_to_stand",
                 exercise_ids=None):
        if exercise_id not in EXERCISE_MOVEMENTS:
            raise ValueError(f"exercise_id must be one of {sorted(EXERCISE_MOVEMENTS)}")
        self.movement = EXERCISE_MOVEMENTS[exercise_id]
        self.exercise_id = exercise_id
        super().__init__(exercise_ids=exercise_ids)
        self._filename = re.compile(
            rf"{self.movement}_(s\d{{2}})(?:_(e\d{{2}}))?_positions(_inc)?\.txt", re.I)
        if source_unit not in ("m", "cm", "mm"):
            raise ValueError("source_unit must be m, cm, or mm")
        if not math.isfinite(sample_rate_hz) or not 0 < sample_rate_hz <= 1000:
            raise ValueError("sample_rate_hz must be finite and in (0, 1000]")
        self.filesystem, self.source_dir = resolve_filesystem(source_dir, filesystem)
        self.source_unit = source_unit
        self.sample_rate_hz = sample_rate_hz
        self.segmented = segmented
        self._sources = {}

    def _time(self, frame):
        return round(frame * 1000 / self.sample_rate_hz)

    @property
    def dataset_name(self):
        return "ui_prmd" if self.movement == "m05" else f"ui_prmd_{self.exercise_id}"

    def _read_joints(self, path):
        with self.filesystem.open_input_stream(path) as stream:
            lines = stream.read().decode("utf-8-sig").splitlines()
        frames = []
        for line_number, line in enumerate(lines, 1):
            if not line.strip():
                raise ValueError(f"{path}:{line_number}: blank frame")
            try:
                values = [float(value) for value in line.replace(",", " ").split()]
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: nonnumeric joint data") from exc
            if len(values) != 66:
                raise ValueError(f"{path}:{line_number}: expected 66 values, got {len(values)}")
            frames.append([tuple(values[i:i + 3]) for i in range(0, 66, 3)])
        if not frames:
            raise ValueError(f"Empty recording: {path}")
        return frames

    def map_recordings(self):
        self._sources = {}
        infos = self.filesystem.get_file_info(fs.FileSelector(self.source_dir, recursive=True))
        for info in sorted(infos, key=lambda item: item.path):
            path = info.path.replace("\\", "/")
            parts = path.split("/")
            if info.type != fs.FileType.File or [part.lower() for part in parts[-3:-1]] != ["kinect", "positions"]:
                continue
            match = self._filename.fullmatch(parts[-1])
            if match is None:
                continue
            subject, episode, incorrect = match.groups()
            if bool(episode) != self.segmented:
                continue
            stem = parts[-1][:-4].replace("_positions", "").lower()
            recording_id = f"ui-prmd:kinect:{stem}"
            if recording_id in self._sources:
                raise ValueError(f"Duplicate UI-PRMD recording: {recording_id}")
            angle_path = posixpath.join(posixpath.dirname(posixpath.dirname(path)),
                                       "Angles", parts[-1].replace("_positions", "_angles"))
            positions = self._read_joints(path)
            angles = self._read_joints(angle_path)
            if len(positions) != len(angles):
                raise ValueError(f"Position/angle frame counts differ: {path}")
            self._sources[recording_id] = (positions, angles, episode, bool(incorrect))
            yield {"recording_id": recording_id, "exercise_id": self.exercise_id,
                   "participant_id": f"ui-prmd:{subject.lower()}", "source_dataset": self.dataset_name,
                   "video_uri": None, "frame_count": len(positions),
                   "duration_ms": self._time(len(positions)),
                   "camera_view": "front"}  # Kinect faced the subject (hip-line yaw 0-11 degrees)
        if not self._sources:
            raise ValueError(f"No matching {self.movement} Kinect Positions recordings found")

    def map_pose_frames(self, recordings):
        for recording in recordings:
            positions, angles, _, _ = self._sources[recording["recording_id"]]
            for index, (offsets, rotations) in enumerate(zip(positions, angles)):
                points = kinect_to_mediapipe_axes(
                    ui_prmd_world_positions(offsets, rotations),
                    joint_map=UI_PRMD_TO_MEDIAPIPE, source_unit=self.source_unit,
                    axis_signs=(1, -1, -1))
                world = normalize_world_landmarks(points)
                yield {"recording_id": recording["recording_id"], "frame_index": index,
                       "timestamp_ms": self._time(index), "pose_detected": world is not None,
                       "image_landmarks": None, "world_landmarks": world,
                       "hip_world_offset": hip_midpoint(points) if world is not None else None}

    def map_rep_annotations(self, recordings):
        # Whole recordings have no supplied repetition boundaries.
        # Segmented episodes each have one labeled repetition in their own frame space.
        for recording in recordings:
            _, _, episode, incorrect = self._sources[recording["recording_id"]]
            if episode is not None:
                yield {"recording_id": recording["recording_id"], "correct": not incorrect,
                       "rep_index": 0, "start_frame": 0, "end_frame": recording["frame_count"],
                       "start_ms": 0, "end_ms": recording["duration_ms"],
                       "label_source": "dataset", "reviewed": None}

    def parquet_metadata(self):
        return {"source_dataset": self.dataset_name, "sensor": "kinect_brekel",
                "movement": self.movement, "exercise_id": self.exercise_id,
                "pose_model_version": "kinect_brekel|ui_prmd22_to_mp12|fk_v1",
                "timestamp_source": "derived_fixed_rate", "nominal_fps": f"{self.sample_rate_hz:g}",
                "segmentation": "dataset_segmented" if self.segmented else "none",
                "source_position_unit": self.source_unit, "world_unit": "m",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "coordinate_transform": "Brekel XYZ -> (X,-Y,-Z); no body rotation or scaling",
                "kinematics": "parent-world @ local; R=Rz(z)@Rx(x)@Ry(y) (BVH ZXY); XYZ degree columns",
                "landmark_mapping": "UI-PRMD 22 -> MediaPipe 12 measured limb joints",
                "timestamp_provenance": f"derived from {self.sample_rate_hz:g} Hz; round(frame*1000/hz)",
                "repetition_provenance": "one per segmented file" if self.segmented else "boundaries unavailable"}
