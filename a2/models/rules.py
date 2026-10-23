"""rules_v1: one learned threshold per feature; a rep is correct when every rule passes."""

import numpy as np


RAW_RULE_FEATURES = ("knee_rom_deg", "trunk_lean_max_deg", "knee_asymmetry_max_deg", "rep_duration_ms")
RELATIVE_RULE_FEATURES = ("knee_rom_ratio_to_baseline", "trunk_lean_max_deg", "knee_asymmetry_max_deg",
                          "rep_duration_ratio_to_baseline")


def _balanced_accuracy(y, predicted):
    recalls = [np.mean(predicted[y == label] == label) for label in (0, 1) if np.any(y == label)]
    return float(np.mean(recalls))


def learn_threshold(values, y):
    """Best (threshold, direction) over candidate midpoints; direction 'ge' means correct if value >= t."""
    keep = np.isfinite(values)
    values, y = values[keep], y[keep]
    unique = np.unique(values)
    if len(unique) < 2 or len(np.unique(y)) < 2:
        return None
    best = None
    for threshold in (unique[:-1] + unique[1:]) / 2:
        for direction in ("ge", "le"):
            predicted = (values >= threshold) if direction == "ge" else (values <= threshold)
            score = _balanced_accuracy(y, predicted.astype(int))
            if best is None or score > best[0]:
                best = (score, float(threshold), direction)
    return {"threshold": best[1], "direction": best[2], "train_balanced_accuracy": best[0]}


class RulesModel:
    """predict_proba = fraction of evaluable rules passed; a NaN feature skips its rule."""

    threshold = 1.0

    def __init__(self, features):
        self.features = tuple(features)
        self.rules = {}

    def fit(self, X, y):
        y = np.asarray(y, dtype=int)
        self.rules = {}
        for name in self.features:
            rule = learn_threshold(X[name].to_numpy(dtype=float), y)
            if rule is not None:
                self.rules[name] = rule
        return self

    def predict_proba_correct(self, X):
        passed = np.zeros(len(X))
        evaluated = np.zeros(len(X))
        for name, rule in self.rules.items():
            values = X[name].to_numpy(dtype=float)
            finite = np.isfinite(values)
            ok = values >= rule["threshold"] if rule["direction"] == "ge" else values <= rule["threshold"]
            passed += finite & ok
            evaluated += finite
        with np.errstate(invalid="ignore"):
            # With no evaluable rule the rep is not flagged.
            return np.where(evaluated > 0, passed / np.maximum(evaluated, 1), 1.0)
