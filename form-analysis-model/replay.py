"""Reprocess saved landmark payloads with movement features and form assessments.

All outputs/references are isolated from live demo history. No GPT calls.
"""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from form_analysis.data import ROOT
from form_analysis.demo_integration import DemoAnalysis, select_references
import pyarrow.parquet as pq
from a2.pipelines.frontend import land_payload, run_gold, run_silver
from a2.demo.server import summarize


def replay(inputs, output, model, threshold=.5):
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    analysis = DemoAnalysis(model)
    if analysis.model is None:
        raise ValueError(analysis.error)
    paths = sorted({p.resolve() for location in inputs for p in
                    (location.rglob("*.json") if location.is_dir() else [location])})
    payloads = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    if not payloads or any("frames" not in p for p in payloads):
        raise ValueError("Replay requires original landmark session payloads, not per-rep summaries. Use a2/data/frontend/landing/<participant>/.")
    if len({p["session_id"] for p in payloads}) != len(payloads):
        raise ValueError("Replay session IDs must be unique")
    output.mkdir(parents=True)
    landed = [land_payload(json.dumps(p).encode(),str(output/"landing")) for p in payloads]
    silver, _ = run_silver(landed,str(output/"silver"))
    gold = run_gold(silver,str(output/"gold"))
    sources=json.loads(pq.read_schema(Path(silver)/"frontend/recordings.parquet").metadata[b"session_sources"])
    rows=pq.read_table(gold["session_rep_features"]).to_pylist()
    extras={(r["recording_id"],r["rep_index"]):r for r in pq.read_table(gold["movement_features"]).to_pylist()}
    for row in rows:
        row.update(extras[(row["recording_id"],row["rep_index"])])
    by_key={(r["recording_id"],r["rep_index"]):r for r in rows}
    statuses = Counter()
    for payload, path in zip(payloads,landed):
        result = summarize(payload,path,silver,gold,{},analysis=analysis,
                           joint_flag_threshold=threshold,llm=False)
        (output/f"{payload['session_id']}.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        statuses.update(r["assessment"]["status"] for r in result["reps"])
        refs=select_references(rows,sources,result["participant_id"],result["camera_view"])
        for rep in result["reps"]:
            if rep["assessment"]["status"] == "assessed":
                directory=output/"inputs"/payload["session_id"]
                directory.mkdir(parents=True,exist_ok=True)
                (directory/f"rep-{rep['rep_index']}.json").write_text(json.dumps({
                    "rep":by_key[(result["recording_id"],rep["rep_index"])],"calibration":refs
                },indent=2,allow_nan=False)+"\n",encoding="utf-8")
    report = {"model":str(model.resolve()),"sessions":len(payloads),"rep_statuses":dict(statuses),
              "references":"First three eligible reps per participant and camera view in supplied sessions; live reference resets are not applied.",
              "gold_paths":gold}
    (output/"replay-report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return report


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs",nargs="+",type=Path,help="Saved session JSON files or a participant's landing directory")
    parser.add_argument("--model",type=Path,default=ROOT/"form-analysis-model/artifacts/movement-v2-final/model.joblib")
    parser.add_argument("--output",type=Path,default=ROOT/"form-analysis-model/artifacts/replay-runs"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    parser.add_argument("--joint-flag-threshold",type=float,default=.5)
    args=parser.parse_args()
    replay(args.inputs,args.output,args.model,args.joint_flag_threshold)
