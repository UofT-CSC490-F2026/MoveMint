"""Extract REHAB24 Ex1/Ex4 original videos into canonical silver tables."""

import argparse
import logging
from pathlib import Path
import posixpath
import tempfile

import pyarrow.fs as fs

from .adapters.rehab24 import REHAB24Mapper, inventory
from .shared.config import PipelineConfig, PROJECT_ROOT
from .shared.dataset_mapper import resolve_filesystem
from .youtube_pose import DEFAULT_MODEL, data_location


DEFAULT_RAW = "s3://movemint-dev-raw-8e742d69cf8caccb807928ce66/datasets/REHAB24/v1/"
LOCAL_SAMPLE = PROJECT_ROOT / "data/sample-raw-data/REHAB24"


def source_files(root):
    return {"Segmentation.csv", *(s["path"] for s in inventory(root))}


def run_pipeline(config, *, model=DEFAULT_MODEL, source_uri=None):
    raw = data_location(config.input_uri)
    if not Path(model).is_file():
        raise FileNotFoundError(f"Missing MediaPipe model: {model}")
    output = data_location(config.output_uri)
    output_fs, output_path = resolve_filesystem(output)
    for name in ("recordings", "pose_frames", "rep_annotations"):
        path = (str(Path(output_path) / "rehab24" / f"{name}.parquet") if isinstance(output_fs, fs.LocalFileSystem)
                else posixpath.join(output_path, "rehab24", f"{name}.parquet"))
        if output_fs.get_file_info(path).type != fs.FileType.NotFound:
            raise FileExistsError(f"Output already exists: {path}")
    with tempfile.TemporaryDirectory(prefix="movemint-rehab24-") as directory:
        root = Path(raw) if "://" not in raw else Path(directory)
        if "://" in raw:
            filesystem, prefix = resolve_filesystem(raw)
            fs.copy_files(posixpath.join(prefix, "Segmentation.csv"), str(root / "Segmentation.csv"), source_filesystem=filesystem)
            names = [item.path[len(prefix.rstrip('/')) + 1:] for item in
                     filesystem.get_file_info(fs.FileSelector(prefix, recursive=True)) if item.is_file]
            sources = inventory(root, names)
            for source in sources:
                target = root / source["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                fs.copy_files(posixpath.join(prefix, source["path"]), str(target), source_filesystem=filesystem)
        mapper = REHAB24Mapper(root, model, source_uri=source_uri or (raw if "://" in raw else None))
        return mapper.write_parquet(config=PipelineConfig(str(root), output))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", default=DEFAULT_RAW, help="Local root or S3 prefix containing Segmentation.csv and videos/")
    parser.add_argument("--output", required=True, help="Silver base URI; creates rehab24/ and refuses overwrites")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    paths = run_pipeline(PipelineConfig(args.raw_dir, args.output), model=args.model)
    for name, path in paths.items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
