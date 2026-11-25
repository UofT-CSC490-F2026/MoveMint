"""Reproducible cProfile + uninstrumented timing for five production functions.

Run from the repository root. Fixtures and imports are outside measured regions.
The same deterministic inputs and warmup policy are used before and after edits.
"""

import argparse
import cProfile
import hashlib
import io
import json
import math
from pathlib import Path
import platform
import pstats
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np

# An isolated process can load the frozen pre-optimization modules without
# changing the working tree. The other three production modules are unchanged.
if "--baseline" in sys.argv:
    import importlib
    import types
    package = importlib.import_module("a2.pipelines.shared")
    for short_name in ("features", "validation"):
        path = ROOT / "a5/evidence/profiling/baseline-source" / f"{short_name}.py"
        name = f"a2.pipelines.shared.{short_name}"
        module = types.ModuleType(name)
        module.__file__ = str(path)
        module.__package__ = "a2.pipelines.shared"
        sys.modules[name] = module
        setattr(package, short_name, module)
        exec(compile(path.read_text(encoding="utf-8-sig"), str(path), "exec"), module.__dict__)
from a2.pipelines.shared.calibration import calibrate
from a2.pipelines.shared.features import compute_rep_features
from a2.pipelines.shared.movement_features import compute_movement_features
from a2.pipelines.shared.segmentation import segment_frames
from a2.pipelines.shared.validation import validate_pose_frames


def frames_for(n, *, cycles=1, still=False):
    frames = []
    for i in range(n):
        bend = 0 if still else math.radians(90 * math.sin(math.pi * cycles * i / (n - 1)) ** 2)
        lean = 0 if still else math.radians(20 * math.sin(math.pi * cycles * i / (n - 1)) ** 2)
        points = {}
        for offset, x in ((0, .1), (1, -.1)):
            points.update({
                11 + offset: (x, -.5 * math.cos(lean), -.5 * math.sin(lean)),
                13 + offset: (2 * x, -.25, 0), 15 + offset: (2 * x, 0, 0),
                23 + offset: (x, 0, 0), 25 + offset: (x, .45, 0),
                27 + offset: (x, .45 + .45 * math.cos(bend), -.45 * math.sin(bend)),
            })
            ankle = points[27 + offset]
            points[29 + offset] = (x, ankle[1], ankle[2] + .05)
            points[31 + offset] = (x, ankle[1], ankle[2] - .15)
        landmarks = [dict(joint_id=j, x=x, y=y, z=z, visibility=.99, presence=.99)
                     for j, (x, y, z) in sorted(points.items())]
        frames.append(dict(recording_id="profile:session", frame_index=i, timestamp_ms=i * 33,
                           pose_detected=True, world_landmarks=landmarks, image_landmarks=None,
                           hip_world_offset=None))
    return frames


def workloads():
    rep = frames_for(240)
    session = frames_for(1200, cycles=5)
    still = frames_for(120, still=True)
    recording = dict(recording_id="profile:session", participant_id="profile:person",
                     exercise_id="sit_to_stand", source_dataset="synthetic",
                     frame_count=len(rep), duration_ms=rep[-1]["timestamp_ms"] + 33)
    return {
        "compute_rep_features": (lambda: compute_rep_features(rep, 0, 7920), 20, "240 frames; 7.92 s"),
        "compute_movement_features": (lambda: compute_movement_features(rep, 0, 7920), 10, "240 frames; 27 optional features"),
        "segment_frames": (lambda: segment_frames(session), 10, "1,200 frames; five full cycles"),
        "calibrate": (lambda: calibrate(still, 0, 3960), 20, "120 still frames; world-only calibration"),
        "validate_pose_frames": (lambda: validate_pose_frames(rep, [recording]), 5, "240 frames; 16 landmarks/frame"),
    }


def normalized(value):
    if isinstance(value, dict):
        return {k: normalized(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [normalized(v) for v in value]
    if isinstance(value, np.ndarray):
        return normalized(value.tolist())
    if isinstance(value, np.generic):
        return value.item()
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--baseline", action="store_true", help="load the frozen pre-optimization modules in this process only")
    parser.add_argument("--output", type=Path, default=ROOT / "a5/evidence/profiling")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result = dict(label=args.label, python=platform.python_version(), platform=platform.platform(),
                  processor=platform.processor(), repeats=7, clock="perf_counter", functions={},
                  baseline=args.baseline, source_sha256={})
    for name in ("features", "validation"):
        path = (ROOT / "a5/evidence/profiling/baseline-source" if args.baseline
                else ROOT / "a2/pipelines/shared") / f"{name}.py"
        result["source_sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    outputs = {}
    for name, (call, calls, description) in workloads().items():
        outputs[name] = normalized(call())  # warmup, correctness snapshot
        timings = []
        for _ in range(7):
            start = perf_counter()
            for _ in range(calls):
                call()
            timings.append((perf_counter() - start) * 1000 / calls)
        profiler = cProfile.Profile()
        for _ in range(calls):
            profiler.runcall(call)
        profiler.dump_stats(str(args.output / f"{args.label}-{name}.prof"))
        stream = io.StringIO()
        stats = pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats("cumulative")
        stats.print_stats(18)
        (args.output / f"{args.label}-{name}.txt").write_text(stream.getvalue(), encoding="utf-8")
        target = next(v for k, v in stats.stats.items() if k[2] == name)
        result["functions"][name] = dict(workload=description, calls_per_batch=calls,
            median_ms=median(timings), samples_ms=timings, profile_calls=target[1],
            profile_self_s=target[2], profile_cumulative_s=target[3])
        print(f"{name}: {median(timings):.3f} ms/call", flush=True)
    (args.output / f"{args.label}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    serialized = json.dumps(outputs, sort_keys=True, allow_nan=False)
    (args.output / f"{args.label}-outputs.json").write_text(serialized + "\n", encoding="utf-8")
    print("Output SHA256:", hashlib.sha256(serialized.encode()).hexdigest())


if __name__ == "__main__":
    main()
