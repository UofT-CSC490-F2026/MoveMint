"""Risk-based unit tests for a2.models.train (Part Four).

Numerical assertions use hand-computable inputs. A deterministic model records
the fitting boundary; metrics, selection, calibration and serialization stay real.
No tests load the project's participant data or call cloud services.
"""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from a2.models import train
from a2.models.experiment import Experiment


def experiment(**changes):
    return replace(Experiment(), train_datasets=None, reference="gold",
        feature_sets=("relative_only",), models=("logreg",), source_shares=None,
        threshold={"policy": "fixed", "value": .5},
        selection={"metric_source": None, "eligible_feature_sets": ["relative_only"],
                   "false_alarm_source": None}, **changes)


def dataset():
    rows = []
    for person in range(4):
        for rep in range(4):
            rows.append(dict(participant_id=f"p{person}", recording_id=f"r{person}", rep_index=rep,
                exercise_id="sit_to_stand", split_role="test" if person == 3 else "train_pool",
                cv_fold=None if person == 3 else person, source_dataset="lab", sensor="synthetic",
                camera_view="front", gold_run_id="gold-test", feature_set_version="fs_v1",
                y=rep % 2, probability=.1 + .2 * person + .05 * rep,
                **dict.fromkeys(train.RELATIVE_FEATURES, 1.0)))
    return pd.DataFrame(rows)


def recording_fit(calls):
    def fit(name, frame, columns, rule_features, seed, weights=None):
        calls.append(frame.copy(deep=True))
        return SimpleNamespace(threshold=.5, predict_proba_correct=lambda held: held.probability.to_numpy(),
                               explanation=lambda: {"standardized_coefficients": {"knee_rom_ratio_to_baseline": 1.0}})
    return fit


def combo(name="logreg", mean=.8, std=.1, false_alarm=.1, source="lab"):
    return dict(model_name=name, feature_set="relative_only", run_id=name,
                cv={"balanced_accuracy": {"mean": mean, "std": std}},
                cv_by_source={source: {"balanced_accuracy": {"mean": mean, "std": std}, "false_alarm_rate": false_alarm}})


def test_threshold_empty_has_documented_fallback():
    assert train.calibrate_threshold([], .2) == .5


def test_threshold_ties_never_exceed_false_alarm_budget():
    values = np.array([.1, .1, .4, .9])
    threshold = train.calibrate_threshold(values, .25)
    assert threshold == .1
    assert np.mean(values < threshold) <= .25  # equality predicts correct


@pytest.mark.parametrize("target, expected", [(0, .1), (1, .9), (.5, .4)])
def test_threshold_extremes_and_order_statistic(target, expected):
    assert train.calibrate_threshold([.9, .1, .4, .2], target) == expected


@pytest.mark.parametrize("target", [-.01, 1.01, np.nan, np.inf])
def test_threshold_invalid_budget_raises(target):
    with pytest.raises(ValueError, match="target_false_alarm"):
        train.calibrate_threshold([.2, .8], target)


@pytest.mark.parametrize("values", [[np.nan], [np.inf], [-.1], [1.1], [[.1, .2]]])
def test_threshold_invalid_probabilities_raise(values):
    with pytest.raises(ValueError, match="probabilit"):
        train.calibrate_threshold(values, .2)


def test_weights_disabled_preserves_legacy_unweighted_fit():
    assert train.sample_weights(dataset(), person_weighting=False, source_shares=None) is None


def test_weights_balance_unequal_person_rep_counts():
    frame = pd.DataFrame({"participant_id": ["a"] * 8 + ["b"] * 2,
                          "source_dataset": ["lab"] * 10, "y": [0, 1] * 5})
    weights = train.sample_weights(frame)
    assert weights.mean() == pytest.approx(1)
    assert weights[:8].sum() == pytest.approx(weights[8:].sum())
    assert weights[frame.y == 0].sum() == pytest.approx(weights[frame.y == 1].sum())


def test_weights_renormalize_absent_sources_and_keep_single_class_source_finite():
    frame = dataset()
    frame["y"] = 1
    weights = train.sample_weights(frame, source_shares={"absent": .8})
    assert np.isfinite(weights).all()
    assert weights.mean() == pytest.approx(1)


def test_weights_respect_explicit_source_share():
    frame = dataset()
    frame.loc[frame.participant_id == "p3", "source_dataset"] = "web"
    weights = train.sample_weights(frame, source_shares={"web": .25})
    assert weights[frame.source_dataset == "web"].sum() / weights.sum() == pytest.approx(.25)


def test_selection_ties_prefer_lower_variance_then_simpler_model():
    candidates = [combo("lightgbm", std=.2), combo("logreg", std=.1), combo("rules_v1", std=.1)]
    selected, _ = train.select_combo(candidates, experiment(), dataset())
    assert selected["model_name"] == "rules_v1"


def test_selection_enforces_active_false_alarm_limit_before_accuracy():
    config = replace(experiment(), selection={"eligible_feature_sets": ["relative_only"],
        "metric_source": "lab", "false_alarm_source": "lab", "max_false_alarm": .2, "min_correct_reps": 1})
    selected, explanation = train.select_combo([combo("logreg", .99, false_alarm=.3), combo("rules_v1", .7)], config, dataset())
    assert selected["model_name"] == "rules_v1"
    assert explanation["false_alarm_rule"]["active"]


def test_selection_all_fail_limit_reports_fallback():
    config = replace(experiment(), selection={"metric_source": "lab", "false_alarm_source": "lab",
        "max_false_alarm": .01, "min_correct_reps": 1})
    selected, explanation = train.select_combo([combo("logreg"), combo("rules_v1", .7)], config, dataset())
    assert selected["model_name"] == "logreg"
    assert "no eligible combo" in explanation["notes"][0]


