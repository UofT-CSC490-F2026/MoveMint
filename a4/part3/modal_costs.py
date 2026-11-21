"""Per-run Modal costs, from the billing API of the current Modal profile's workspace.

Each teammate runs this once against their own workspace; it writes costs/modal_costs_<workspace>.csv. With every
workspace's CSV committed, `--combine` merges them into costs/modal_costs.md for RUNS.md and the report.

  python modal_costs.py --start 2026-11-01                  # this profile's workspace -> costs/modal_costs_<ws>.csv
  python modal_costs.py --map ap-XXXX=a4-rl-combined ...    # pin an app to a run when the automatic match is wrong
  python modal_costs.py --combine                           # all costs/modal_costs_*.csv -> costs/modal_costs.md

Matching: Modal bills per app, and every run uses the same app name, so each app is matched to the run (a status.json
under --outputs) whose GPU-hours (elapsed_seconds x gpus) are closest to the app's billed GPU-hours (GPU cost / rate),
on the run's start date (UTC), within --tolerance. Unmatched apps (smoke tests, evals, aborted launches) stay in the CSV
with run = "". Check the printed evidence: runs from another workspace can match by accident.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import subprocess

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
GPU_RATES = {"H100": 3.95, "A100-80GB": 2.50, "A100": 2.10, "L40S": 1.95, "A10G": 1.10, "L4": 0.80, "T4": 0.59}


def modal_json(*args):
    out = subprocess.run(["modal", *args, "--json"], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def current_workspace():
    out = subprocess.run(["modal", "profile", "current"], capture_output=True, text=True, check=True).stdout.strip()
    return out.splitlines()[-1].strip()


def runs_from_outputs(outputs):
    runs = []
    for f in glob.glob(os.path.join(outputs, "*", "status.json")):
        s = json.load(open(f, encoding="utf-8"))
        if s.get("elapsed_seconds") and s.get("gpus") and s.get("started_unix"):
            runs.append({"run": s.get("run", os.path.basename(os.path.dirname(f))),
                         "date": datetime.datetime.fromtimestamp(s["started_unix"], datetime.timezone.utc).date().isoformat(),
                         "gpu_hours": s["elapsed_seconds"] * s["gpus"] / 3600})
    return runs


def collect(args):
    ws = current_workspace()
    rows = modal_json("billing", "report", "--start", args.start, *(["--end", args.end] if args.end else []), "-r", "d",
                      "--show-resources")
    apps = collections.defaultdict(lambda: collections.defaultdict(float))
    days = collections.defaultdict(set)
    desc = {}
    for r in rows:
        apps[r["object_id"]][r["resource"]] += float(r["cost"])
        days[r["object_id"]].add(r["interval_start"][:10])
        desc[r["object_id"]] = r["description"]

    runs = runs_from_outputs(args.outputs)
    pinned = dict(m.split("=", 1) for m in args.map)
    out, used = [], set(pinned.values())
    for app, res in sorted(apps.items(), key=lambda kv: min(days[kv[0]])):
        gpu = next((g for g in GPU_RATES if res.get(g, 0) > 0), "")
        gpu_cost = res.get(gpu, 0.0)
        gpu_h = gpu_cost / GPU_RATES[gpu] if gpu else 0.0
        run, evidence = pinned.get(app, ""), "pinned with --map" if app in pinned else ""
        if not run and gpu_h > 0.5:
            cands = [r for r in runs if r["run"] not in used and r["date"] in days[app]
                     and abs(r["gpu_hours"] - gpu_h) / r["gpu_hours"] <= args.tolerance]
            if cands:
                best = min(cands, key=lambda r: abs(r["gpu_hours"] - gpu_h))
                run, evidence = best["run"], f"billed {gpu_h:.2f} {gpu}-h vs status.json {best['gpu_hours']:.2f}"
                used.add(run)
        total = sum(res.values())
        if total < 0.005:
            continue
        out.append({"workspace": ws, "app_id": app, "app": desc[app], "dates": ",".join(sorted(days[app])), "run": run,
                    "gpu": gpu, "gpu_hours": round(gpu_h, 2), "gpu_usd": round(gpu_cost, 2),
                    "cpu_usd": round(res.get("CPU", 0.0), 2), "memory_usd": round(res.get("Memory", 0.0), 2),
                    "other_usd": round(total - gpu_cost - res.get("CPU", 0.0) - res.get("Memory", 0.0), 2),
                    "total_usd": round(total, 2), "match_evidence": evidence})
    df = pd.DataFrame(out)
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"modal_costs_{ws}.csv")
    df.to_csv(path, index=False)
    print(df.drop(columns=["app"]).to_string(index=False))
    print(f"\nworkspace {ws}: ${df.total_usd.sum():.2f} metered over apps (volumes/storage not included). wrote {path}")


def combine(args):
    files = sorted(glob.glob(os.path.join(args.out, "modal_costs_*.csv")))
    df = pd.concat([pd.read_csv(f, keep_default_na=False) for f in files], ignore_index=True)
    runs = df[df.run != ""].groupby("run", as_index=False).agg(
        workspace=("workspace", "first"), gpu=("gpu", "first"), gpu_hours=("gpu_hours", "sum"), total_usd=("total_usd", "sum"))
    other = df[df.run == ""].groupby("workspace", as_index=False).agg(apps=("app_id", "count"), total_usd=("total_usd", "sum"))
    lines = ["# Modal costs per run (metered, from `modal billing report`)", "",
             f"Sources: {', '.join(os.path.basename(f) for f in files)}. Metered cost before credits; GPU-hours = GPU cost / "
             "list rate. Regenerate with `python modal_costs.py --combine`.", "",
             runs.to_markdown(index=False, floatfmt=".2f"), "",
             "Apps not matched to a run (smoke tests, evals, aborted launches):", "",
             other.to_markdown(index=False, floatfmt=".2f"), "",
             f"**Total: ${df.total_usd.sum():.2f}** (runs ${runs.total_usd.sum():.2f}, other ${other.total_usd.sum():.2f}), "
             "every app in each workspace's export, including work for other assignments.", "",
             f"**A4 only** (apps starting on or after {args.a4_from}, the A4 pretraining launch): "
             f"${df[df.dates.str[:10] >= args.a4_from].total_usd.sum():.2f}; of which `movemint-a4-rl` (Parts 3-4): "
             f"${df[df.app == 'movemint-a4-rl'].total_usd.sum():.2f}.", ""]
    path = os.path.join(args.out, "modal_costs.md")
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    print("\n".join(lines)); print(f"wrote {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-11-01")
    ap.add_argument("--end", help="exclusive end date (default: now)")
    ap.add_argument("--outputs", default=os.path.join(HERE, "outputs"), help="folder of run dirs with status.json")
    ap.add_argument("--tolerance", type=float, default=0.05, help="max relative GPU-hour mismatch for a match")
    ap.add_argument("--map", action="append", default=[], help="APP_ID=RUN, overrides the automatic match")
    ap.add_argument("--out", default=os.path.join(HERE, "costs"))
    ap.add_argument("--combine", action="store_true")
    ap.add_argument("--a4-from", default="2026-11-11", help="first day of A4 compute, for the A4-only total")
    args = ap.parse_args()
    combine(args) if args.combine else collect(args)


if __name__ == "__main__":
    main()
