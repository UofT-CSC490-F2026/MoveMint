"""Print the model's assessment of each scored rep in one session of a replay run.

Usage: python show_assessments.py REPLAY_DIR SESSION_ID_PREFIX
Works on replays from any commit: fields an older version did not have show as "-".
"""
import glob
import json
import sys

run, prefix = sys.argv[1:3]
session = json.load(open(glob.glob(f"{run}/{prefix}*.json")[0]))
print("rep  deepest knee  P(correct)  needs_review  rule-based findings")
for rep in session["reps"]:
    a = rep["assessment"]
    if a["status"] == "assessed":
        print(f"{rep['rep_index'] + 1:>3}  {rep['knee_angle_min_deg']:>9.0f}°   {a['probability_correct']:>8.2f}    "
              f"{str(a.get('needs_review', '-')):<12}  {', '.join(m['issue'] for m in a.get('movement_findings', [])) or '-'}")
