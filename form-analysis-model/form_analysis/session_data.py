"""Read inference gold tables without changing measurement precision."""

from collections.abc import Mapping
from pathlib import Path

import pyarrow.parquet as pq

from .contracts import rep_key


OPTIONAL_TABLES = ("movement_features", "arm_positions")


def load_session_features(paths: Mapping[str, str | Path]) -> list[dict]:
    """Join optional movement and arm-position observations onto canonical session features."""
    rows = pq.read_table(paths["session_rep_features"]).to_pylist()
    for table in OPTIONAL_TABLES:
        if table not in paths:
            continue
        observations = {
            rep_key(row): row
            for row in pq.read_table(paths[table]).to_pylist()
        }
        for row in rows:
            row.update(observations.get(rep_key(row), {}))
    return rows