def test_selection_missing_metric_source_uses_all_cv_participants():
    config = replace(experiment(), selection={"metric_source": "missing", "false_alarm_source": "missing",
        "min_correct_reps": 10, "max_false_alarm": .2})
    _, explanation = train.select_combo([combo()], config, dataset())
    assert "all participants" in explanation["ranked_on"]
    assert len(explanation["notes"]) == 2


def test_selection_empty_eligible_set_raises_clear_error():
    config = replace(experiment(), selection={"eligible_feature_sets": ["raw"]})
    with pytest.raises(ValueError, match="eligible"):
        train.select_combo([combo()], config, dataset())


def test_training_never_fits_test_or_held_out_participants_and_does_not_mutate_input():
    data = dataset()
    original = data.copy(deep=True)
    calls = []
    rows, report = train.run_training(data, experiment=experiment(), timestamp="depth", fit=recording_fit(calls))
    assert len(calls) == 4  # three held-out folds plus one final fit
    for fold, fitted in enumerate(calls[:3]):
        assert set(fitted.participant_id) == {"p0", "p1", "p2"} - {f"p{fold}"}
    assert set(calls[-1].participant_id) == {"p0", "p1", "p2"}
    assert sum(row["eval_role"] == "test" for row in rows) == 4
    assert report["n_reps"] == {"train_pool": 12, "fitted": 12, "test": 4}
    pd.testing.assert_frame_equal(data, original)


def test_threshold_calibration_excludes_own_fold_and_all_test_scores():
    data = dataset()
    config = replace(experiment(), threshold={"policy": "target_false_alarm", "value": .5,
        "target": 0, "source": None, "min_correct_reps": 1})
    rows, report = train.run_training(data, experiment=config, timestamp="depth", fit=recording_fit([]))
    for row in rows:
        calibration = data[(data.split_role == "train_pool") & (data.y == 1)]
        if row["eval_role"] == "cv_validation":
            calibration = calibration[calibration.cv_fold != row["cv_fold"]]
        assert row["threshold"] == pytest.approx(calibration.probability.min())
    changed = data.copy()
    changed.loc[changed.split_role == "test", "probability"] = .001
    _, other = train.run_training(changed, experiment=config, timestamp="depth", fit=recording_fit([]))
    assert other["combos"][0]["threshold_calibration"] == report["combos"][0]["threshold_calibration"]
    assert other["selected"] == report["selected"]


def test_training_fixed_nondefault_threshold_and_no_test_rows():
    config = replace(experiment(), threshold={"policy": "fixed", "value": .7})
    data = dataset().query("split_role == 'train_pool'")
    rows, report = train.run_training(data, experiment=config, fit=recording_fit([]))
    assert all(row["threshold"] == .7 for row in rows)
    assert report["combos"][0]["test"] == {}


def test_training_unknown_source_fails_before_any_fit():
    calls = []
    with pytest.raises(ValueError, match="train datasets"):
        train.run_training(dataset(), experiment=experiment(), train_datasets=["unknown"], fit=recording_fit(calls))
    assert calls == []


@pytest.mark.parametrize("kind", ["empty", "no_pool", "one_fold", "missing_fold", "participant_overlap"])
def test_training_invalid_partition_fails_before_any_fit(kind):
    data = dataset()
    if kind == "empty": data = data.iloc[:0]
    elif kind == "no_pool": data["split_role"] = "test"
    elif kind == "one_fold": data.loc[data.split_role == "train_pool", "cv_fold"] = 0
    elif kind == "missing_fold": data.loc[data.participant_id == "p0", "cv_fold"] = np.nan
    else: data.loc[data.participant_id == "p3", "participant_id"] = "p0"
    calls = []
    with pytest.raises(ValueError, match="training data|train_pool|fold|participant"):
        train.run_training(data, experiment=experiment(), fit=recording_fit(calls))
    assert calls == []


def test_write_outputs_refuses_overwrite_without_partial_writes(tmp_path):
    rows, report = train.run_training(dataset(), experiment=experiment(), timestamp="depth", fit=recording_fit([]))
    reports = tmp_path / "reports"
    reports.mkdir()
    existing = reports / "depth.md"
    existing.write_text("keep this", encoding="utf-8")
    with pytest.raises(FileExistsError):
        train.write_outputs(rows, report, tmp_path / "predictions", reports)
    assert existing.read_text(encoding="utf-8") == "keep this"
    assert not (tmp_path / "predictions/depth.parquet").exists()


def test_report_renders_missing_metrics_and_model_explanations():
    _, report = train.run_training(dataset(), experiment=experiment(), timestamp="depth", fit=recording_fit([]))
    markdown = train.render_markdown(report)
    assert "## Comparison" in markdown and "standardized coefficients" in markdown
    assert "## Caveats" in markdown and "depth" in markdown
    assert train._format(None) == "n/a"
    assert train._rate(None) == "n/a"


def test_training_numeric_string_folds_preserve_participant_isolation():
    data = dataset()
    data["cv_fold"] = data.cv_fold.map(lambda value: str(int(value)) if pd.notna(value) else None)
    calls = []
    rows, _ = train.run_training(data, experiment=experiment(), fit=recording_fit(calls))
    assert len(rows) == len(data)
    for fold, fitted in enumerate(calls[:3]):
        assert set(fitted.participant_id) == {"p0", "p1", "p2"} - {f"p{fold}"}
