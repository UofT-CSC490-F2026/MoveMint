"""Experiment configs: what one training run fits, how it weights, selects and thresholds.

A config is a JSON file in ``a2/models/configs/`` (or anywhere) whose keys override the
defaults below. The defaults are ``ui_prmd_trained_v1.json``: fit on UI-PRMD, score every
train_pool participant (the senior videos too) in CV. ``senior_pooled_v1.json`` also fits on the
senior videos; ``baseline_v1.json`` reproduces the frozen baseline. Every report stores the resolved config,
so a run can be repeated from its report alone.
"""

from dataclasses import asdict, dataclass, field, fields, replace
import json
from pathlib import Path

from a2.pipelines.shared.config import PROJECT_ROOT

from .reference import METHODS as REFERENCE_METHODS


CONFIGS_DIR = PROJECT_ROOT / "a2/models/configs"
YOUTUBE_MANIFEST = PROJECT_ROOT / "a2/data/sample-raw-data/manifests/youtube.json"
THRESHOLD_POLICIES = ("fixed", "target_false_alarm")


def _default_selection():
    return {
        # Rank combos by mean CV balanced accuracy over this source's participants (None = all).
        "metric_source": "ui_prmd",
        # Only these feature sets can be selected; the others are trained and reported for comparison.
        "eligible_feature_sets": ["relative_only"],
        # Once the false-alarm source has at least min_correct_reps correct CV reps, a combo must
        # also flag at most max_false_alarm of them.
        "false_alarm_source": "youtube",
        "max_false_alarm": 0.2,
        "min_correct_reps": 20,
    }


def _default_threshold():
    return {
        # fixed: probability-of-correct threshold `value` for logreg / lightgbm.
        # target_false_alarm: set from out-of-fold scores so at most `target` of the correct reps of
        # `source` (None = every source) are flagged; falls back to `value` below min_correct_reps.
        "policy": "target_false_alarm",
        "value": 0.5,
        "target": 0.2,
        "source": "youtube",
        "min_correct_reps": 20,
    }


@dataclass(frozen=True)
class Experiment:
    name: str = "ui_prmd_trained_v1"
    description: str = ""
    # Datasets whose train_pool rows are fitted on (None = all). Every train_pool participant is
    # still a CV fold, so a source that isn't fitted on is scored by models that never saw it.
    train_datasets: tuple | None = ("ui_prmd",)
    # Participants left out of training and CV (test participants are never trained on anyway).
    exclude_participants: tuple = ()
    # Leave out videos the manifest marks "ai_generated": true.
    exclude_ai_generated: bool = False
    # How the person-relative features are built: "gold" (gold's columns) or "correct_loo".
    reference: str = "correct_loo"
    feature_sets: tuple = ("raw", "relative", "relative_only")
    models: tuple = ("rules_v1", "logreg", "lightgbm", "person_distance")
    # Add one source_is_<dataset> column per trained dataset (the v1 behaviour).
    source_onehot: bool = False
    # Weight each rep 1 / (reps of its participant), so every person counts the same.
    person_weighting: bool = True
    # Share of the total training weight per source; unlisted sources split the rest. None = no source weights.
    source_shares: dict | None = field(default_factory=lambda: {"youtube": 0.5})
    selection: dict = field(default_factory=_default_selection)
    threshold: dict = field(default_factory=_default_threshold)
    seed: int = 490
    # Save the selected model, its model card and its export to a2/models/registry/.
    save_model: bool = True

    @property
    def weighted(self):
        return self.person_weighting or bool(self.source_shares)

    def to_dict(self):
        out = asdict(self)
        for key in ("train_datasets", "exclude_participants", "feature_sets", "models"):
            if out[key] is not None:
                out[key] = list(out[key])
        return out

    def validate(self, feature_sets, models):
        if self.reference not in REFERENCE_METHODS:
            raise ValueError(f"reference must be one of {REFERENCE_METHODS}, got {self.reference!r}")
        for key, known in (("feature_sets", feature_sets), ("models", models)):
            unknown = set(getattr(self, key)) - set(known)
            if unknown:
                raise ValueError(f"unknown {key}: {sorted(unknown)}; known: {sorted(known)}")
        eligible = set(self.selection.get("eligible_feature_sets") or self.feature_sets)
        if not eligible & set(self.feature_sets):
            raise ValueError("selection.eligible_feature_sets has no feature set this experiment trains")
        if self.threshold.get("policy") not in THRESHOLD_POLICIES:
            raise ValueError(f"threshold.policy must be one of {THRESHOLD_POLICIES}")
        shares = self.source_shares or {}
        if any(not 0 < share < 1 for share in shares.values()) or sum(shares.values()) >= 1 + 1e-9:
            raise ValueError("source_shares must be in (0, 1) and sum to at most 1")
        return self


def load_experiment(path=None, **overrides):
    """Defaults, then the JSON file's keys, then explicit overrides (None values are ignored)."""
    values = {}
    if path is not None:
        values = json.loads(Path(path).read_text(encoding="utf-8"))
        known = {f.name for f in fields(Experiment)}
        unknown = set(values) - known
        if unknown:
            raise ValueError(f"{path}: unknown experiment keys {sorted(unknown)}")
    experiment = Experiment()
    for key, default in (("selection", experiment.selection), ("threshold", experiment.threshold)):
        if key in values:  # partial dicts merge into the defaults
            values[key] = {**default, **values[key]}
    for key in ("train_datasets", "exclude_participants", "feature_sets", "models"):
        if values.get(key) is not None:
            values[key] = tuple(values[key])
    values.update({k: v for k, v in overrides.items() if v is not None})
    return replace(experiment, **values)


def ai_generated_participants(data, manifest=None):
    """Participants whose YouTube recordings come from a source marked ai_generated in the manifest.

    manifest defaults to the module's YOUTUBE_MANIFEST, read at call time so a cloud worker can
    point it at a pinned staged copy.
    """
    path = Path(YOUTUBE_MANIFEST if manifest is None else manifest)
    if not path.exists():
        return set()
    sources = json.loads(path.read_text(encoding="utf-8")).get("sources", [])
    videos = [s["video_id"] for s in sources if s.get("ai_generated")]
    if not videos:
        return set()
    recording = data["recording_id"].astype(str)
    hit = recording.apply(lambda r: any(r.startswith(f"youtube:{v}_") for v in videos))
    return set(data.loc[hit, "participant_id"])
