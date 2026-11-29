"""Persist selected raw exercise skeletons in bronze S3 before cloud silver/gold runs.

KINECAL is downloaded from its public release and checked against each object's
size and MD5 ETag. UI-PRMD uses the repository's already-downloaded Kinect segmented
source copy (or --ui-prmd-root), only the exercise's own movement (m06, m07), never
unsegmented/other movements.
Each exercise is archived separately; source.zip and source.json are versioned
and SHA-256 pinned by the existing seed/request contract.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import logging
from pathlib import Path
import re
import zipfile

import numpy as np

from a2.infra.scripts.s3_runtime import environment_storage, refresh_credentials
from a2.infra.worker.run_requests import pin_object, seed
from a2.infra.worker.workflow_worker import aws_client, json_bytes
from a2.pipelines.adapters.kinecal import GROUPS
from a2.pipelines.adapters.ui_prmd import UIPRMDMapper
from a2.pipelines.kinecal import VERSION_PREFIX, _checked, _get, build_inventory
from a2.pipelines.shared.config import PROJECT_ROOT
from a2.pipelines.shared.coordinates import UI_PRMD_TO_MEDIAPIPE, ui_prmd_world_positions
from a2.pipelines.shared.exercise_sources import EXERCISE_SOURCES


LOGGER = logging.getLogger("movemint.exercise_data")
DEFAULT_CACHE = PROJECT_ROOT / "a2/data/sample-raw-data/new-exercises"


def kinecal_archive(exercise, target, workers):
    spec = EXERCISE_SOURCES[exercise]
    register = _get(VERSION_PREFIX + "register.csv")
    inventory = build_inventory(register.decode("utf-8-sig"), tuple(GROUPS), movement=spec["movement"])
    LOGGER.info("%s: %d pinned skeleton frames", exercise, len(inventory["objects"]))
    temporary = target.with_suffix(".part")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("register.csv", _checked(register, inventory["register"], "register.csv"))
        archive.writestr("inventory.json", json_bytes(inventory))
        def fetch(entry):
            return entry["key"], _checked(_get(VERSION_PREFIX + entry["key"]), entry, entry["key"])
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for count, (key, data) in enumerate(pool.map(fetch, inventory["objects"]), 1):
                archive.writestr(key, data)
                if count % 1000 == 0:
                    LOGGER.info("%s: archived %d/%d frames", exercise, count, len(inventory["objects"]))
    temporary.replace(target)
    return {"source_url": "https://physionet.org/content/kinecal/1.0.3/", "release": VERSION_PREFIX,
            "license": "CC0-1.0", "groups": list(GROUPS), "skeleton_frames": len(inventory["objects"]),
            "source_integrity": "per-object size and MD5 ETag; inventory.json archived with source",
            "source_unit": "m"}


def ui_prmd_archive(root, target, exercise):
    movement = EXERCISE_SOURCES[exercise]["movement"]
    pattern = re.compile(rf"{re.escape(movement)}_s\d{{2}}_e\d{{2}}_positions(_inc)?\.txt", re.I)
    files, lengths = {}, []
    reader = UIPRMDMapper(root, segmented=True, exercise_id=exercise)
    inverse = {mp: native for native, mp in UI_PRMD_TO_MEDIAPIPE.items()}
    for positions in sorted(Path(root).rglob("*.txt")):
        match = pattern.fullmatch(positions.name)
        if not match or [p.lower() for p in positions.parts[-3:-1]] != ["kinect", "positions"]:
            continue
        angles = positions.parent.parent / "Angles" / positions.name.replace("_positions", "_angles")
        if not angles.is_file():
            raise ValueError(f"Missing angle pair: {angles}")
        world = ui_prmd_world_positions(reader._read_joints(str(positions))[0], reader._read_joints(str(angles))[0])
        for a, b in ((23, 25), (25, 27), (24, 26), (26, 28)):
            lengths.append(np.linalg.norm(np.array(world[inverse[a]]) - world[inverse[b]]))
        cohort = "incorrect" if match.group(1) else "correct"
        for kind, path in (("Positions", positions), ("Angles", angles)):
            key = f"{cohort}/Kinect/{kind}/{path.name}"
            if key in files:
                raise ValueError(f"Duplicate UI-PRMD source: {key}")
            files[key] = path
    if not files:
        raise ValueError(f"No paired segmented {movement} Kinect source files")
    median = float(np.median(lengths))
    units = [unit for unit, scale in (("m", 1), ("cm", 0.01), ("mm", 0.001)) if 0.1 <= median * scale <= 0.8]
    if len(units) != 1:
        raise ValueError(f"Ambiguous UI-PRMD source scale: median bone length {median}")
    temporary = target.with_suffix(".part")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for key, path in sorted(files.items()):
            archive.write(path, key)
    temporary.replace(target)
    return {"source_url": "https://www.idahofallshighered.org/vakanski/ui-prmd.html",
            "license": "PDDL-1.0", "source_copy": "existing downloaded UI-PRMD segmented Kinect export",
            "source_unit": units[0], "source_bone_length_median": median,
            "paired_files": len(files), "repetitions": len(files) // 2,
            "source_file_sha256": {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in sorted(files.items())}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("dev", "prod"), default="dev")
    parser.add_argument("--batch", required=True, help="New immutable bronze batch name")
    parser.add_argument("--exercise", nargs="+", choices=tuple(EXERCISE_SOURCES), default=list(EXERCISE_SOURCES))
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--ui-prmd-root", type=Path, default=PROJECT_ROOT / "a2/data/sample-raw-data/UI-PRMD/Segmented")
    parser.add_argument("--report", type=Path, default=PROJECT_ROOT / "a2/infra/.requests/exercise-bronze.json")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.batch) or not 1 <= args.workers <= 64:
        parser.error("Use a safe batch name and 1-64 workers")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    report = json.loads(args.report.read_text(encoding="utf-8")) if args.report.exists() else {}
    with environment_storage(args.environment) as storage:
        s3 = aws_client("s3")
        for exercise in args.exercise:
            refresh_credentials(storage.region)
            s3 = aws_client("s3")
            prefix = f"datasets/{exercise}/{args.batch}"
            try:
                existing = pin_object(s3, storage.raw_bucket, prefix + ".seed.json")
            except s3.exceptions.ClientError as error:
                if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                    raise
            else:
                LOGGER.info("%s: bronze seed already exists; reusing pinned batch", exercise)
                report[exercise] = {"prefix": prefix, "seed": existing}
                continue
            local = args.cache / args.batch / exercise
            local.mkdir(parents=True, exist_ok=True)
            archive, provenance_file = local / "source.zip", local / "source.json"
            if not (archive.exists() and provenance_file.exists()):
                details = (kinecal_archive(exercise, archive, args.workers)
                           if EXERCISE_SOURCES[exercise]["source"] == "kinecal" else ui_prmd_archive(args.ui_prmd_root, archive, exercise))
                provenance = {"schema_version": 1, "exercise_id": exercise, **EXERCISE_SOURCES[exercise], **details}
                provenance_file.write_bytes(json_bytes(provenance))
            provenance = json.loads(provenance_file.read_text(encoding="utf-8"))
            refresh_credentials(storage.region)
            s3 = aws_client("s3")
            record = seed(s3, storage, prefix, {"source.zip": archive, "source.json": provenance_file}, provenance)
            report[exercise] = {"prefix": prefix, "files": record["files"], "provenance": provenance}
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            LOGGER.info("%s: bronze persisted to s3://%s/%s", exercise, storage.raw_bucket, prefix)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
