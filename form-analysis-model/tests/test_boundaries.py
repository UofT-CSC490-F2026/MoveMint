"""Verify storage, optional-dependency and public compatibility boundaries."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import pyarrow as pa
import pyarrow.parquet as pq

from form_analysis.artifacts import load_model
from form_analysis.errors import FeedbackError
from form_analysis.findings import collect_findings
from form_analysis.model import FormModel
from form_analysis.movement_data import main as build_main
from form_analysis.paths import PACKAGE_ROOT
from form_analysis.session_data import load_session_features


class BoundaryTests(unittest.TestCase):
    def test_artifact_loader_accepts_established_pickle_path_and_rejects_wrong_type_or_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.joblib"
            model = FormModel("logistic", None)
            joblib.dump(model, path)
            restored = load_model(path)
            self.assertIsInstance(restored, FormModel)
            self.assertEqual(type(restored).__module__, "form_analysis.model")
            for invalid in ({"name": "logistic"}, FormModel("logistic", None, feature_set_version="future")):
                joblib.dump(invalid, path)
                with self.assertRaisesRegex(ValueError, "unsupported model artifact"):
                    load_model(path)

    def test_session_join_preserves_precision_nulls_and_records_without_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = [
                {"recording_id": "session", "rep_index": 0, "knee_rom_deg": 80.123456789},
                {"recording_id": "session", "rep_index": 1, "knee_rom_deg": None},
            ]
            observations = [{"recording_id": "session", "rep_index": 0, "standing_knee_deg": None}]
            features = root / "features.parquet"
            movement = root / "movement.parquet"
            pq.write_table(pa.Table.from_pylist(rows), features)
            pq.write_table(pa.Table.from_pylist(observations), movement)
            paths = {"session_rep_features": features}
            self.assertEqual(load_session_features(paths), rows)
            paths["movement_features"] = movement
            expected = [{**rows[0], "standing_knee_deg": None}, rows[1]]
            self.assertEqual(load_session_features(paths), expected)

    def test_invalid_finding_containers_raise_displayable_domain_errors(self):
        for prediction in (
            {"findings": None},
            {"movement_findings": "not a list"},
            {"flagged_joint_groups": [None]},
            {"flagged_joint_groups": [{"supporting_features": [None]}]},
            {"findings": [{"feature": "knee_rom_ratio_to_baseline", "comparison": []}]},
        ):
            with self.subTest(prediction=prediction), self.assertRaises(FeedbackError):
                collect_findings(prediction)

    def test_local_coaching_imports_and_runs_without_sdk_or_dotenv(self):
        script = (
            "import json, sys; "
            f"sys.path.insert(0, {str(PACKAGE_ROOT)!r}); "
            "sys.modules['openai'] = None; sys.modules['dotenv'] = None; "
            "from form_analysis.llm_feedback import generate_feedback; "
            "print(json.dumps(generate_feedback({'status': 'insufficient_data'})))"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", script], cwd=PACKAGE_ROOT,
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout)["status"], "local")

    def test_builder_help_does_not_read_latest_or_require_a_dataset(self):
        with patch("form_analysis.movement_data.latest_gold_run", side_effect=AssertionError("Unexpected read")):
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
                build_main(["--help"])
        self.assertEqual(result.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
