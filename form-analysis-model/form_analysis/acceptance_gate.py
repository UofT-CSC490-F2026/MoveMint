"""Conservative support checks learned only from a fold's real correct reps.

Distances use observed coordinates, never median-imputed evidence. Each neighbour
is a different participant, so repeated reps cannot manufacture local support.
"""

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


# Prototype noise allowances in the feature's units. These must be checked on
# approved webcam recordings; they are not clinical error thresholds.
DEFAULT_GATE_FEATURES = ("knee_rom_ratio_to_baseline", "trunk_lean_delta_deg",
                         "knee_asymmetry_delta_deg", "standing_knee_deg")
DEFAULT_NOISE_FLOORS = {"knee_rom_ratio_to_baseline": .1, "trunk_lean_delta_deg": 5.,
                        "knee_asymmetry_delta_deg": 5., "standing_knee_deg": 5.}


@dataclass(frozen=True)
class GateConfig:
    features: tuple[str, ...] | None = None
    noise_floors: tuple[tuple[str, float], ...] = tuple(DEFAULT_NOISE_FLOORS.items())
    minimum_observations: int = 5
    range_quantile: float = 0.01
    range_margin: float = 0.5
    neighbours: int = 2
    distance_quantile: float = 0.95
    distance_margin: float = 1.25
    minimum_coverage: float = 0.8
    max_reps_per_participant: int = 64
    include_assumed_normal: bool = False

    def __post_init__(self):
        if self.features is not None and (not self.features or len(set(self.features)) != len(self.features)):
            raise ValueError("gate features must be a nonempty unique list")
        if not isinstance(self.minimum_observations, int) or self.minimum_observations < 2:
            raise ValueError("gate minimum_observations must be at least two")
        if any(not isinstance(v, (int, float)) or not np.isfinite(v) or v <= 0 for _, v in self.noise_floors):
            raise ValueError("gate noise floors must be finite and positive")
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
    distance_active: np.ndarray | None = None
    acceptance_multiplier: float = 1.
    budget_calibration: dict | None = None

    @classmethod
    def fit(cls, rows: pd.DataFrame, features, config: GateConfig = GateConfig()):
        available = tuple(features)
        features = (tuple(f for f in DEFAULT_GATE_FEATURES if f in available)
                    if config.features is None else tuple(config.features))
        if not features or not set(features) <= set(available):
            raise ValueError("gate features must be a nonempty subset of the model inputs")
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
        distance_active = np.zeros(len(features), dtype=bool)
        floors = dict(config.noise_floors)
        for j in range(len(features)):
            observed = values[np.isfinite(values[:, j]), j]
            if len(observed) < config.minimum_observations:
                continue
            lo, q1, median, q3, hi = np.quantile(
                observed, [config.range_quantile, .25, .5, .75, 1 - config.range_quantile])
            floor = floors.get(features[j], 0.)
            # Unknown near-constant measurements cannot estimate a useful scale.
            if q3 - q1 <= max(1, abs(median)) * 1e-6 and floor == 0:
                continue
            spread = max(q3 - q1, floor)
            center[j], scale[j] = median, spread
            margin = max(config.range_margin * spread, floor)
            lower[j], upper[j] = lo - margin, hi + margin
            # A constant feature may support a broad range check with a known
            # noise floor, but must not dominate multivariate distance.
            distance_active[j] = q3 - q1 >= max(floor * .1, max(1, abs(median)) * 1e-6)
        people = good.participant_id.to_numpy(dtype=str)
        gate = cls(features, config, center, scale, lower, upper,
                   (values - center) / scale, people,
                   min(config.neighbours, max(1, len(set(people)) - 1)), None,
                   good.label_source.value_counts().to_dict() if "label_source" in good else {})
        gate.distance_active = distance_active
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
        trained = (np.isfinite(self.scale) if self.distance_active is None else self.distance_active)
        if not trained.any():
            return None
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
        lower = self.center + (self.lower - self.center) * self.acceptance_multiplier
        upper = self.center + (self.upper - self.center) * self.acceptance_multiplier
        out = observed & trained & ((values < lower) | (values > upper))
        unsupported = observed & ~trained
        missing = trained & ~observed
        coverage = float((observed & trained).sum() / max(1, trained.sum()))
        score = self._distance((values - self.center) / self.scale)
        reasons = []
        if np.isinf(values).any():
            reasons.append("nonfinite_feature_value")
        if out.any():
            reasons.append("feature_out_of_range")
        if coverage < self.config.minimum_coverage or not trained.any():
            reasons.append("insufficient_feature_coverage")
        distance_enabled = self.distance_active is None or self.distance_active.any()
        if distance_enabled and self.distance_threshold is None:
            reasons.append("insufficient_reference_support")
        elif distance_enabled and (score is None or score > self.distance_threshold * self.acceptance_multiplier):
            reasons.append("outside_known_good_region")
        unavailable = any(r in reasons for r in ("insufficient_feature_coverage", "insufficient_reference_support"))
        return {"enabled": True, "passed": not reasons, "reasons": reasons,
                "status": "unavailable" if unavailable else "outside" if reasons else "supported",
                "range_failed": bool(out.any()),
                "distance_failed": "outside_known_good_region" in reasons,
                "out_of_range_features": [f for f, hit in zip(self.features, out) if hit],
                "unsupported_features": [f for f, hit in zip(self.features, unsupported) if hit],
                "missing_features": [f for f, hit in zip(self.features, missing) if hit],
                "feature_coverage": coverage, "distance_score": score,
                "distance_threshold": (None if self.distance_threshold is None else
                                       self.distance_threshold * self.acceptance_multiplier)}

    def calibrate_budget(self, rows: pd.DataFrame, *, referral_budget=.1):
        """Expand joint range/distance limits on separate approved normal reps.

        The caller must exclude these participants from fitting. No classifier
        weights or preprocessing are changed, and evaluation data stays separate.
        """
        if not 0 <= referral_budget < 1 or rows.empty:
            raise ValueError("calibration needs normal reps and a referral budget in [0, 1)")
        if not rows.label_correct.astype(bool).all():
            raise ValueError("budget calibration accepts approved correct reps only")
        if "label_source" in rows and rows.label_source.isin(["synthetic", "assumed_normal"]).any():
            raise ValueError("budget calibration requires reviewed/dataset labels")
        if set(rows.participant_id.astype(str)) & set(self.participants):
            raise ValueError("budget calibration participants must be separate from gate fitting")
        values = rows[list(self.features)].to_numpy(dtype=float)
        original = self.acceptance_multiplier
        self.acceptance_multiplier = 1.
        initial = [self.assess(v) for v in values]
        if any(item["status"] == "unavailable" for item in initial):
            self.acceptance_multiplier = original
            raise ValueError("calibration has insufficient feature/reference coverage; repair data or feature selection")
        scores = []
        for value, item in zip(values, initial):
            observed = np.isfinite(value) & np.isfinite(self.scale)
            ratios = np.maximum((self.center[observed] - value[observed]) /
                                (self.center[observed] - self.lower[observed]),
                                (value[observed] - self.center[observed]) /
                                (self.upper[observed] - self.center[observed]))
            score = max(1., float(np.max(ratios)))
            if item["distance_score"] is not None and self.distance_threshold is not None:
                score = max(score, item["distance_score"] / self.distance_threshold)
            scores.append(score)
        self.acceptance_multiplier = float(np.nextafter(
            max(1., float(np.quantile(scores, 1 - referral_budget, method="higher"))), np.inf))
        rejected = sum(not self.assess(v)["passed"] for v in values)
        if rejected / len(values) > referral_budget + 1e-12:
            self.acceptance_multiplier = original
            raise ValueError("referral budget cannot be met; inspect nonfinite measurements")
        self.budget_calibration = {"target_referral_rate": referral_budget,
                                   "observed_referral_rate": rejected / len(values),
                                   "reps": len(values),
                                   "participants": sorted(rows.participant_id.astype(str).unique().tolist()),
                                   "acceptance_multiplier": self.acceptance_multiplier}
        return self.budget_calibration

    def summary(self):
        return {"config": asdict(self.config), "features": list(self.features),
                "reference_reps": len(self.references),
                "reference_participants": len(set(self.participants)),
                "reference_label_counts": self.label_counts,
                "effective_neighbours": self.neighbours,
                "distance_calibration_reps": self.calibration_reps,
                "base_distance_threshold": self.distance_threshold,
                "distance_threshold": (None if self.distance_threshold is None else
                                       self.distance_threshold * self.acceptance_multiplier),
                "acceptance_multiplier": self.acceptance_multiplier,
                "budget_calibration": self.budget_calibration,
                "distance_features": [f for f, active in zip(self.features,
                    np.isfinite(self.scale) if self.distance_active is None else self.distance_active) if active],
                "unsupported_features": [f for f, s in zip(self.features, self.scale) if not np.isfinite(s)],
                "feature_ranges": {f: {"lower": float(c + (lo - c) * self.acceptance_multiplier),
                                       "upper": float(c + (hi - c) * self.acceptance_multiplier)}
                                   for f, c, lo, hi in zip(self.features, self.center, self.lower, self.upper)
                                   if np.isfinite(lo)}}
