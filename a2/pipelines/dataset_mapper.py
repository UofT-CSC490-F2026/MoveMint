"""Dataset adapter interface for the canonical MoveMint Parquet tables.

Subclass DatasetMapper and implement the three map_* methods. Each yields
Python dictionaries whose field names match schema.py. Use stable, dataset-
qualified recording and participant IDs and convert source units explicitly.
Native skeletons must be converted to the MediaPipe definitions; do not relabel
unrelated joints or fill unavailable landmarks with zeros.

mapper.map() returns validated Arrow tables; mapper.write_parquet(output_dir)
also writes them through a shared local/cloud filesystem abstraction.
UIPRMDMapper is the Kinect sit-to-stand adapter. This implementation
materializes the dataset in memory.

"""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import posixpath
import math
import re
from typing import Any

import pyarrow as pa
import pyarrow.fs as fs
import pyarrow.parquet as pq

if __package__:
    from .coordinates import UI_PRMD_TO_MEDIAPIPE, kinect_world_to_mediapipe, ui_prmd_world_positions
    from .schema import POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA
    from .validation import validate_dataset
else:
    from coordinates import UI_PRMD_TO_MEDIAPIPE, kinect_world_to_mediapipe, ui_prmd_world_positions
    from schema import POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA
    from validation import validate_dataset


Row = Mapping[str, Any]


@dataclass(frozen=True)
class DatasetTables:
    """The three separate tables produced by a successful mapping."""

    recordings: pa.Table
    pose_frames: pa.Table
    rep_annotations: pa.Table


class DatasetMapper(ABC):
    """Shared pipeline; subclasses handle only dataset-specific conversion.

    A mapping covers one complete set of recordings and one pose extraction per
    recording. All original frames must be included, even failed detections.
    Optional exercise_ids checks exercise references against a supplied registry.
    """

    def __init__(self, *, exercise_ids: Iterable[str] | None = None):
        self.exercise_ids = None if exercise_ids is None else frozenset(exercise_ids)

    @abstractmethod
    def map_recordings(self) -> Iterable[Row]:
        """Yield one Recording row per source recording, with original bounds."""
        raise NotImplementedError

    @abstractmethod
    def map_pose_frames(self, recordings: Sequence[Row]) -> Iterable[Row]:
        """Yield PoseFrame rows referencing the supplied recording IDs.

        Preserve zero-based original frame indices and source timestamps in ms.
        Missing detections use pose_detected=False and null landmark lists.
        Each supplied list contains a nonempty subset of the 33 MediaPipe IDs.
        """
        raise NotImplementedError

    @abstractmethod
    def map_rep_annotations(self, recordings: Sequence[Row]) -> Iterable[Row]:
        """Yield labeled repetitions with exclusive end boundaries.

        Return an empty iterable if the source has no repetition annotations.
        Each row must include the boolean correct label required by the schema.
        """
        raise NotImplementedError

    def map(self) -> DatasetTables:
        """Map, validate, and construct all tables before any output is written."""
        recordings = list(self.map_recordings())
        # Tuple prevents adapters from changing the manifest sequence itself.
        manifest = tuple(recordings)
        frames = list(self.map_pose_frames(manifest))
        annotations = list(self.map_rep_annotations(manifest))
        validate_dataset(
            recordings, frames, annotations, exercise_ids=self.exercise_ids
        )
        metadata = {key.encode(): value.encode() for key, value in self.parquet_metadata().items()}
        def with_provenance(schema):
            return schema.with_metadata({**metadata, **schema.metadata})

        tables = DatasetTables(
            recordings=pa.Table.from_pylist(recordings, schema=with_provenance(RECORDING_SCHEMA)),
            pose_frames=pa.Table.from_pylist(frames, schema=with_provenance(POSE_FRAME_SCHEMA)),
            rep_annotations=pa.Table.from_pylist(annotations, schema=with_provenance(REP_ANNOTATION_SCHEMA)),
        )
        for table in (tables.recordings, tables.pose_frames, tables.rep_annotations):
            table.validate(full=True)
        return tables

    def parquet_metadata(self) -> Mapping[str, str]:
        """Adapter-specific coordinate and timing provenance for all tables."""
        return {}

    def write_parquet(
        self,
        output_dir: str | Path,
        *,
        filesystem: fs.FileSystem | None = None,
    ) -> dict[str, str]:
        """Write validated tables to a directory and return their file paths.

        Accepts local paths or URIs (including s3://bucket/key). Alternatively,
        pass a filesystem and its native path. Existing output files
        are refused. Writes across three files are not an atomic transaction;
        use a fresh directory per run and publish only after this returns.
        """
        tables = self.map()
        filesystem, directory = resolve_filesystem(output_dir, filesystem)
        if isinstance(filesystem, fs.LocalFileSystem):
            join = lambda filename: str(Path(directory) / filename)
        else:
            join = lambda filename: posixpath.join(directory, filename)

        outputs = {
            "recordings": (join("recordings.parquet"), tables.recordings),
            "pose_frames": (join("pose_frames.parquet"), tables.pose_frames),
            "rep_annotations": (join("rep_annotations.parquet"), tables.rep_annotations),
        }
        for path, _ in outputs.values():
            if filesystem.get_file_info(path).type != fs.FileType.NotFound:
                raise FileExistsError(f"Output already exists: {path}")
        filesystem.create_dir(directory, recursive=True)
        for path, table in outputs.values():
            pq.write_table(table, path, filesystem=filesystem, compression="zstd")
        return {name: path for name, (path, _) in outputs.items()}


