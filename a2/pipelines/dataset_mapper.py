"""Dataset adapter interface for the canonical MoveMint Parquet tables.

Subclass DatasetMapper and implement the three map_* methods. Each yields
Python dictionaries whose field names match schema.py. Use stable, dataset-
qualified recording and participant IDs and convert source units explicitly.
Native skeletons must be converted to the MediaPipe definitions; do not relabel
unrelated joints or fill unavailable landmarks with zeros.

mapper.map() returns validated Arrow tables; mapper.write_parquet(output_dir)
also writes them. This implementation materializes the dataset in memory.

"""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import posixpath
from typing import Any

import pyarrow as pa
import pyarrow.fs as fs
import pyarrow.parquet as pq

if __package__:
    from .schema import POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA
    from .validation import validate_dataset
else:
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
        tables = DatasetTables(
            recordings=pa.Table.from_pylist(recordings, schema=RECORDING_SCHEMA),
            pose_frames=pa.Table.from_pylist(frames, schema=POSE_FRAME_SCHEMA),
            rep_annotations=pa.Table.from_pylist(annotations, schema=REP_ANNOTATION_SCHEMA),
        )
        for table in (tables.recordings, tables.pose_frames, tables.rep_annotations):
            table.validate(full=True)
        return tables

    def write_parquet(
        self,
        output_dir: str | Path,
        *,
        filesystem: fs.FileSystem | None = None,
    ) -> dict[str, str]:
        """Write validated tables to a directory and return their file paths.

        Defaults to the local filesystem. For S3, pass an S3FileSystem and a
        bucket/key directory without the s3:// prefix. Existing output files
        are refused. Writes across three files are not an atomic transaction;
        use a fresh directory per run and publish only after this returns.
        """
        tables = self.map()
        if filesystem is None:
            filesystem = fs.LocalFileSystem()
            directory = str(Path(output_dir))
            join = lambda filename: str(Path(directory) / filename)
        else:
            directory = str(output_dir)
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