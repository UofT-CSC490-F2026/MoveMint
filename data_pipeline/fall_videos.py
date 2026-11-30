"""Public fall videos -> MediaPipe poses in the app's recording format, to check the fall detector.

    python -m data_pipeline.fall_videos --download --download-model
    node frontend/scripts/fall-replay.js data/external/urfall/recordings/fall --json

Source: UR Fall Detection Dataset (Kwolek & Kepski, 2014), https://fenix.ur.edu.pl/~mkepski/ds/uf.html,
CC BY-NC-SA 4.0, non-commercial academic use. 30 falls and 40 everyday activities (ADL), front camera
(cam0) about 1 m above the floor. Each video holds depth (left) and colour (right) side by side; only
the colour half is used. Videos and outputs stay under data/ (git-ignored) and are never committed.

Poses use the browser's settings (pose_landmarker_full, VIDEO mode, two poses; data_pipeline's
youtube_pose adapter), written as data/frontend/landing-style JSON so frontend/scripts/fall-replay.js
replays them exactly as the app would. The dataset's per-frame labels (-1 not lying, 0 falling, 1 lying)
are kept alongside, to tell how long each clip shows the person lying.
"""

import argparse
import csv
import json
import logging
from pathlib import Path
import urllib.request

from .adapters.youtube_pose import decode_video, pose_detector
from .shared.config import PROJECT_ROOT
from .youtube_pose import DEFAULT_MODEL, MODEL_URL

LOGGER = logging.getLogger("movemint.fall_videos")
BASE_URL = "https://fenix.ur.edu.pl/~mkepski/ds/data/"
DEFAULT_OUT = PROJECT_ROOT / "data/external/urfall"
SEQUENCES = [f"fall-{i:02d}" for i in range(1, 31)] + [f"adl-{i:02d}" for i in range(1, 41)]
LABEL_FILES = ("urfall-cam0-falls.csv", "urfall-cam0-adls.csv")


def download(url, path):
    if path.is_file() and path.stat().st_size > 0:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".download")
    try:
        urllib.request.urlretrieve(url, temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_labels(out):
    """{sequence: {frame number (1-based): label}} from the dataset's per-frame feature files."""
    labels = {}
    for name in LABEL_FILES:
        path = out / name
        if not path.is_file():
            continue
        with path.open(newline="") as handle:
            for row in csv.reader(handle):
                if len(row) >= 3:
                    labels.setdefault(row[0], {})[int(row[1])] = int(row[2])
    return labels


def landmarks(points):
    return [[round(p.x, 5), round(p.y, 5), round(p.z, 5), round(getattr(p, "visibility", 0) or 0, 5),
             round(getattr(p, "presence", 0) or 0, 5)] for p in points]


def extract(video, model, labels=None):
    """One sequence as an app recording: every frame's pose, timed by the video's own timestamps."""
    import numpy as np

    frames, width, height = [], None, None
    with pose_detector(model) as detect:
        for index, timestamp, _duration, rgb in decode_video(video):
            image = rgb()
            half = image.shape[1] // 2
            colour = np.ascontiguousarray(image[:, half:])  # right half: colour; left half: depth
            height, width = colour.shape[:2]
            result = detect(colour, timestamp)
            people = len(result.pose_landmarks)
            frames.append({"t_ms": timestamp, "n_poses": people,
                           "image": landmarks(result.pose_landmarks[0]) if people == 1 else None,
                           "label": (labels or {}).get(index + 1)})
    sequence = video.stem.removesuffix("-cam0")
    return {"source": "urfall", "sequence": sequence, "kind": sequence.split("-")[0],
            "exercise_id": None, "camera_view": "front", "calibration": {"start_ms": 0, "end_ms": 0},
            "client": {"video_width": width, "video_height": height, "model": Path(model).stem, "num_poses": 2},
            "frames": frames}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--download", action="store_true", help="fetch videos and labels that aren't there yet")
    parser.add_argument("--download-model", action="store_true")
    parser.add_argument("--only", nargs="*", help="sequence names, e.g. fall-01 adl-05")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    sequences = args.only or SEQUENCES
    if args.download:
        for name in LABEL_FILES:
            download(BASE_URL + name, args.out / name)
        for sequence in sequences:
            download(f"{BASE_URL}{sequence}-cam0.mp4", args.out / "videos" / f"{sequence}-cam0.mp4")
    if not args.model.is_file():
        if not args.download_model:
            raise SystemExit(f"Missing model: {args.model}. Use --download-model.")
        download(MODEL_URL, args.model)

    labels = read_labels(args.out)
    for sequence in sequences:
        video = args.out / "videos" / f"{sequence}-cam0.mp4"
        if not video.is_file():
            LOGGER.warning("%s: no video (use --download)", sequence)
            continue
        recording = extract(video, args.model, labels.get(sequence))
        target = args.out / "recordings" / recording["kind"] / f"{sequence}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(recording), encoding="utf-8")
        seen = sum(f["n_poses"] == 1 for f in recording["frames"])
        LOGGER.info("%s: %d frames, one person in %d", sequence, len(recording["frames"]), seen)


if __name__ == "__main__":
    main()
