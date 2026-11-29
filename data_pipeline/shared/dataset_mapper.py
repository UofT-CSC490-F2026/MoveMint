"""Dataset adapter interface for the canonical MoveMint Parquet tables.

Subclass ClinicalDatasetMapper, define dataset_name, and implement the three
map_* methods. Each yields
Python dictionaries whose field names match schema.py. Use stable, dataset-
qualified recording and participant IDs and convert source units explicitly.
Native skeletons must be converted to the MediaPipe definitions; do not relabel
unrelated joints or fill unavailable landmarks with zeros.

mapper.map() returns validated Arrow tables; mapper.write_parquet() writes them
under the configured output URI / dataset_name through the shared filesystem API.
This implementation materializes the dataset in memory.

"""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import posixpath
import re
from typing import Any

import pyarrow as pa
import pyarrow.fs as fs
import pyarrow.parquet as pq

from .config import PipelineConfig
from .schema import EXERCISE_IDS, POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA
from .validation import validate_dataset, validate_metadata


Row = Mapping[str, Any]


@dataclass(frozen=True)
class DatasetTables:
    """The three separate tables produced by a successful mapping."""

    recordings: pa.Table
    pose_frames: pa.Table
    rep_annotations: pa.Table


class ClinicalDatasetMapper(ABC):
    """Shared pipeline for mapping raw clinical skeleton data to canonical Parquet tables.

    A mapping covers one complete set of recordings and one pose extraction per
    recording. All original frames must be included, even failed detections.
    exercise_ids defaults to the canonical EXERCISE_IDS; pass a registry to override.
    """

    def __init__(self, *, exercise_ids: Iterable[str] | None = None):
        if not isinstance(self.dataset_name, str) or not self.dataset_name.strip():
            raise ValueError("dataset_name must be a nonempty string")
        self.exercise_ids = EXERCISE_IDS if exercise_ids is None else frozenset(exercise_ids)

    @property
    @abstractmethod
    def dataset_name(self) -> str:
        """Source dataset name; subclasses may override with a class constant."""
        raise NotImplementedError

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
        provenance = self.parquet_metadata()
        validate_metadata(provenance)
        metadata = {key.encode(): value.encode() for key, value in provenance.items()}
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
        """Coordinate and timing provenance for all tables.

        Must include every key in schema.REQUIRED_METADATA_KEYS (plus nominal_fps
        for derived_fixed_rate timestamps); extra adapter-specific keys are kept.
        """
        return {}

    def write_parquet(
        self,
        *,
        config: PipelineConfig | None = None,
        filesystem: fs.FileSystem | None = None,
    ) -> dict[str, str]:
        """Write tables under PIPELINE_OUTPUT_URI / dataset_name.

        Load the local settings and environment overrides unless config is supplied.
        The output URI supports local paths and cloud URIs; with an injected
        filesystem, use its native path. Dataset names must be a single folder
        component containing letters, numbers, underscores or hyphens.
        Existing files are refused. Writes across three files are not atomic;
        publish only after this returns successfully.
        """
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", self.dataset_name):
            raise ValueError("dataset_name must be a folder name containing letters, numbers, '_' or '-'")
        config = PipelineConfig.load() if config is None else config
        filesystem, directory = resolve_filesystem(config.output_uri, filesystem)
        directory = (str(Path(directory) / self.dataset_name)
                     if isinstance(filesystem, fs.LocalFileSystem)
                     else posixpath.join(directory, self.dataset_name))
        tables = self.map()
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
        # S3 keys need no directories. Recursive creation writes ancestor marker
        # objects, which unnecessarily requires permission outside this output.
        if not isinstance(filesystem, fs.S3FileSystem):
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


