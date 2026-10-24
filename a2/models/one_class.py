"""person_distance: a one-class model fit on correct reps only (a2/CLAUDE.md, Phase 2 Step 14).

Each feature is a person-relative delta or ratio, so a correct rep sits near that feature's
typical value regardless of sensor or age. The score is the largest robust z-distance from
the training fold's correct reps; reps further out than the chosen quantile are flagged.
"""

import numpy as np


ONE_CLASS_FEATURES = ("knee_rom_ratio_to_baseline", "rep_duration_ratio_to_baseline",
                      "trunk_lean_delta_deg", "knee_asymmetry_delta_deg")
MIN_SCALE = 1e-6


class PersonDistanceModel:
    """predict_proba_correct = 1 / (1 + distance); threshold set so a share of training correct reps is flagged."""

    def __init__(self, features=ONE_CLASS_FEATURES, train_false_alarm=0.10):
        self.features = tuple(features)
        self.train_false_alarm = train_false_alarm
        self.center, self.scale, self.distance_limit = {}, {}, None

    def fit(self, X, y):
        correct = X[np.asarray(y, dtype=int) == 1]
        for name in self.features:
            values = correct[name].to_numpy(dtype=float)
            values = values[np.isfinite(values)]
            if len(values) == 0:
                continue
            center = float(np.median(values))
            mad = float(np.median(np.abs(values - center))) * 1.4826  # MAD scaled to a normal std
            self.center[name], self.scale[name] = center, max(mad, MIN_SCALE)
        distances = self.distance(correct)
        self.distance_limit = float(np.quantile(distances, 1 - self.train_false_alarm)) if len(distances) else 0.0
        return self

    def distance(self, X):
        z = np.zeros(len(X))
        for name, center in self.center.items():
            values = np.abs(X[name].to_numpy(dtype=float) - center) / self.scale[name]
            z = np.fmax(z, np.nan_to_num(values, nan=0.0))  # a NULL feature contributes nothing
        return z

    @property
    def threshold(self):
        return 1.0 / (1.0 + self.distance_limit)

    def predict_proba_correct(self, X):
        return 1.0 / (1.0 + self.distance(X))

    def explanation(self):
        return {"center": self.center, "robust_scale": self.scale, "distance_limit": self.distance_limit}
