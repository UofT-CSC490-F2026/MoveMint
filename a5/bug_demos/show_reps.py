"""Print the reps the frontend pipeline found in a gold run, one line per rep.

Usage: python a5/bug_demos/show_reps.py GOLD_BASE_DIR
Reads the newest run under GOLD_BASE_DIR. It works on any commit's gold output,
because columns that an older version did not write are shown as "-".
"""
import sys
from pathlib import Path

import pyarrow.parquet as pq

base = Path(sys.argv[1])
run = max((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name)
rows = pq.read_table(run / "session_rep_features.parquet").to_pylist()


def num(value, digits=0):
    return "-" if value is None else f"{value:.{digits}f}"


print(f"{len(rows)} reps found in {run.name}")
print("rep  start-end (s)   knee min-max   trunk lean  usable  excluded because")
for r in rows:
    print(f"{r['rep_index'] + 1:>3}  {r['start_ms'] / 1000:5.1f}-{r['end_ms'] / 1000:<5.1f}     "
          f"{num(r.get('knee_angle_min_deg')):>4}-{num(r.get('knee_angle_max_deg')):<4}      "
          f"{num(r.get('trunk_lean_max_deg')):>4}       {str(r.get('is_usable')):<6}  {r.get('exclusion_reason') or ''}")
