"""Configuration, runner, and CLI checks."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline.shared.config import PipelineConfig, PROJECT_ROOT
from data_pipeline.clinical import main, run_pipeline


class LocalRunnerTests(unittest.TestCase):
    def test_project_root_is_the_repository_root(self):
        # PROJECT_ROOT counts folders up from config.py, so a move that changes its depth breaks it.
        for name in ("data_pipeline", "infra", "exercises", "form-analysis-model"):
            self.assertTrue((PROJECT_ROOT / name).is_dir(), name)

    def test_checked_in_local_settings(self):
        config = PipelineConfig.load(environ={})
        self.assertEqual(config.input_uri, str(PROJECT_ROOT / "data/sample-raw-data/UI-PRMD/Segmented"))
        self.assertEqual(config.output_uri, str(PROJECT_ROOT / "data/sample-clean-data"))
        self.assertEqual(config.source_unit, "cm")
        self.assertEqual(config.sample_rate_hz, 30)
        self.assertTrue(config.segmented)

    def test_environment_overrides_and_uri_preservation(self):
        config = PipelineConfig.load(environ={"PIPELINE_INPUT_URI": "s3://raw/ui-prmd",
                                              "PIPELINE_OUTPUT_URI": "s3://silver/poses",
                                              "PIPELINE_SEGMENTED": "true"})
        self.assertEqual(config.input_uri, "s3://raw/ui-prmd")
        self.assertEqual(config.output_uri, "s3://silver/poses")
        self.assertTrue(config.segmented)

    def test_literal_quotes_and_relative_paths(self):
        with tempfile.TemporaryDirectory() as root:
            config_file = Path(root) / "settings.env"
            config_file.write_text('# comment\nPIPELINE_INPUT_URI="raw data"\n'
                                   "PIPELINE_OUTPUT_URI='silver'\nOTHER_SETTING=unused\n")
            config = PipelineConfig.load(config_file, environ={})
            self.assertEqual(config.input_uri, str(PROJECT_ROOT / "raw data"))
            self.assertEqual(config.output_uri, str(PROJECT_ROOT / "silver"))

    def test_invalid_settings(self):
        env = {"PIPELINE_INPUT_URI": "raw", "PIPELINE_OUTPUT_URI": "silver"}
        for extra in ({"PIPELINE_SAMPLE_RATE_HZ": "nan"}, {"PIPELINE_SOURCE_UNIT": "in"},
                      {"PIPELINE_SEGMENTED": "maybe"}, {"PIPELINE_INPUT_URI": ""}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                PipelineConfig.load(None, environ={**env, **extra})

    def test_runner_passes_config_to_writer(self):
        config = PipelineConfig.load(environ={})
        with patch("data_pipeline.adapters.ui_prmd.UIPRMDMapper") as mapper_class:
            mapper = mapper_class.return_value
            paths = run_pipeline(config)
            mapper_class.assert_called_once_with(config.input_uri, source_unit=config.source_unit,
                                                 sample_rate_hz=config.sample_rate_hz, segmented=config.segmented)
            mapper.write_parquet.assert_called_once_with(config=config)
            self.assertIs(paths, mapper.write_parquet.return_value)

    def test_cli_failure_returns_nonzero(self):
        with patch.dict(os.environ, {}, clear=True), self.assertLogs("movemint.pipeline", level="ERROR"):
            self.assertEqual(main(["--env-only"]), 1)

    def test_leg_raise_cli_passes_exercise_selection(self):
        with patch("data_pipeline.clinical.run_pipeline") as run:
            self.assertEqual(main(["raw", "--exercise", "standing_straight_leg_raise", "--segmented"]), 0)
        self.assertEqual(run.call_args.kwargs, {"exercise": "standing_straight_leg_raise"})

    def test_cli_paths_override_environment_and_config(self):
        env = {"PIPELINE_INPUT_URI": "env-input", "PIPELINE_OUTPUT_URI": "env-output"}
        with patch.dict(os.environ, env, clear=True), patch("data_pipeline.clinical.run_pipeline") as run:
            self.assertEqual(main(["raw data", "--output", "new-output", "--source-unit", "mm",
                                   "--sample-rate-hz", "60", "--no-segmented"]), 0)
        config = run.call_args.args[0]
        self.assertEqual(config.input_uri, str(PROJECT_ROOT / "raw data"))
        self.assertEqual(config.output_uri, str(PROJECT_ROOT / "new-output"))
        self.assertEqual(config.source_unit, "mm")
        self.assertEqual(config.sample_rate_hz, 60)
        self.assertFalse(config.segmented)

    def test_explicit_paths_work_without_config_or_environment(self):
        with patch.dict(os.environ, {}, clear=True), patch("data_pipeline.clinical.run_pipeline") as run:
            self.assertEqual(main(["raw", "--output", "silver", "--env-only", "--segmented"]), 0)
        self.assertEqual(run.call_args.args[0].input_uri, str(PROJECT_ROOT / "raw"))
        self.assertTrue(run.call_args.args[0].segmented)

    def test_invalid_cli_setting_does_not_run_pipeline(self):
        with patch("data_pipeline.clinical.run_pipeline") as run, self.assertLogs("movemint.pipeline", level="ERROR"):
            self.assertEqual(main(["raw", "--sample-rate-hz", "nan"]), 1)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
