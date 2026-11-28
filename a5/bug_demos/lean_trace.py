"""Frame-by-frame trace of what the first walking fix measured, for one time window.

Usage: python lean_trace.py RECORDING.json START_S END_S
Uses image landmarks (where the body is in the picture), in units of the torso
length at START_S. Shows why a forward lean looked like walking: the torso's size
in the picture changes a lot while the ankles barely move.
"""
import json
import sys

import numpy as np

payload = json.load(open(sys.argv[1]))
start, end = float(sys.argv[2]), float(sys.argv[3])
client = payload.get("client") or {}
aspect = client.get("video_width", 1) / client.get("video_height", 1)


def mid(points, a, b):
    return np.array([(points[a][0] + points[b][0]) / 2 * aspect, (points[a][1] + points[b][1]) / 2])


rows = []
for frame in payload["frames"]:
    t, image = frame["t_ms"] / 1000, frame.get("image")
    if image and start <= t <= end:
        torso = np.linalg.norm(mid(image, 11, 12) - mid(image, 23, 24))
        rows.append((t, torso, mid(image, 23, 24), mid(image, 27, 28)))

t0, torso0, hip0, ankle0 = rows[0]
print(f"rep window {start}-{end} s; distances in torso lengths at {t0:.2f} s")
print("   time  torso size  hips moved  ankles moved")
last = None
for t, torso, hip, ankle in rows:
    if last is not None and t - last < 0.2:
        continue
    last = t
    print(f"{t:6.2f}s  {torso / torso0:9.2f}x  {np.linalg.norm(hip - hip0) / torso0:9.2f}  "
          f"{np.linalg.norm(ankle - ankle0) / torso0:11.2f}")
