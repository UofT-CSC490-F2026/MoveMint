"""Does a shallow rep get flagged when the classifier is 99% sure it is correct?

Usage (from a checkout's form-analysis-model/ folder): python classifier_pass.py
Uses the repo's own synthetic reps and a fake classifier, so it runs on any commit.
"""
from copy import deepcopy
import sys
from unittest.mock import Mock
import numpy as np

sys.path[:0] = [".", "tests", ".."]
from form_analysis.model import FormModel
from test_form_analysis import synthetic_rows

refs = synthetic_rows().to_dict("records")[:3]
for r in refs:
    r.update(knee_rom_deg=90., knee_angle_min_deg=90., knee_angle_max_deg=180.)
rep = deepcopy(refs[0])
rep.update(rep_index=99, knee_angle_min_deg=135., knee_rom_deg=45.)  # half the reference depth

clf = Mock()
clf.predict_proba.return_value = np.array([[.01, .99]])
out = FormModel("boosted_trees", clf).predict(rep, refs, joint_flag_threshold=1000)
print("reference deepest knee: 90°   this rep: 135°   fake P(correct): 0.99")
print(f"needs_review: {out.get('needs_review', '(field does not exist)')}")
print(f"findings:     {[f['issue'] for f in out.get('movement_findings', [])] or 'none'}")
print("PASS: shallow rep flagged" if out.get("needs_review") else "FAIL: shallow rep passes silently")
