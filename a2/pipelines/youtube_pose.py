"""Extract MediaPipe poses from raw YouTube videos into canonical Parquet."""

import argparse
import logging
from pathlib import Path
import urllib.request

from .shared.config import PROJECT_ROOT, PipelineConfig
from .youtube import DEFAULT_OUTPUT as RAW_DIRECTORY, load_manifest


LOGGER = logging.getLogger("movemint.youtube_pose")
DEFAULT_MANIFEST = PROJECT_ROOT / "a2/data/sample-raw-data/manifests/youtube.json"
DEFAULT_MODEL = PROJECT_ROOT / "a2/models/pose_landmarker_full.task"
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"


def local_path(path):
    path = Path(path).expanduser()
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIRECTORY)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "a2/data/sample-clean-data",
                        help="Output base; creates youtube/ with three Parquet tables; refuses overwrites")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--download-model", action="store_true", help="Download Google's full float16 v1 model if missing")
    parser.add_argument("--clip-id", action="append", help="Process only these clip IDs (repeatable; use --clip-id=ID for IDs starting with '-')")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        manifest = load_manifest(args.manifest)
        if args.clip_id:
            known = {clip["clip_id"] for clip in manifest["clips"]}
            unknown = set(args.clip_id) - known
            if unknown:
                raise ValueError(f"Unknown clip IDs: {sorted(unknown)}")
            manifest["clips"] = [clip for clip in manifest["clips"] if clip["clip_id"] in args.clip_id]
        output = local_path(args.output)
        for filename in ("recordings.parquet", "pose_frames.parquet", "rep_annotations.parquet"):
            path = output / "youtube" / filename
            if path.exists():
                raise FileExistsError(f"Output already exists: {path}; choose a fresh --output")
        model = local_path(args.model)
        if not model.is_file():
            if not args.download_model:
                raise FileNotFoundError(f"Missing model: {model}. Use --download-model or supply --model.")
            model.parent.mkdir(parents=True, exist_ok=True)
            temporary = model.with_suffix(".download")
            try:
                urllib.request.urlretrieve(MODEL_URL, temporary)
                temporary.replace(model)
            finally:
                temporary.unlink(missing_ok=True)
        from .adapters.youtube_pose import YouTubePoseMapper

        mapper = YouTubePoseMapper(manifest, local_path(args.raw_dir), model)
        paths = mapper.write_parquet(config=PipelineConfig(input_uri=str(local_path(args.raw_dir)),
                                                          output_uri=str(output)))
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
        frames = mapper._frames
        for recording_id, rows in frames.items():
            LOGGER.info("%s: %d/%d frames with an unambiguous pose", recording_id,
                        sum(row["pose_detected"] for row in rows), len(rows))
    except Exception as exc:
        LOGGER.error("Pose extraction failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
