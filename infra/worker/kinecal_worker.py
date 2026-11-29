"""Build and independently verify KINECAL silver using a pinned source inventory."""

import json

from data_pipeline.kinecal import build_inventory, clean, fetch_inventory, validate_inventory
from data_pipeline.adapters.kinecal import KINECALMapper

from .verify_pipeline_s3 import read_tables
from .workflow_worker import KINECAL_GROUPS


def stage_frames(root, dataset, *, verify_inventory=False):
    inventory = validate_inventory(json.loads((root / "inventory.json").read_text(encoding="utf-8")))
    groups = KINECAL_GROUPS[dataset]
    if set(inventory["groups"]) != set(groups):
        raise ValueError(f"Inventory groups do not match the {dataset} cohort")
    register = (root / "register.csv").read_bytes()
    if verify_inventory:
        expected = build_inventory(register.decode("utf-8-sig"), inventory["groups"])
        if expected != inventory:
            raise ValueError("KINECAL inventory differs from the complete PhysioNet listing")
    fetch_inventory(inventory, register, root)
    return inventory


def build_silver(root, dataset, output):
    stage_frames(root, dataset)
    return clean(root, output, groups=KINECAL_GROUPS[dataset], dataset_name=dataset)


def verify_silver(root, dataset, output):
    inventory = stage_frames(root, dataset, verify_inventory=True)
    expected = KINECALMapper(root, groups=KINECAL_GROUPS[dataset], dataset_name=dataset).map()
    tables = read_tables(output, dataset)
    for name, table in tables.items():
        if not table.equals(getattr(expected, name), check_metadata=True):
            raise ValueError(f"S3 {name} differs from the independently mapped KINECAL source")
    return {
        "source_release": inventory["release"],
        "source_groups": inventory["groups"],
        "source_frames_verified": len(inventory["objects"]),
        "rows": {name: table.num_rows for name, table in tables.items()},
        "participants": len(set(tables["recordings"]["participant_id"].to_pylist())),
    }
