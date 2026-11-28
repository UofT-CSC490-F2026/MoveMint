# Part 5 bug demos

Small read-only scripts used to produce the evidence in the Part 5 video
("Two memorable bugs"). Each one works on any commit, so it can be run on the code
before and after a fix.

## Where each bug's fix and tests live

| Bug | Fix commits | Tests | Branch |
|---|---|---|---|
| **A. Walking counted as reps** | `7844c6d` (first fix: body size), `3a7b85e` (final fix: planted feet) | `a2/pipelines/tests/test_frontend.py` → `RepScreenTests`; `frontend/test/liveSession.test.jsx` → `walking` | `dev` (also `movemint-frontend`, `movemint-backend`) |
| **B. Shallow attempts missed** | `13dc308` | `form-analysis-model/tests/test_movement_checks.py`; `a2/pipelines/tests/test_frontend.py` → `SegmentationTests` | `a5`, `main` |

To run Bug A's tests, check out `3a7b85e` (or `dev`):

```bash
git worktree add --detach /tmp/bug-a 3a7b85e
cd /tmp/bug-a && python -m unittest a2.pipelines.tests.test_frontend.RepScreenTests -v
```

## Scripts

| Script | Shows | Used for |
|---|---|---|
| `show_reps.py GOLD_DIR` | Reps the frontend pipeline found, with usable/excluded reason | Bug A rep 4 at three commits; Bug B 6 vs 7 reps |
| `lean_trace.py REC.json START END` | Torso size and ankle movement, frame by frame (image landmarks) | Bug A: why a forward lean looked like walking |
| `knee_trace.py REC.json [START END]` | The smoothed knee angle rep detection sees, with the 120°/150° thresholds | Bug B: the shallow attempt never becomes a rep |
| `show_assessments.py REPLAY_DIR SESSION` | Per-rep P(correct), `needs_review` and rule findings | Bug B: classifier passes shallow reps |
| `classifier_pass.py` (run from `form-analysis-model/`) | Whether a shallow rep is flagged when a fake classifier is 99% sure it is correct | Bug B: fails before `13dc308`, passes after |

The recordings these read (`demo-compare-4`) are kept outside the repo.
