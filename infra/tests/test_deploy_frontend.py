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

    def test_free_accounts_follow_offer_free_accounts(self):
        cognito = {"region": "us-east-2", "client_id": "client"}
        self.assertEqual(deploy_frontend.build_env(cognito)["VITE_OFFER_FREE_ACCOUNTS"], "false")
        offered = {**cognito, "open_sign_up": False, "offer_free_accounts": True}
        self.assertEqual(deploy_frontend.build_env(offered)["VITE_OFFER_FREE_ACCOUNTS"], "true")
        hidden = {**cognito, "open_sign_up": False, "offer_free_accounts": False}
        self.assertEqual(deploy_frontend.build_env(hidden)["VITE_OFFER_FREE_ACCOUNTS"], "false")

    def test_an_open_user_pool_alone_does_not_show_free_accounts(self):
        # Terraform's output sets offer_free_accounts whenever open_sign_up is on; the build reads only that.
        cognito = {"region": "us-east-2", "client_id": "client", "open_sign_up": True}
        self.assertEqual(deploy_frontend.build_env(cognito)["VITE_OFFER_FREE_ACCOUNTS"], "false")

    def test_a_bundle_for_this_client_passes(self):
        with bundle(GOOD) as dist:
            deploy_frontend.check_bundle(Path(dist), "client")

    def test_a_bundle_for_another_client_is_refused(self):
        # Dev tokens, mock code and the rest are npm run check:bundle's (frontend/scripts/check-bundle.sh), run first.
        with bundle(GOOD.replace("`client`", "`other`")) as dist, self.assertRaises(SystemExit):
            deploy_frontend.check_bundle(Path(dist), "client")


if __name__ == "__main__":
    unittest.main()
