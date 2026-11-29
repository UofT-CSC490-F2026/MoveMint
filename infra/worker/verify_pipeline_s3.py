"""Verify source bytes and canonical outputs for clinical or YouTube S3 datasets."""

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.fs as fs
import pyarrow.parquet as pq

from data_pipeline.adapters.ui_prmd import UIPRMDMapper
from data_pipeline.shared.dataset_mapper import resolve_filesystem
from data_pipeline.shared.schema import (
    EXERCISE_IDS, RECORDING_SCHEMA, POSE_FRAME_SCHEMA, REP_ANNOTATION_SCHEMA,
)
from data_pipeline.shared.validation import validate_dataset, validate_metadata
from data_pipeline.youtube import load_manifest, source_filename


def verify_source_bytes(files, raw_fs, raw_path):
    """Compare local and remote source hashes without loading entire videos."""
    for relative, local in files.items():
        with raw_fs.open_input_stream(raw_path.rstrip("/") + "/" + relative) as stream:
            actual = hashlib.file_digest(stream, "sha256").digest()
        with local.open("rb") as stream:
            expected = hashlib.file_digest(stream, "sha256").digest()
        if actual != expected:
            raise ValueError(f"Uploaded bytes differ: {relative}")
    return sum(path.stat().st_size for path in files.values())


def read_tables(cleaned, dataset):
    """Read and validate the same three canonical tables for either dataset."""
    output_fs, output_path = resolve_filesystem(cleaned.rstrip("/") + "/" + dataset)
    tables = {}
    for name, schema in (("recordings", RECORDING_SCHEMA), ("pose_frames", POSE_FRAME_SCHEMA),
                         ("rep_annotations", REP_ANNOTATION_SCHEMA)):
        table = pq.read_table(f"{output_path}/{name}.parquet", filesystem=output_fs)
        table.validate(full=True)
        if not table.schema.equals(schema, check_metadata=False):
            raise ValueError(f"Unexpected schema: {name}")
        validate_metadata({key.decode(): value.decode() for key, value in (table.schema.metadata or {}).items()})
        tables[name] = table
    validate_dataset(tables["recordings"].to_pylist(), tables["pose_frames"].to_pylist(),
                     tables["rep_annotations"].to_pylist(), exercise_ids=EXERCISE_IDS)
    return tables


def local_source_files(source):
    """Select only sit-to-stand Kinect files, shared by uploads and verification."""
    source = Path(source)
    files = {}
    for folder in ("Positions", "Angles"):
        directory = source / "Kinect" / folder
        for path in sorted(directory.glob("m05_*.txt")):
            # Do not follow symlinks to files or source directories during uploads.
            if any(parent.is_symlink() for parent in (source, source / "Kinect", directory, path)):
                raise ValueError(f"Symlink input is not supported: {path}")
            if path.is_file():
                files[path.relative_to(source).as_posix()] = path
    if not files:
        raise ValueError("No local sit-to-stand files found")
    return files


def verify_clinical(*, raw, cleaned, local_source, sources_pinned=False):
    """Read back sources and compare outputs against independently mapped local data."""
    source = Path(local_source)
    local_files = local_source_files(source)
    if sources_pinned:
        verified_bytes = sum(path.stat().st_size for path in local_files.values())
    else:
        raw_fs, raw_path = resolve_filesystem(raw)
        remote_files = {
            info.path[len(raw_path.rstrip("/")) + 1:]: info
            for info in raw_fs.get_file_info(fs.FileSelector(raw_path, recursive=True))
            if info.type == fs.FileType.File
        }
        if set(remote_files) != set(local_files):
            raise ValueError("Uploaded source file set does not match local sit-to-stand inputs")
        verified_bytes = verify_source_bytes(local_files, raw_fs, raw_path)

    expected = UIPRMDMapper(source, segmented=True, source_unit="cm", sample_rate_hz=30).map()
    tables = read_tables(cleaned, "ui_prmd")
    for name, table in tables.items():
        if not table.equals(getattr(expected, name), check_metadata=True):
            raise ValueError(f"S3 {name} differs from the independently mapped local source")
    return {
        "raw_uri": raw,
        "cleaned_uri": cleaned.rstrip("/") + "/ui_prmd/",
        "uploaded_files_verified_sha256": len(local_files),
        "uploaded_bytes": verified_bytes,
        "rows": {name: table.num_rows for name, table in tables.items()},
        "participants": len(set(tables["recordings"]["participant_id"].to_pylist())),
        "verified": "source SHA-256, Arrow schemas/metadata, canonical integrity, exact local-table equality",
    }


