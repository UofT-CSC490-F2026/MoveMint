"""Configuration and CLI checks that do not require sensor/Arrow dependencies."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from a2.pipelines.config import PipelineConfig, PROJECT_ROOT
from a2.pipelines.run import main, run_pipeline


class LocalRunnerTests(unittest.TestCase):
    def test_checked_in_local_settings(self):
        config = PipelineConfig.load(environ={})
        self.assertEqual(config.input_uri, str(PROJECT_ROOT / "a2/data/sample-raw-data/UI-PRMD/Segmented"))
        self.assertEqual(config.output_uri, str(PROJECT_ROOT / "a2/data/processed/ui-prmd"))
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

    def test_invalid_settings_and_run_id(self):
        env = {"PIPELINE_INPUT_URI": "raw", "PIPELINE_OUTPUT_URI": "silver"}
        for extra in ({"PIPELINE_SAMPLE_RATE_HZ": "nan"}, {"PIPELINE_SOURCE_UNIT": "in"},
                      {"PIPELINE_SEGMENTED": "maybe"}, {"PIPELINE_INPUT_URI": ""}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                PipelineConfig.load(None, environ={**env, **extra})
        with self.assertRaisesRegex(ValueError, "Run ID"):
            run_pipeline(PipelineConfig.load(environ={}), run_id="../escape")

    def test_cli_failure_returns_nonzero(self):
        with patch.dict(os.environ, {}, clear=True), self.assertLogs("movemint.pipeline", level="ERROR"):
            self.assertEqual(main(["--env-only"]), 1)


if __name__ == "__main__":
    unittest.main()
