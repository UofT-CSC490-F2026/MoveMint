"""Print the knee angle that rep segmentation sees, over time, as a text chart.

Usage, from the root of any repo checkout: python path/to/knee_trace.py RECORDING.json [START_S END_S]
Uses the pipeline's own smoothed knee signal (a2.pipelines.shared.features.knee_signal)
and the seated (120 deg) / standing (150 deg) thresholds from segmentation.py, so you
can see which bends ever count as "seated".
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path.cwd()))  # the checkout whose pipeline code to use
from a2.pipelines.shared.features import knee_signal  # noqa: E402
from a2.pipelines.shared.schema import MIN_VISIBILITY  # noqa: E402
from a2.pipelines.shared.segmentation import SEATED_MAX_DEG, STANDING_MIN_DEG  # noqa: E402

payload = json.load(open(sys.argv[1]))
start, end = (float(sys.argv[2]), float(sys.argv[3])) if len(sys.argv) > 3 else (0, 1e9)
frames = [f for f in payload["frames"] if f.get("world")]
positions = np.full((len(frames), 33, 3), np.nan)
for i, frame in enumerate(frames):
    for joint, (x, y, z, visibility, *_) in enumerate(frame["world"]):
        if None not in (x, y, z) and (visibility is None or visibility >= MIN_VISIBILITY):
            positions[i, joint] = (x, y, z)
t, knee = knee_signal(positions, np.array([f["t_ms"] for f in frames]) / 1000)

column = lambda deg: int(np.clip((deg - 60) // 2, 0, 60))
print(f"   time  knee   60{' ' * 26}{SEATED_MAX_DEG:.0f}{' ' * 12}{STANDING_MIN_DEG:.0f}{' ' * 13}180")
last = None
for ts, k in zip(t, knee):
    if not start <= ts <= end or (last is not None and ts - last < 0.2):
        continue
    last = ts
    bar = [" "] * 61
    bar[column(SEATED_MAX_DEG)], bar[column(STANDING_MIN_DEG)] = "|", ":"
    bar[column(k)] = "#"
    state = "seated" if k < SEATED_MAX_DEG else "standing" if k > STANDING_MIN_DEG else ""
    print(f"{ts:6.2f}s  {k:4.0f}  {''.join(bar)}  {state}")
print(f"'|' seated below {SEATED_MAX_DEG:.0f} deg   ':' standing above {STANDING_MIN_DEG:.0f} deg")
