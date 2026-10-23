"""Upload samples, run clinical/YouTube pipelines locally against dev S3, and verify."""

import argparse
import json
import logging

from a2.pipelines.clinical import run_pipeline as run_clinical_pipeline
from a2.pipelines.shared.config import PROJECT_ROOT, PipelineConfig
from a2.pipelines.youtube import load_manifest
from a2.pipelines.youtube_pose import (
    DEFAULT_MANIFEST, DEFAULT_MODEL, run_pipeline as run_youtube_pipeline, validate_local_inputs,
)

from .s3_runtime import development_storage, upload_files
from .verify_pipeline_s3 import local_source_files, verify_clinical, verify_youtube


CLINICAL_DIRECTORY = PROJECT_ROOT / "a2/data/sample-raw-data/UI-PRMD/Segmented"
YOUTUBE_DIRECTORY = PROJECT_ROOT / "a2/data/sample-raw-data/youtube"


def prepare_clinical_inputs():
    return local_source_files(CLINICAL_DIRECTORY)


def run_clinical(storage, inputs):
    run_id, raw_uri, cleaned_uri = storage.locations("clinical", "UI-PRMD/Segmented")
    upload_files(inputs, raw_uri)
    run_clinical_pipeline(PipelineConfig(input_uri=raw_uri, output_uri=cleaned_uri,
                                        segmented=True, source_unit="cm", sample_rate_hz=30))
    summary = verify_clinical(raw=raw_uri, cleaned=cleaned_uri, local_source=CLINICAL_DIRECTORY)
    return {"run_id": run_id, "region": storage.region, **summary}


def prepare_youtube_inputs():
    # Check inference libraries before making uploads, without running inference.
    import av
    import mediapipe

    manifest = load_manifest(DEFAULT_MANIFEST)
    sources = validate_local_inputs(manifest, YOUTUBE_DIRECTORY, DEFAULT_MODEL)
    files = {"manifest.json": DEFAULT_MANIFEST}
    for video_id, video in sources.items():
        files[video.name] = video
        sidecar = YOUTUBE_DIRECTORY / f"{video_id}.info.json"
        files[sidecar.name] = sidecar
    return files


def run_youtube(storage, inputs):
    run_id, raw_uri, cleaned_uri = storage.locations("youtube", "youtube")
    upload_files(inputs, raw_uri)
    result = run_youtube_pipeline(PipelineConfig(input_uri=raw_uri, output_uri=cleaned_uri),
                                  manifest=f"{raw_uri}/manifest.json", model=DEFAULT_MODEL)
    summary = verify_youtube(raw=raw_uri, cleaned=cleaned_uri, local_source=YOUTUBE_DIRECTORY,
                             manifest=DEFAULT_MANIFEST, expected_pose_frames=result.pose_frames)
    return {"run_id": run_id, "region": storage.region, **summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pipeline", choices=("clinical", "youtube", "all"),
                        help="Select a dataset, or run clinical then YouTube")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    workflows = {"clinical": (prepare_clinical_inputs, run_clinical),
                 "youtube": (prepare_youtube_inputs, run_youtube)}
    names = ("clinical", "youtube") if args.pipeline == "all" else (args.pipeline,)
    try:
        # Preflight every selected dataset before connecting or uploading anything.
        jobs = []
        for name in names:
            prepare, run = workflows[name]
            jobs.append((run, prepare()))
        with development_storage() as storage:
            for run, inputs in jobs:
                summary = run(storage, inputs)
                # Print each completed run immediately, even if a later dataset fails.
                print(json.dumps(summary, indent=2), flush=True)
    except Exception as exc:
        logging.getLogger(__name__).error("S3 run failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
