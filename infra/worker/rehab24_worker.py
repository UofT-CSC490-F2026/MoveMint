"""Build and verify REHAB24 silver from version-pinned workflow sources."""

import hashlib

from data_pipeline.adapters.rehab24 import inventory
from data_pipeline.adapters.youtube_pose import decode_video
from data_pipeline.rehab24 import run_pipeline
from data_pipeline.shared.config import PipelineConfig
from data_pipeline.youtube_pose import DEFAULT_MODEL
from .verify_pipeline_s3 import read_tables


def build_silver(root, manifest, output):
    if hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest() != manifest.get("model_sha256"):
        raise ValueError("Packaged pose model does not match request")
    return run_pipeline(PipelineConfig(str(root), output), source_uri=manifest["raw_uri"])


def verify_silver(root, manifest, output):
    """Validate persisted schemas and every dataset label/boundary without repeating inference."""
    tables = read_tables(output, "rehab24")
    sources = {s["recording_id"]: s for s in inventory(root)}
    recordings = tables["recordings"].to_pylist()
    if len(recordings) != len(sources) or {r["recording_id"] for r in recordings} != set(sources):
        raise ValueError("REHAB24 recordings differ from pinned sources")
    frames = {}
    for f in tables["pose_frames"].to_pylist():
        frames.setdefault(f["recording_id"], []).append(f)
    expected = []
    for r in recordings:
        source = sources[r["recording_id"]]
        if (any(r[k] != source[k] for k in ("exercise_id", "participant_id", "camera_view"))
                or r["source_dataset"] != "rehab24"
                or r["video_uri"] != manifest["raw_uri"].rstrip("/") + "/" + source["path"]):
            raise ValueError("Recording provenance differs from pinned source")
        timeline = sorted(frames[r["recording_id"]], key=lambda f: f["frame_index"])
        count, duration = 0, 0
        for index, timestamp, frame_duration, _ in decode_video(root / source["path"]):
            if index >= len(timeline) or timeline[index]["timestamp_ms"] != timestamp:
                raise ValueError("Persisted frame timeline differs from source video")
            count += 1
            duration = timestamp + frame_duration
        if count != r["frame_count"] or duration != r["duration_ms"]:
            raise ValueError("Persisted recording bounds differ from source video")
        for i, rep in enumerate(source["annotations"]):
            start, end = rep["first_frame"] - 1, rep["last_frame"]
            expected.append({"recording_id": r["recording_id"], "rep_index": i,
                             "correct": bool(rep["correctness"]), "start_frame": start, "end_frame": end,
                             "start_ms": timeline[start]["timestamp_ms"],
                             "end_ms": timeline[end]["timestamp_ms"] if end < len(timeline) else r["duration_ms"],
                             "label_source": "dataset", "reviewed": None})
    key = lambda r: (r["recording_id"], r["rep_index"])
    if sorted(tables["rep_annotations"].to_pylist(), key=key) != sorted(expected, key=key):
        raise ValueError("REHAB24 labels/boundaries differ from Segmentation.csv")
    for table in tables.values():
        metadata = table.schema.metadata or {}
        if (metadata.get(b"model_sha256", b"").decode() != manifest["model_sha256"]
                or metadata.get(b"annotation_sha256", b"").decode() != hashlib.sha256((root / "Segmentation.csv").read_bytes()).hexdigest()):
            raise ValueError("REHAB24 extraction provenance differs from pinned request")
    return {"rows": {name: table.num_rows for name, table in tables.items()},
            "source_videos": len(sources), "correct_reps": sum(r["correct"] for r in expected),
            "incorrect_reps": sum(not r["correct"] for r in expected)}
