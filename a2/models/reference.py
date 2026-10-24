"""Person reference ("calibration") reps and the person-relative features computed from them.

Gold's relative columns compare each rep with the person's first 3 usable reps, whatever their
label (gold never reads labels). When a video demonstrates mistakes, those first reps can be
incorrect, so the reference itself is wrong. The ``correct_loo`` method rebuilds the relative
features in training from reps that are known to be correct:

- the reference for a rep is up to ``N_REFERENCE_REPS`` *other* usable correct reps of the same
  person, taken in (recording_id, rep_index) order, the stand-in for time order;
- reps from the same camera view are preferred; if the person has no other correct rep in that
  view, their other correct reps from any view are used;
- a rep never belongs to its own reference ("leave one out"), so correct reps can still be scored.

This mirrors the app: a user records a few reps as instructed (the calibration step), and later
reps are compared with them. ``reference_values`` and ``relative_features`` are plain functions
so the app can compute the same numbers from its calibration reps.
"""

import numpy as np
import pandas as pd


N_REFERENCE_REPS = 3
# Gold columns the reference is taken from, and the relative columns rebuilt from them.
REFERENCE_SOURCES = ("knee_rom_deg", "rep_duration_ms", "trunk_lean_max_deg", "knee_asymmetry_max_deg")
RELATIVE_COLUMNS = ("knee_rom_ratio_to_baseline", "rep_duration_ratio_to_baseline", "knee_rom_pct_of_person_max",
                    "trunk_lean_delta_deg", "knee_asymmetry_delta_deg")
METHODS = ("gold", "correct_loo")


def _median(values):
    values = [float(v) for v in values if v is not None and np.isfinite(v)]
    return float(np.median(values)) if values else None


def reference_values(reps):
    """Reference numbers from a list of reference reps (dicts with the REFERENCE_SOURCES keys)."""
    roms = [float(r["knee_rom_deg"]) for r in reps
            if r.get("knee_rom_deg") is not None and np.isfinite(r["knee_rom_deg"])]
    return {
        "n_reps": len(reps),
        "knee_rom_ref_deg": _median(r.get("knee_rom_deg") for r in reps),
        "knee_rom_max_ref_deg": max(roms) if roms else None,
        "rep_duration_ref_ms": _median(r.get("rep_duration_ms") for r in reps),
        "trunk_lean_ref_deg": _median(r.get("trunk_lean_max_deg") for r in reps),
        "knee_asymmetry_ref_deg": _median(r.get("knee_asymmetry_max_deg") for r in reps),
    }


def relative_features(rep, reference):
    """The five baseline-relative features of one rep against a reference; None where undefined."""
    def value(name):
        v = rep.get(name)
        return None if v is None or not np.isfinite(v) else float(v)

    def ratio(v, ref, scale=1.0):  # same rule as gold: no ratio against a zero or missing reference
        return None if v is None or not ref else v / ref * scale

    def delta(v, ref):
        return None if v is None or ref is None else v - ref

    rom = value("knee_rom_deg")
    return {
        "knee_rom_ratio_to_baseline": ratio(rom, reference["knee_rom_ref_deg"]),
        "rep_duration_ratio_to_baseline": ratio(value("rep_duration_ms"), reference["rep_duration_ref_ms"]),
        "knee_rom_pct_of_person_max": ratio(rom, reference["knee_rom_max_ref_deg"], 100.0),
        "trunk_lean_delta_deg": delta(value("trunk_lean_max_deg"), reference["trunk_lean_ref_deg"]),
        "knee_asymmetry_delta_deg": delta(value("knee_asymmetry_max_deg"), reference["knee_asymmetry_ref_deg"]),
    }


def _reference_reps(row, correct):
    """Other correct reps of the person: same view first, else any view."""
    others = correct[(correct["participant_id"] == row["participant_id"])
                     & (correct["exercise_id"] == row["exercise_id"])
                     & ~((correct["recording_id"] == row["recording_id"]) & (correct["rep_index"] == row["rep_index"]))]
    same_view = others[others["camera_view"].fillna("unknown") == (row["camera_view"] or "unknown")]
    chosen, scope = (same_view, "same_view") if len(same_view) else (others, "any_view")
    if chosen.empty:
        return [], "none"
    chosen = chosen.sort_values(["recording_id", "rep_index"]).head(N_REFERENCE_REPS)
    return chosen[list(REFERENCE_SOURCES)].to_dict("records"), scope


def apply_reference(data, method="correct_loo"):
    """Return a copy of usable gold rows (with ``y``) whose relative columns use ``method``.

    Adds ``reference_scope``: ``same_view``, ``any_view`` or ``none`` (no other correct rep, so the
    relative features are NULL), or ``gold`` when the gold columns are kept.
    """
    if method not in METHODS:
        raise ValueError(f"unknown reference method {method!r}; expected one of {METHODS}")
    data = data.copy()
    if method == "gold":
        data["reference_scope"] = "gold"
        return data
    correct = data[data["y"] == 1]
    scopes, rebuilt = [], []
    for row in data.to_dict("records"):
        reps, scope = _reference_reps(row, correct)
        scopes.append(scope)
        rebuilt.append(relative_features(row, reference_values(reps)) if reps
                       else dict.fromkeys(RELATIVE_COLUMNS))
    rebuilt = pd.DataFrame(rebuilt, index=data.index, columns=list(RELATIVE_COLUMNS)).astype(float)
    data[list(RELATIVE_COLUMNS)] = rebuilt
    data["reference_scope"] = scopes
    return data
