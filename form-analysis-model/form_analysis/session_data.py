"""Read inference gold tables without changing measurement precision."""

from collections.abc import Mapping
from pathlib import Path

import pyarrow.parquet as pq

from .contracts import rep_key


def load_session_features(paths: Mapping[str, str | Path]) -> list[dict]:
    """Join optional movement observations onto canonical session features."""
    rows = pq.read_table(paths["session_rep_features"]).to_pylist()
    if "movement_features" not in paths:
        return rows

    observations = {
        rep_key(row): row
        for row in pq.read_table(paths["movement_features"]).to_pylist()
    }
    for row in rows:
        row.update(observations.get(rep_key(row), {}))
    return rows
