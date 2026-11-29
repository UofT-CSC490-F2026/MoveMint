"""Extract MediaPipe poses from raw YouTube videos into canonical Parquet."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import posixpath
import tempfile
import urllib.request

import pyarrow as pa
import pyarrow.fs as fs

from .shared.config import PROJECT_ROOT, PipelineConfig
from .shared.dataset_mapper import resolve_filesystem
from .shared.schema import POSE_FRAME_SCHEMA
from .youtube import DEFAULT_OUTPUT as RAW_DIRECTORY, load_manifest, source_filename


LOGGER = logging.getLogger("movemint.youtube_pose")
DEFAULT_MANIFEST = PROJECT_ROOT / "a2/data/sample-raw-data/manifests/youtube.json"
DEFAULT_MODEL = PROJECT_ROOT / "a2/models/pose_landmarker_full.task"
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"


def local_path(path):
    path = Path(path).expanduser()
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


def data_location(value):
    """Preserve storage URIs; resolve local paths from the repository root."""
    return str(value) if "://" in str(value) else str(local_path(value))


@contextmanager
def staged_inputs(manifest_uri):
    """Stage remote manifests for validation; video decoding requires local files."""
    with tempfile.TemporaryDirectory(prefix="movemint-youtube-") as directory:
        staging = Path(directory)
        manifest_uri = data_location(manifest_uri)
        if "://" in manifest_uri:
            manifest_fs, manifest_path = resolve_filesystem(manifest_uri)
            manifest_local = staging / "manifest.json"
            fs.copy_files(manifest_path, str(manifest_local), source_filesystem=manifest_fs)
        else:
            manifest_local = Path(manifest_uri)
        yield staging, load_manifest(manifest_local)


@dataclass
class PipelineResult:
    paths: dict[str, str]
    pose_frames: pa.Table


def validate_local_inputs(manifest, raw_dir, model):
    """Preflight cached sources and annotations before a development upload."""
    from .adapters.youtube_pose import YouTubePoseMapper

    raw_dir, model = local_path(raw_dir), local_path(model)
    YouTubePoseMapper(manifest, raw_dir, model)
    if not model.is_file():
        raise FileNotFoundError(model)
    sources = {}
    for source in manifest["sources"]:
        video_id = source["video_id"]
        info = json.loads((raw_dir / f"{video_id}.info.json").read_text(encoding="utf-8"))
        video = raw_dir / source_filename(info, video_id)
        if not video.is_file():
            raise FileNotFoundError(video)
        sources[video_id] = video
    return sources


def run_pipeline(config: PipelineConfig, *, manifest=DEFAULT_MANIFEST, model=DEFAULT_MODEL,
                 clip_ids=None, download_model=False, source_video_uris=None):
    """Extract local or S3 inputs once, retaining inference frames for read-back checks.

    The model stays local. S3 sources are staged only for selected clips, with
    durable source URIs preserved in recordings. Temporary files are removed on exit.
    """
    from .adapters.youtube_pose import YouTubePoseMapper

    raw_uri, output_uri = data_location(config.input_uri), data_location(config.output_uri)
    output_fs, output_path = resolve_filesystem(output_uri)
    for filename in ("recordings.parquet", "pose_frames.parquet", "rep_annotations.parquet"):
        path = (str(Path(output_path) / "youtube" / filename) if isinstance(output_fs, fs.LocalFileSystem)
                else posixpath.join(output_path, "youtube", filename))
        if output_fs.get_file_info(path).type != fs.FileType.NotFound:
            raise FileExistsError(f"Output already exists: {path}; choose a fresh --output")
    model = local_path(model)
    if not model.is_file():
        if not download_model:
            raise FileNotFoundError(f"Missing model: {model}. Use --download-model or supply --model.")
        model.parent.mkdir(parents=True, exist_ok=True)
        temporary = model.with_suffix(".download")
        try:
            urllib.request.urlretrieve(MODEL_URL, temporary)
            temporary.replace(model)
        finally:
            temporary.unlink(missing_ok=True)

    with staged_inputs(manifest) as (staging, selected):
        if clip_ids:
            unknown = set(clip_ids) - {clip["clip_id"] for clip in selected["clips"]}
            if unknown:
                raise ValueError(f"Unknown clip IDs: {sorted(unknown)}")
            selected["clips"] = [clip for clip in selected["clips"] if clip["clip_id"] in clip_ids]
        source_uris = dict(source_video_uris or {})
        raw_dir = Path(raw_uri) if "://" not in raw_uri else staging / "videos"
        # Validate annotations before downloading potentially large source files.
        mapper = YouTubePoseMapper(selected, raw_dir, model, source_video_uris=source_uris)
        if "://" in raw_uri:
            raw_fs, raw_path = resolve_filesystem(raw_uri)
            raw_dir.mkdir()
            for video_id in sorted({clip["video_id"] for clip in selected["clips"]}):
                sidecar = raw_dir / f"{video_id}.info.json"
                fs.copy_files(posixpath.join(raw_path, sidecar.name), str(sidecar), source_filesystem=raw_fs)
                filename = source_filename(json.loads(sidecar.read_text(encoding="utf-8")), video_id)
                fs.copy_files(posixpath.join(raw_path, filename), str(raw_dir / filename), source_filesystem=raw_fs)
                source_uris[video_id] = raw_uri.rstrip("/") + "/" + filename
            mapper.source_video_uris.update(source_uris)
        paths = mapper.write_parquet(config=PipelineConfig(input_uri=raw_uri, output_uri=output_uri))
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
        for recording_id, rows in mapper._frames.items():
            LOGGER.info("%s: %d/%d frames with an unambiguous pose", recording_id,
                        sum(row["pose_detected"] for row in rows), len(rows))
        frames = pa.Table.from_pylist([row for rows in mapper._frames.values() for row in rows],
                                     schema=POSE_FRAME_SCHEMA)
        return PipelineResult(paths=paths, pose_frames=frames)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="Local path or S3 URI to the manifest")
    parser.add_argument("--raw-dir", default=str(RAW_DIRECTORY), help="Local directory or S3 prefix")
    parser.add_argument("--output", default=str(PROJECT_ROOT / "a2/data/sample-clean-data"),
                        help="Output base; creates youtube/ with three Parquet tables; refuses overwrites")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--download-model", action="store_true", help="Download Google's full float16 v1 model if missing")
    parser.add_argument("--clip-id", action="append", help="Process only these clip IDs (repeatable; use --clip-id=ID for IDs starting with '-')")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        run_pipeline(PipelineConfig(input_uri=args.raw_dir, output_uri=args.output),
                     manifest=args.manifest, model=args.model, clip_ids=args.clip_id,
                     download_model=args.download_model)
    except Exception as exc:
        LOGGER.error("Pose extraction failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
