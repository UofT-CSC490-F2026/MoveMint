import unittest
from unittest import mock

from infra.scripts import deploy_api, publish_api_image


class ApiReleaseTest(unittest.TestCase):
    def test_release_file_pins_the_digest_and_names_the_model(self):
        text = publish_api_image.release_text("api-1", "repo@sha256:" + "a" * 64, "artifacts/kinecal-v4/model.joblib")
        self.assertIn('api_image = "repo@sha256:' + "a" * 64 + '"', text)
        self.assertIn("kinecal-v4", text)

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


if __name__ == "__main__":
    unittest.main()
