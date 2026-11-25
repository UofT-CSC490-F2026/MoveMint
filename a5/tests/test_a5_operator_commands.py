"""Operator entry points: command dispatch and failure isolation, without I/O to AWS/Docker."""

from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from a2.infra.scripts import publish_image, workflow
from a2.models import eval as evaluation, export, registry, train
from a2.demo import server


@pytest.mark.parametrize("target,skip", [("clinical", False), ("workflow", False), ("workflow", True)])
def test_image_publish_smokes_before_push_and_pins_digest(monkeypatch, tmp_path, target, skip):
    monkeypatch.setattr(publish_image, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a2/infra/envs/dev").mkdir(parents=True)
    commands = Mock(side_effect=[{"repository_url": {"value": "registry.example/repo"}, "region": {"value": "test-region"}},
                                 {"imageDetails": [{"imageDigest": "sha256:measured"}]}])
    monkeypatch.setattr(publish_image, "command_json", commands)
    run = Mock(); monkeypatch.setattr(publish_image.subprocess, "run", run)
    monkeypatch.setattr(publish_image.subprocess, "check_output", Mock(side_effect=["test-socket", b"test-only-token"]))
    publish_image.main(["--target", target] + (["--skip-build"] if skip else []))
    calls = [call.args[0] for call in run.call_args_list]
    assert any("build" in args for args in calls) == (not skip)
    assert any("/app/smoke.py" in args for args in calls) == (target == "workflow")
    assert "push" in calls[-1]
    # The temporary Docker auth directory is removed even though publication was mocked.
    auth_directory = Path(calls[-1][2])
    assert not auth_directory.exists()
    filename = "release.auto.tfvars" if target == "clinical" else "workflow.auto.tfvars"
    assert "registry.example/repo@sha256:measured" in (tmp_path / "a2/infra/envs/dev" / filename).read_text()


def test_failed_image_smoke_never_pushes_or_changes_release(monkeypatch, tmp_path):
    monkeypatch.setattr(publish_image, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(publish_image, "command_json", Mock(return_value={
        "repository_url": {"value": "registry/repo"}, "region": {"value": "test"}}))
    run = Mock(side_effect=subprocess.CalledProcessError(1, "smoke"))
    monkeypatch.setattr(publish_image.subprocess, "run", run)
    credentials = Mock(); monkeypatch.setattr(publish_image.subprocess, "check_output", credentials)
    with pytest.raises(subprocess.CalledProcessError): publish_image.main(["--target", "workflow", "--skip-build"])
    credentials.assert_not_called()
    assert not (tmp_path / "a2/infra/envs/dev/workflow.auto.tfvars").exists()


@pytest.mark.parametrize("dataset,flags", [("clinical", []), ("youtube", ["--manifest", "manifest.json"]),
    ("gold", ["--silver-runs", "silver-run", "--fresh-split"]), ("frontend", ["--fresh-baselines"]),
    ("training", ["--gold-run", "gold-run", "--experiment", "config.json"])])
def test_workflow_prepare_dispatches_and_writes_request(monkeypatch, tmp_path, dataset, flags):
    monkeypatch.setattr(workflow, "environment_storage", lambda env: nullcontext(SimpleNamespace()))
    monkeypatch.setattr(workflow, "aws_client", Mock())
    monkeypatch.setattr(workflow, "accepted_reference", Mock(return_value={"pinned": True}))
    for name in ("prepare_clinical_inputs", "prepare_youtube_inputs", "prepare_frontend_inputs", "prepare_training_inputs"):
        monkeypatch.setattr(workflow, name, Mock(return_value={"source": "local"}))
    prepare = Mock(return_value={"dataset": dataset, "run_id": "test"})
    monkeypatch.setattr(workflow, "prepare", prepare)
    monkeypatch.setattr(workflow, "prepare_gold", prepare)
    request = tmp_path / "nested/request.json"
    workflow.main(["prepare", dataset, "--run-id", "test", "--request-file", str(request), *flags])
    assert json.loads(request.read_text())["dataset"] == dataset
    prepare.assert_called_once()


@pytest.mark.parametrize("state", ["SUCCEEDED", "FAILED"])
def test_workflow_start_waits_then_returns_correct_exit(monkeypatch, tmp_path, state):
    monkeypatch.setattr(workflow, "environment_storage", lambda env: nullcontext(None))
    monkeypatch.setattr(workflow, "aws_client", Mock())
    monkeypatch.setattr(workflow, "workflow_settings", Mock(return_value={}))
    monkeypatch.setattr(workflow, "start", Mock(return_value="execution"))
    monkeypatch.setattr(workflow, "status", Mock(side_effect=[{"status": "RUNNING"}, {"status": state}]))
    sleep = Mock(); monkeypatch.setattr(workflow.time, "sleep", sleep)
    request = tmp_path / "request.json"; request.write_text('{"dataset":"clinical"}')
    if state == "FAILED":
        with pytest.raises(SystemExit) as error: workflow.main(["start", "--request-file", str(request), "--wait"])
        assert error.value.code == 1
    else: workflow.main(["start", "--request-file", str(request), "--wait"])
    sleep.assert_called_once_with(5)


def test_workflow_status_does_not_start_an_execution(monkeypatch):
    monkeypatch.setattr(workflow, "environment_storage", lambda env: nullcontext(None))
    monkeypatch.setattr(workflow, "aws_client", Mock())
    monkeypatch.setattr(workflow, "status", Mock(return_value={"status": "RUNNING"}))
    launch = Mock(); monkeypatch.setattr(workflow, "start", launch)
    workflow.main(["status", "execution"]); launch.assert_not_called()


def test_demo_server_closes_on_keyboard_interrupt(monkeypatch):
    fake = Mock(); fake.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(server, "DemoServer", Mock(return_value=fake))
    config = SimpleNamespace(landing_uri="test-only")
    monkeypatch.setattr(server.FrontendConfig, "load", Mock(return_value=config))
    assert server.main(["--port", "0"]) == 0
    fake.server_close.assert_called_once()


def test_export_cli_writes_supported_model_and_rejects_unsupported(monkeypatch, tmp_path):
    card = {"reference": {"method": "gold"}, "model_id": "candidate", "model_name": "rules_v1"}
    model = SimpleNamespace(name="rules_v1", threshold=.5, estimator=SimpleNamespace(rules={}))
    monkeypatch.setattr(registry, "load_model", Mock(return_value=(model, card, tmp_path)))
    assert export.main([]) == 0
    assert json.loads((tmp_path / "export.json").read_text())["model_id"] == "candidate"
    model.name = "unsupported"
    assert export.main(["--out", str(tmp_path / "unsupported.json")]) == 1
    assert not (tmp_path / "unsupported.json").exists()


@pytest.mark.parametrize("registered", [False, True])
def test_training_cli_writes_candidate_only_when_enabled(monkeypatch, tmp_path, registered):
    from a2.models.experiment import Experiment
    from dataclasses import replace
    config = replace(Experiment(), save_model=registered)
    monkeypatch.setattr(train, "load_experiment", Mock(return_value=config))
    monkeypatch.setattr(train, "resolve_gold_run", Mock(return_value=tmp_path))
    monkeypatch.setattr(train, "load_gold", Mock(return_value=object()))
    report = {"selected": {"model_name": "logreg", "feature_set": "relative_only", "run_id": "candidate"}}
    def run(*args, fitted_out, **kwargs): fitted_out["candidate"] = "fitted"; return [], report
    monkeypatch.setattr(train, "run_training", run)
    monkeypatch.setattr(train, "write_outputs", Mock(return_value={"predictions": tmp_path / "predictions.parquet"}))
    save = Mock(return_value=tmp_path / "candidate"); monkeypatch.setattr(registry, "save_model", save)
    assert train.main([]) == 0
    assert save.call_count == int(registered)
    monkeypatch.setattr(train, "load_gold", Mock(side_effect=ValueError("invalid source")))
    assert train.main([]) == 1


@pytest.mark.parametrize("register,found,comparison,expected", [
    (False, False, False, 0), (True, False, True, 1), (True, True, False, 1), (True, True, True, 0)])
def test_evaluation_cli_enforces_registration_prerequisites(monkeypatch, tmp_path, register, found, comparison, expected):
    monkeypatch.setattr(evaluation, "latest_predictions", Mock(return_value=tmp_path / "predictions.parquet"))
    result = {"timestamp": "test", **({"comparison": {"gate": {"passed": True}}} if comparison else {})}
    monkeypatch.setattr(evaluation, "run_evaluation", Mock(return_value=result))
    monkeypatch.setattr(evaluation, "find_by_predictions", Mock(return_value=tmp_path if found else None))
    monkeypatch.setattr(evaluation, "read_card", Mock(return_value={"model_id": "candidate", "status": "candidate"}))
    monkeypatch.setattr(evaluation, "write_outputs", Mock(return_value={"report": tmp_path / "report.json"}))
    promote = Mock(return_value={"model_id": "candidate", "status": "registered"})
    monkeypatch.setattr(evaluation, "register", promote)
    assert evaluation.main(["--register"] if register else ["--no-baseline"]) == expected
    assert promote.call_count == int(register and expected == 0)
