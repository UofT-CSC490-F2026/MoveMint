"""Recompute movement sidecars from silver, preserving frozen gold labels/splits."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil

from form_analysis.data import ROOT, load_gold
import pyarrow as pa
import pyarrow.parquet as pq
from a2.pipelines.shared.movement_features import SCHEMA, VERSION, compute_movement_features


def build(gold, silver, output):
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    frozen = load_gold(gold)
    keys = set(zip(frozen.recording_id, frozen.rep_index))
    rows, inputs = [], []
    for directory in sorted(silver.iterdir()):
        annotations_path = directory / "rep_annotations.parquet"
        if not annotations_path.exists():
            continue
        annotations = [r for r in pq.read_table(annotations_path).to_pylist()
                       if (r["recording_id"],r["rep_index"]) in keys]
        if not annotations:
            continue
        frame_path = directory / "pose_frames.parquet"
        frames = defaultdict(list)
        for frame in pq.read_table(frame_path,columns=["recording_id","frame_index","timestamp_ms","pose_detected","world_landmarks"]).to_pylist():
            frames[frame["recording_id"]].append(frame)
        for recording in frames.values():
            recording.sort(key=lambda f:f["frame_index"])
        for rep in annotations:
            window = [f for f in frames[rep["recording_id"]] if rep["start_frame"] <= f["frame_index"] < rep["end_frame"]]
            rows.append({"recording_id":rep["recording_id"],"rep_index":rep["rep_index"],
                         **compute_movement_features(window,rep["start_ms"],rep["end_ms"])})
        for path in (frame_path,annotations_path):
            inputs.append({"path":str(path.resolve()),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
    found = [(r["recording_id"],r["rep_index"]) for r in rows]
    if len(found) != len(set(found)) or set(found) != keys:
        raise ValueError("Silver keys must match frozen gold exactly, without duplicates")
    output.mkdir(parents=True)
    for name in ("rep_features.parquet","participant_splits.parquet","rep_baselines.parquet"):
        shutil.copyfile(gold/name,output/name)
    pq.write_table(pa.Table.from_pylist(rows,schema=SCHEMA),output/"movement_features.parquet")
    (output/"movement-provenance.json").write_text(json.dumps({"version":VERSION,"gold":str(gold.resolve()),"inputs":inputs},indent=2)+"\n",encoding="utf-8")
    print(f"Wrote {len(rows)} movement feature rows to {output}")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-run",type=Path,default=ROOT/"a2/data/gold"/(ROOT/"a2/data/gold/LATEST").read_text().strip())
    parser.add_argument("--silver",type=Path,default=ROOT/"a2/data/sample-clean-data")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    build(args.gold_run,args.silver,args.output)
