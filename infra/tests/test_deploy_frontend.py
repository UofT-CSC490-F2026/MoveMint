from pathlib import Path
import tempfile
import unittest

from infra.scripts import deploy_frontend

# What src/config.js leaves in a bundle: each setting's value on its own (here the client id), no env object.
GOOD = "const r=`us-east-2`,c=`client`,t=null;"


def bundle(text):
    directory = tempfile.TemporaryDirectory()
    (Path(directory.name) / "assets").mkdir()
    (Path(directory.name) / "assets/index-abc.js").write_text(text, encoding="utf-8")
    return directory


class DeployFrontendTest(unittest.TestCase):
    def test_the_build_overrides_any_developer_token_from_env_files(self):
        env = deploy_frontend.build_env({"region": "us-east-2", "client_id": "client"})
        self.assertEqual((env["VITE_DEV_TOKEN"], env["VITE_DEV_ID_TOKEN"], env["VITE_USE_MOCKS"]), ("", "", "false"))

    def test_a_bundle_for_this_client_without_a_token_passes(self):
        for text in (GOOD, GOOD + "VITE_DEV_TOKEN:``"):  # an empty token is fine
            with self.subTest(text=text), bundle(text) as dist:
                deploy_frontend.check_bundle(Path(dist), "client")

    def test_a_bundle_is_refused_with_a_dev_token_or_another_client(self):
        # Mock code and the rest are npm run check:bundle's (frontend/scripts/check-bundle.sh), run first.
        for text in (GOOD + "VITE_DEV_TOKEN:`abc`", GOOD + ",VITE_DEV_ID_TOKEN:`abc`", GOOD.replace("`client`", "`other`")):
            with self.subTest(text=text), bundle(text) as dist, self.assertRaises(SystemExit):
                deploy_frontend.check_bundle(Path(dist), "client")


if __name__ == "__main__":
    unittest.main()