def resolve_filesystem(location, filesystem=None):
    """Use Arrow's common local/S3 storage API for both reads and writes."""
    if filesystem is not None:
        return filesystem, str(location)
    location = str(location)
    if "://" in location:
        return fs.FileSystem.from_uri(location)
    return fs.LocalFileSystem(), str(Path(location))


class UIPRMDMapper(DatasetMapper):
    """Map UI-PRMD Kinect sit-to-stand (m05) into canonical Parquet tables.

    Accepts the extraction root or a Kinect directory, local or on S3. Only
    Positions files below Kinect are read; Vicon and other exercises are ignored.
    Full and segmented recordings are alternatives: select one with segmented.
    The supplied local export has centimetre-sized bones despite the paper's
    millimetre description; source_unit is explicit and recorded in metadata.
    """

    _filename = re.compile(r"m05_(s\d{2})(?:_(e\d{2}))?_positions(_inc)?\.txt", re.I)

    def __init__(self, source_dir, *, filesystem=None, source_unit="cm",
                 sample_rate_hz=30, segmented=False, exercise_id="sit-to-stand",
                 exercise_ids=None):
        super().__init__(exercise_ids=exercise_ids)
        if source_unit not in ("m", "cm", "mm"):
            raise ValueError("source_unit must be m, cm, or mm")
        if not math.isfinite(sample_rate_hz) or not 0 < sample_rate_hz <= 1000:
            raise ValueError("sample_rate_hz must be finite and in (0, 1000]")
        self.filesystem, self.source_dir = resolve_filesystem(source_dir, filesystem)
        self.source_unit = source_unit
        self.sample_rate_hz = sample_rate_hz
        self.segmented = segmented
        self.exercise_id = exercise_id
        self._sources = {}

    def _time(self, frame):
        return round(frame * 1000 / self.sample_rate_hz)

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
                   "participant_id": f"ui-prmd:{subject.lower()}", "source_dataset": "UI-PRMD",
                   "video_uri": None, "frame_count": len(positions),
                   "duration_ms": self._time(len(positions))}
        if not self._sources:
            raise ValueError("No matching m05 Kinect Positions recordings found")

    def map_pose_frames(self, recordings):
        for recording in recordings:
            positions, angles, _, _ = self._sources[recording["recording_id"]]
            for index, (offsets, rotations) in enumerate(zip(positions, angles)):
                world = kinect_world_to_mediapipe(
                    ui_prmd_world_positions(offsets, rotations),
                    joint_map=UI_PRMD_TO_MEDIAPIPE, source_unit=self.source_unit,
                    axis_signs=(1, -1, -1))
                yield {"recording_id": recording["recording_id"], "frame_index": index,
                       "timestamp_ms": self._time(index), "pose_detected": world is not None,
                       "image_landmarks": None, "world_landmarks": world}

    def map_rep_annotations(self, recordings):
        # A whole m05 recording has ten repetitions but no supplied boundaries.
        # Segmented episodes each have one labeled repetition in their own frame space.
        for recording in recordings:
            _, _, episode, incorrect = self._sources[recording["recording_id"]]
            if episode is not None:
                yield {"recording_id": recording["recording_id"], "correct": not incorrect,
                       "rep_index": 0, "start_frame": 0, "end_frame": recording["frame_count"],
                       "start_ms": 0, "end_ms": recording["duration_ms"]}

    def parquet_metadata(self):
        return {"source_dataset": "UI-PRMD", "sensor": "Kinect/Brekel",
                "source_position_unit": self.source_unit, "world_unit": "m",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "coordinate_transform": "Brekel XYZ -> (X,-Y,-Z); no body rotation or scaling",
                "kinematics": "parent-world @ local; R=Ry(y)@Rx(x)@Rz(z); XYZ degree columns",
                "landmark_mapping": "UI-PRMD 22 -> MediaPipe 12 measured limb joints",
                "timestamp_provenance": f"derived from {self.sample_rate_hz:g} Hz; round(frame*1000/hz)",
                "repetition_provenance": "one per segmented file" if self.segmented else "boundaries unavailable"}
