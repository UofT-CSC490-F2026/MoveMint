"""Conservative support checks learned only from a fold's real correct reps.

Distances use observed coordinates, never median-imputed evidence. Each neighbour
is a different participant, so repeated reps cannot manufacture local support.
"""

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class GateConfig:
    range_quantile: float = 0.01
    range_margin: float = 0.5
    neighbours: int = 2
    distance_quantile: float = 0.95
    distance_margin: float = 1.25
    minimum_coverage: float = 0.8
    max_reps_per_participant: int = 64
    include_assumed_normal: bool = False

    def __post_init__(self):
        if not 0 <= self.range_quantile < 0.5:
            raise ValueError("gate range_quantile must be in [0, 0.5)")
        if not np.isfinite(self.range_margin) or self.range_margin < 0:
            raise ValueError("gate range_margin must be finite and nonnegative")
        if not 0 < self.distance_quantile <= 1 or not 0 < self.minimum_coverage <= 1:
            raise ValueError("gate distance_quantile and minimum_coverage must be in (0, 1]")
        if not np.isfinite(self.distance_margin) or self.distance_margin <= 0:
            raise ValueError("gate distance_margin must be finite and positive")
        if (not isinstance(self.neighbours, int) or self.neighbours < 1
                or not isinstance(self.max_reps_per_participant, int)
                or self.max_reps_per_participant < 1):
            raise ValueError("gate neighbours and max_reps_per_participant must be positive integers")


@dataclass
class AcceptanceGate:
    features: tuple[str, ...]
    config: GateConfig
    center: np.ndarray
    scale: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    references: np.ndarray
    participants: np.ndarray
    neighbours: int
    distance_threshold: float | None
    label_counts: dict
    calibration_reps: int = 0

    @classmethod
    def fit(cls, rows: pd.DataFrame, features, config: GateConfig = GateConfig()):
        features = tuple(features)
        mask = rows.label_correct.astype(bool)
        if "label_source" in rows:
            mask &= ~rows.label_source.eq("synthetic")
            if not config.include_assumed_normal:
                mask &= ~rows.label_source.eq("assumed_normal")
        good = rows.loc[mask].copy()
        # Equal upper bound on each person's influence, deterministic across runs.
        samples = []
        for _, group in good.groupby("participant_id", sort=True):
            indices = np.linspace(0, len(group) - 1,
                                  min(len(group), config.max_reps_per_participant), dtype=int)
            samples.append(group.iloc[indices])
        good = pd.concat(samples) if samples else good
        values = good[list(features)].to_numpy(dtype=float)
        values[~np.isfinite(values)] = np.nan
        center = np.full(len(features), np.nan)
        scale = np.full(len(features), np.nan)
        lower, upper = center.copy(), center.copy()
        for j in range(len(features)):
            observed = values[np.isfinite(values[:, j]), j]
            if not len(observed):
                continue
            lo, q1, median, q3, hi = np.quantile(
                observed, [config.range_quantile, .25, .5, .75, 1 - config.range_quantile])
            # Numerical tolerance for constant features, not a fabricated variance.
            spread = max(q3 - q1, max(1, abs(median)) * 1e-6)
            center[j], scale[j] = median, spread
            lower[j], upper[j] = lo - config.range_margin * spread, hi + config.range_margin * spread
        people = good.participant_id.to_numpy(dtype=str)
        gate = cls(features, config, center, scale, lower, upper,
                   (values - center) / scale, people,
                   min(config.neighbours, max(1, len(set(people)) - 1)), None,
                   good.label_source.value_counts().to_dict() if "label_source" in good else {})
        # Threshold calibration is training-only and leaves each query's entire
        # participant out of its neighbours. Outer CV participants never enter fit.
        scores = [gate._distance(row, exclude=person)
                  for row, person in zip(gate.references, people)]
        finite = [score for score in scores if score is not None]
        gate.calibration_reps = len(finite)
        # Incomplete training reps without enough shared measurements do not
        # calibrate a distance cutoff; their future counterparts also defer.
        if finite:
            gate.distance_threshold = max(.25, float(np.quantile(finite, config.distance_quantile))
                                          * config.distance_margin)
        return gate

    def _distance(self, query, *, exclude=None):
        trained = np.isfinite(self.scale)
        required = max(1, int(np.ceil(trained.sum() * self.config.minimum_coverage)))
        shared = np.isfinite(self.references) & np.isfinite(query) & trained
        counts = shared.sum(axis=1)
        delta = np.where(shared, self.references - query, 0.0)
        distances = np.sqrt(np.sum(delta ** 2, axis=1) / np.maximum(counts, 1))
        distances[counts < required] = np.inf
        nearest = [float(np.min(distances[self.participants == person]))
                   for person in np.unique(self.participants) if person != exclude]
        nearest.sort()
        if len(nearest) < self.neighbours or not np.isfinite(nearest[self.neighbours - 1]):
            return None
        return nearest[self.neighbours - 1]

    def assess(self, values) -> dict:
        values = np.asarray(values, dtype=float)
        if values.shape != self.center.shape:
            raise ValueError("gate inputs must match the fitted feature order")
        observed, trained = np.isfinite(values), np.isfinite(self.scale)
        out = observed & trained & ((values < self.lower) | (values > self.upper))
        unsupported = observed & ~trained
        missing = trained & ~observed
        coverage = float((observed & trained).sum() / max(1, trained.sum()))
        score = self._distance((values - self.center) / self.scale)
        reasons = []
        if np.isinf(values).any():
            reasons.append("nonfinite_feature_value")
        if out.any():
            reasons.append("feature_out_of_range")
        if unsupported.any():
            reasons.append("untrained_feature_observed")
        if coverage < self.config.minimum_coverage or not trained.any():
            reasons.append("insufficient_feature_coverage")
        if self.distance_threshold is None:
            reasons.append("insufficient_reference_support")
        elif score is None or score > self.distance_threshold:
            reasons.append("outside_known_good_region")
        return {"enabled": True, "passed": not reasons, "reasons": reasons,
                "out_of_range_features": [f for f, hit in zip(self.features, out) if hit],
                "unsupported_features": [f for f, hit in zip(self.features, unsupported) if hit],
                "missing_features": [f for f, hit in zip(self.features, missing) if hit],
                "feature_coverage": coverage, "distance_score": score,
                "distance_threshold": self.distance_threshold}

    def summary(self):
        return {"config": asdict(self.config), "features": list(self.features),
                "reference_reps": len(self.references),
                "reference_participants": len(set(self.participants)),
                "reference_label_counts": self.label_counts,
                "effective_neighbours": self.neighbours,
                "distance_calibration_reps": self.calibration_reps,
                "distance_threshold": self.distance_threshold,
                "unsupported_features": [f for f, s in zip(self.features, self.scale) if not np.isfinite(s)],
                "feature_ranges": {f: {"lower": float(lo), "upper": float(hi)}
                                   for f, lo, hi in zip(self.features, self.lower, self.upper)
                                   if np.isfinite(lo)}}