def verify_youtube(*, raw, cleaned, local_source, manifest, expected_pose_frames=None, sources_pinned=False):
    """Check raw hashes, schemas, provenance, clip counts, and durable video URIs.

    A runner can additionally compare stored poses to the inference result without
    repeating inference. Standalone verification checks the persisted dataset only.
    """
    manifest_path = Path(manifest)
    selected = load_manifest(manifest_path)
    local_source = Path(local_source)
    source_uris = {}
    local_files = {}
    for source in selected["sources"]:
        video_id = source["video_id"]
        sidecar = local_source / f"{video_id}.info.json"
        filename = source_filename(json.loads(sidecar.read_text(encoding="utf-8")), video_id)
        source_uris[video_id] = raw.rstrip("/") + "/" + filename
        for local in (local_source / filename, sidecar):
            local_files[local.name] = local
    if sources_pinned:
        verified_bytes = sum(path.stat().st_size for path in local_files.values())
    else:
        raw_fs, raw_path = resolve_filesystem(raw)
        verified_bytes = verify_source_bytes(local_files, raw_fs, raw_path)
        with raw_fs.open_input_stream(raw_path.rstrip("/") + "/manifest.json") as stream:
            if stream.read() != manifest_path.read_bytes():
                raise ValueError("S3 manifest mismatch")

    tables = read_tables(cleaned, "youtube")
    recordings, frames, reps = (tables[name].to_pylist() for name in ("recordings", "pose_frames", "rep_annotations"))
    expected_recordings = {f"youtube:{clip['clip_id']}": clip for clip in selected["clips"]}
    if {r["recording_id"] for r in recordings} != set(expected_recordings):
        raise ValueError("Output recordings do not match manifest")
    if len(reps) != sum(len(c.get("repetitions", [])) for c in selected["clips"]):
        raise ValueError("Output repetition count does not match manifest")
    for recording in recordings:
        clip = expected_recordings[recording["recording_id"]]
        if recording["video_uri"] != source_uris[clip["video_id"]]:
            raise ValueError("Recording does not reference its durable S3 video")
    if expected_pose_frames is not None and not tables["pose_frames"].equals(expected_pose_frames):
        raise ValueError("Read-back S3 frames differ from inference results")
    detected = {}
    for row in frames:
        detected[row["recording_id"]] = detected.get(row["recording_id"], 0) + row["pose_detected"]
    return {"raw_uri": raw, "cleaned_uri": cleaned.rstrip("/") + "/youtube/",
            "source_videos": len(source_uris), "source_bytes_verified": verified_bytes,
            "rows": {name: table.num_rows for name, table in tables.items()},
            "detected_pose_frames": sum(detected.values()),
            "per_recording": [{"recording_id": r["recording_id"], "frames": r["frame_count"],
                               "detected": detected.get(r["recording_id"], 0)} for r in recordings]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    datasets = parser.add_subparsers(dest="pipeline", required=True)
    for name in ("clinical", "youtube"):
        dataset = datasets.add_parser(name)
        dataset.add_argument("--raw", required=True)
        dataset.add_argument("--cleaned", required=True, help="Output base URI, before the dataset folder")
        dataset.add_argument("--local-source", required=True)
        if name == "youtube":
            dataset.add_argument("--manifest", required=True, help="Exact editable manifest uploaded with this run")
    args = parser.parse_args(argv)
    options = dict(raw=args.raw, cleaned=args.cleaned, local_source=args.local_source)
    if args.pipeline == "clinical":
        summary = verify_clinical(**options)
    else:
        summary = verify_youtube(**options, manifest=args.manifest)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
