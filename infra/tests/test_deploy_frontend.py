from pathlib import Path
import tempfile
import unittest

from infra.scripts import deploy_frontend

GOOD = "VITE_USE_MOCKS:`false`,VITE_COGNITO_CLIENT_ID:`client`,VITE_DEV_TOKEN:``"


def bundle(text):
    directory = tempfile.TemporaryDirectory()
    (Path(directory.name) / "assets").mkdir()
    (Path(directory.name) / "assets/index-abc.js").write_text(text, encoding="utf-8")
    return directory


class DeployFrontendTest(unittest.TestCase):
    def test_the_build_overrides_any_developer_token_from_env_files(self):
        env = deploy_frontend.build_env({"region": "us-east-2", "client_id": "client"})
        self.assertEqual((env["VITE_DEV_TOKEN"], env["VITE_DEV_ID_TOKEN"], env["VITE_USE_MOCKS"]), ("", "", "false"))

    def test_a_bundle_with_the_real_settings_and_an_empty_token_passes(self):
        with bundle(GOOD) as dist:
            deploy_frontend.check_bundle(Path(dist), "client")

    def test_a_bundle_is_refused_with_a_dev_token_mocks_or_another_client(self):
        for text in (GOOD.replace("TOKEN:``", "TOKEN:`abc`"), GOOD + ",VITE_DEV_ID_TOKEN:`abc`",
                     GOOD.replace("`false`", "`true`"), GOOD.replace("`client`", "`other`")):
            with self.subTest(text=text), bundle(text) as dist, self.assertRaises(SystemExit):
                deploy_frontend.check_bundle(Path(dist), "client")


if __name__ == "__main__":
    unittest.main()
