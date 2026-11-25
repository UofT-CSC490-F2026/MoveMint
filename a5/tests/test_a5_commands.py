"""CLI contracts and immutable sidecar output: mock only expensive boundaries."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from form_analysis import movement_data, paths
from form_analysis.errors import FeedbackError
from a2.pipelines.tests.gold_fixtures import write_silver
from a2.pipelines.gold import run_gold
from a2.pipelines.shared.config import GoldConfig

ROOT = Path(__file__).resolve().parents[2]


def command(name):
    spec = importlib.util.spec_from_file_location(f"a5_command_{name}", ROOT / "form-analysis-model" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_training_cli_options_and_failures(monkeypatch, tmp_path):
    cli = command("train")
    fit = Mock(return_value={"selected_model": "logistic"})
    monkeypatch.setattr(cli, "train", fit)
    monkeypatch.setattr(cli, "latest_gold_run", lambda: tmp_path / "gold")
    assert cli.main(["--output", str(tmp_path / "model"), "--seed", "42"]) == 0
    assert fit.call_args.kwargs["seed"] == 42
    assert cli.main(["--seed", "-1"]) == 1
    fit.side_effect = ValueError("missing training classes")
    assert cli.main(["--gold-run", str(tmp_path)]) == 1


def test_feedback_cli_dry_run_success_and_dependency_error(monkeypatch, tmp_path, capsys):
    cli = command("feedback")
    source = tmp_path / "prediction.json"
    source.write_text('{"predicted_correct": true}', encoding="utf-8")
    monkeypatch.setattr(cli, "collect_findings", lambda prediction: [])
    assert cli.main(["--input", str(source), "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    monkeypatch.setattr(cli.FeedbackConfig, "load", lambda path: None)
    remote = Mock(return_value={"status": "generated"})
    monkeypatch.setattr(cli, "generate_feedback", remote)
    assert cli.main(["--input", str(source)]) == 0
    remote.side_effect = ImportError("optional SDK missing")
    assert cli.main(["--input", str(source)]) == 1
    source.write_text("{", encoding="utf-8")
    assert cli.main(["--input", str(source)]) == 1


@pytest.mark.parametrize("error", [FeedbackError("invalid coaching"), ImportError("SDK missing")])
def test_predict_retains_classification_when_coaching_fails(monkeypatch, tmp_path, capsys, error):
    from form_analysis import llm_feedback
    cli = command("predict")
    monkeypatch.setattr(cli, "load_model", lambda path: SimpleNamespace(predict=lambda *args, **kw: {"predicted_correct": False}))
    monkeypatch.setattr(llm_feedback, "generate_feedback", Mock(side_effect=error))
    source = tmp_path / "input.json"
    source.write_text('{"rep": {}, "calibration": []}', encoding="utf-8")
    assert cli.main(["--model", "trusted.joblib", "--input", str(source), "--llm"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["predicted_correct"] is False and result["llm_feedback"]["status"] == "error"


def test_latest_gold_resolves_only_on_demand(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "ROOT", tmp_path)
    directory = tmp_path / "a2/data/gold"
    directory.mkdir(parents=True)
    (directory / "LATEST").write_text("frozen-run\n", encoding="utf-8")
    assert paths.latest_gold_run() == directory / "frozen-run"


def test_movement_sidecar_preserves_frozen_tables_and_hashes_inputs(tmp_path):
    silver = tmp_path / "silver"
    write_silver(silver, "lab", n_participants=4, reps=4)
    gold = run_gold(GoldConfig(str(silver), str(tmp_path / "gold"), 490, 2))
    directory = Path(gold["rep_features"]).parent
    output = tmp_path / "movement"
    assert movement_data.build(directory, silver, output) == 16
    for name in movement_data.FROZEN_TABLES:
        assert (output / name).read_bytes() == (directory / name).read_bytes()
    table = pq.read_table(output / "movement_features.parquet")
    assert table.num_rows == 16
    provenance = json.loads((output / "movement-provenance.json").read_text())
    assert len(provenance["inputs"]) == 2
    assert all(len(row["sha256"]) == 64 for row in provenance["inputs"])
    with pytest.raises(ValueError, match="overwrite"):
        movement_data.build(directory, silver, output)


def test_movement_sidecar_missing_keys_fails_before_output_creation(monkeypatch, tmp_path):
    import pandas as pd
    silver = tmp_path / "silver"
    (silver / "unannotated").mkdir(parents=True)
    empty = silver / "empty"
    empty.mkdir()
    pq.write_table(pa.Table.from_pylist([], schema=pa.schema([("recording_id", pa.string()), ("rep_index", pa.int32())])), empty / "rep_annotations.parquet")
    monkeypatch.setattr(movement_data, "load_gold", lambda path: pd.DataFrame({"recording_id": ["missing"], "rep_index": [0]}))
    output = tmp_path / "output"
    with pytest.raises(ValueError, match="exactly"):
        movement_data.build(tmp_path, silver, output)
    assert not output.exists()


def test_movement_cli_reports_success_and_failure(monkeypatch, tmp_path, capsys):
    build = Mock(return_value=5)
    monkeypatch.setattr(movement_data, "build", build)
    monkeypatch.setattr(movement_data, "latest_gold_run", lambda: tmp_path)
    assert movement_data.main(["--output", str(tmp_path / "out")]) == 0
    assert "5 movement feature rows" in capsys.readouterr().out
    build.side_effect = ValueError("invalid keys")
    assert movement_data.main(["--gold-run", str(tmp_path), "--output", str(tmp_path / "out")]) == 1
