"""Deterministic participant splits for gold GoldParticipantSplit.

Splits are drawn within each source_dataset. A dataset whose participants carry
only one label class goes entirely to test (never trained on). cv_fold numbers
train_pool participants across datasets, one per fold (leave-one-subject-out).
Passing the previous split table keeps every existing participant's role.
"""

from datetime import datetime, timezone

import numpy as np

from .gold_schema import SPLIT_VERSION


def assign_splits(participants, *, seed=490, n_test=2, split_version=SPLIT_VERSION,
                  previous=None, created_at=None):
    """Return split rows for participants: {participant_id: (source_dataset, set_of_labels)}.

    previous is a list of split rows for the same split_version; its roles and
    folds are kept and only new participants are assigned.
    """
    created_at = datetime.now(timezone.utc) if created_at is None else created_at
    previous = [row for row in previous or () if row["split_version"] == split_version]
    kept = {row["participant_id"]: row for row in previous}
    for participant_id, row in kept.items():
        if participant_id in participants and participants[participant_id][0] != row["source_dataset"]:
            raise ValueError(f"split.{participant_id}: source_dataset changed since the previous split")

    datasets = {}
    for participant_id, (dataset, _) in participants.items():
        datasets.setdefault(dataset, []).append(participant_id)

    rng = np.random.default_rng(seed)
    roles = {}
    for dataset in sorted(datasets):
        new = sorted(pid for pid in datasets[dataset] if pid not in kept)
        if not new:
            continue
        labels = set().union(*(participants[pid][1] for pid in datasets[dataset]))
        if len(labels) < 2:
            roles.update(dict.fromkeys(new, "test"))
            continue
        has_test = any(kept[pid]["split_role"] == "test" for pid in datasets[dataset] if pid in kept)
        # A dataset that already has test participants only grows its train_pool.
        n_draw = 0 if has_test else min(n_test, len(new) - 1)
        test = set(rng.choice(new, size=n_draw, replace=False).tolist()) if n_draw > 0 else set()
        roles.update({pid: "test" if pid in test else "train_pool" for pid in new})

    folds = [row["cv_fold"] for row in previous if row["cv_fold"] is not None]
    next_fold = max(folds, default=-1) + 1
    rows = [dict(row) for row in sorted(previous, key=lambda row: row["participant_id"])]
    for participant_id in sorted(roles):
        fold = None
        if roles[participant_id] == "train_pool":
            fold, next_fold = next_fold, next_fold + 1
        rows.append({
            "participant_id": participant_id,
            "source_dataset": participants[participant_id][0],
            "split_version": split_version,
            "split_role": roles[participant_id],
            "cv_fold": fold,
            "seed": seed,
            "created_at": created_at,
        })
    return rows
