"""Tiny synthetic silver datasets for gold and model tests."""

import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.shared.schema import (
    POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA, SCHEMA_VERSION,
)


def pose(knee_bend_deg, lean_deg):
    lean, bend = math.radians(lean_deg), math.radians(knee_bend_deg)
    landmarks = []
    for side, x in ((0, 0.1), (1, -0.1)):
        points = {
            11 + side: (x, -0.5 * math.cos(lean), -0.5 * math.sin(lean)),
            13 + side: (2 * x, -0.25, 0.0), 15 + side: (2 * x, 0.0, 0.0),
            23 + side: (x, 0.0, 0.0), 25 + side: (x, 0.45, 0.0),
            27 + side: (x, 0.45 + 0.45 * math.cos(bend), -0.45 * math.sin(bend)),
        }
        landmarks += [{"joint_id": j, "x": p[0], "y": p[1], "z": p[2], "visibility": None, "presence": None}
                      for j, p in points.items()]
    return sorted(landmarks, key=lambda landmark: landmark["joint_id"])


def write_silver(base, dataset, n_participants=4, reps=4, *, single_class=False, prefix=None):
    """One recording per rep; incorrect reps lean further forward and bend less."""
    prefix = prefix or dataset
    recordings, frames, annotations = [], [], []
    for p in range(n_participants):
        for r in range(reps):
            correct = True if single_class else r % 2 == 0
            rid, n = f"{prefix}:p{p}_r{r}", 40 + 3 * r
            recordings.append({"recording_id": rid, "exercise_id": "sit_to_stand",
                               "participant_id": f"{prefix}:p{p}", "source_dataset": dataset,
                               "video_uri": None, "frame_count": n, "duration_ms": n * 33})
            depth, lean = (90, 20 + p) if correct else (60, 45 + p)
            for i in range(n):
                bend = depth * math.sin(math.pi * i / (n - 1))
                frames.append({"recording_id": rid, "frame_index": i, "timestamp_ms": i * 33,
                               "pose_detected": True, "image_landmarks": None,
                               "world_landmarks": pose(bend, lean * bend / 90), "hip_world_offset": None})
            annotations.append({"recording_id": rid, "correct": correct, "rep_index": 0,
                                "start_frame": 0, "end_frame": n, "start_ms": 0, "end_ms": (n - 1) * 33,
                                "label_source": "dataset", "reviewed": None})
    metadata = {"source_dataset": dataset, "sensor": "synthetic", "pose_model_version": "synthetic_v1",
                "landmark_mapping": "identity", "world_origin": "hip midpoint",
                "timestamp_source": "derived_fixed_rate", "nominal_fps": "30",
                "segmentation": "dataset_segmented", "schema_version": SCHEMA_VERSION}
    directory = Path(base) / dataset
    directory.mkdir(parents=True)
    for name, rows, schema in (("recordings", recordings, RECORDING_SCHEMA),
                               ("pose_frames", frames, POSE_FRAME_SCHEMA),
                               ("rep_annotations", annotations, REP_ANNOTATION_SCHEMA)):
        table = pa.Table.from_pylist(rows, schema=schema)
        merged = {**schema.metadata, **{k.encode(): v.encode() for k, v in metadata.items()}}
        pq.write_table(table.replace_schema_metadata(merged), directory / f"{name}.parquet")
    return directory
