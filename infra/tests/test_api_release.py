import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from infra.scripts import deploy_api, publish_api_image


class ApiReleaseTest(unittest.TestCase):
    def test_release_file_pins_the_digest_and_names_every_model(self):
        text = publish_api_image.release_text("api-1", "repo@sha256:" + "a" * 64, {
            "sit_to_stand": "artifacts/kinecal-v4/model.joblib", "side_leg_raise": "artifacts/leg-s2/model.joblib"})
        self.assertIn('api_image = "repo@sha256:' + "a" * 64 + '"', text)
        self.assertIn("sit_to_stand=artifacts/kinecal-v4/model.joblib", text)
        self.assertIn("side_leg_raise=artifacts/leg-s2/model.joblib", text)

    def test_the_default_model_is_the_pinned_releases_sit_to_stand(self):
        with tempfile.TemporaryDirectory() as directory:
            release = Path(directory) / "api.auto.tfvars"
            release.write_text(publish_api_image.release_text("api-1", "repo@sha256:" + "a" * 64, {
                "sit_to_stand": "artifacts/kinecal-v4/model.joblib", "side_leg_raise": "artifacts/leg/model.joblib"}))
            self.assertEqual(publish_api_image.pinned_model(release), Path("artifacts/kinecal-v4/model.joblib"))
            self.assertIsNone(publish_api_image.pinned_model(Path(directory) / "missing.tfvars"))

    def test_models_are_staged_with_a_registry_of_the_copies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "artifacts/arm").mkdir(parents=True)
            (root / "artifacts/arm/model.joblib").write_bytes(b"arm")
            (root / "sts.joblib").write_bytes(b"sts")
            registry = root / "exercise_models.json"
            registry.write_text(json.dumps({"shoulder_abduction": "artifacts/arm/model.joblib"}))
            build = root / "build"
            (build / "stale").mkdir(parents=True)  # left from an earlier build: removed
            sources = publish_api_image.stage_models(root / "sts.joblib", registry, build)
            self.assertEqual(sources, {"sit_to_stand": root / "sts.joblib",
                                       "shoulder_abduction": root / "artifacts/arm/model.joblib"})
            self.assertEqual((build / "model.joblib").read_bytes(), b"sts")
            self.assertEqual((build / "shoulder_abduction/model.joblib").read_bytes(), b"arm")
            self.assertEqual(json.loads((build / "exercise_models.json").read_text()),
                             {"shoulder_abduction": "shoulder_abduction/model.joblib"})
            self.assertFalse((build / "stale").exists())

    def test_a_missing_registry_model_stops_the_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sts.joblib").write_bytes(b"sts")
            registry = root / "exercise_models.json"
            registry.write_text(json.dumps({"side_leg_raise": "artifacts/missing/model.joblib"}))
            with self.assertRaises(FileNotFoundError):
                publish_api_image.stage_models(root / "sts.joblib", registry, root / "build")
            self.assertFalse((root / "build").exists())  # nothing staged

    def test_running_executions_cover_only_movemint_machines(self):
        def fake(*args, **_):
            if "list-state-machines" in args:
                return {"stateMachines": [{"name": "movemint-prod-training", "stateMachineArn": "arn:t"},
                                          {"name": "someone-else", "stateMachineArn": "arn:x"}]}
            self.assertIn("arn:t", args)
            return {"executions": [{"name": "train-sts-009"}]}

        with mock.patch.object(deploy_api, "command_json", side_effect=fake):
            self.assertEqual(deploy_api.running_executions("us-east-2"), ["movemint-prod-training/train-sts-009"])

    def test_deploy_refuses_while_training_runs(self):
        app = {"cognito": {"region": "us-east-2"}, "instance_id": "i-1", "url": "https://d.example"}
        with mock.patch.object(deploy_api, "command_json", return_value=app), \
                mock.patch.object(deploy_api, "running_executions", return_value=["movemint-prod-training/t"]), \
                mock.patch("builtins.print"):
            with self.assertRaises(SystemExit) as stopped:
                deploy_api.main([])
        self.assertIn("Not deploying", str(stopped.exception))

    def test_post_deploy_checks_need_the_database_models_and_sign_in(self):
        app = {"cognito": {"region": "us-east-2", "user_pool_id": "pool"}, "instance_id": "i-1",
               "url": "https://d.example"}
        passed = {"Status": "Success", "StandardOutputContent":
                  '{"ok": true, "command": "current", "revision": "0022"}\nsmoke ok: {"sit_to_stand": "v4"}\n'}
        pages = {"https://d.example/api/health": (200, '{"ok": true}'),
                 "https://cognito-idp.us-east-2.amazonaws.com/pool/.well-known/jwks.json": (200, '{"keys": [{}]}')}
        with mock.patch.object(deploy_api, "run_shell", return_value=passed), \
                mock.patch.object(deploy_api, "get", side_effect=pages.get), \
                mock.patch("builtins.print") as printed:
            deploy_api.check_live(app)
        self.assertIn("database revision 0022", printed.call_args.args[0])

        failed = {"Status": "Failed", "StandardOutputContent": "", "StandardErrorContent": "AssertionError: side_leg_raise"}
        with mock.patch.object(deploy_api, "run_shell", return_value=failed), \
                mock.patch.object(deploy_api, "get", side_effect=pages.get):
            with self.assertRaises(SystemExit) as stopped:
                deploy_api.check_live(app)
        self.assertIn("side_leg_raise", str(stopped.exception))


if __name__ == "__main__":
    unittest.main()
