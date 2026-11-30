import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from infra.scripts import demo_users, prod_host

APP = {"cognito": {"user_pool_id": "pool"}, "instance_id": "i-1", "url": "https://d.example"}


class DemoUsersTest(unittest.TestCase):
    def test_a_plus_address_counts_as_its_inbox(self):
        self.assertEqual(demo_users.inbox(" Lee+Demo+2@Clinic.example "), "lee@clinic.example")

    def test_seed_refuses_addresses_ses_cannot_deliver_to_before_making_logins(self):
        spec = {"clinic": "C", "users": [{"email": "lee+head@ok.example", "firstName": "Lee", "role": "head"},
                                         {"email": "kim@not-verified.example", "firstName": "Kim", "role": "clinician"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "users.local.json"
            path.write_text(json.dumps(spec))
            with mock.patch.object(demo_users, "app_output", return_value=APP), \
                    mock.patch.object(demo_users, "verified_inboxes", return_value={"lee@ok.example"}), \
                    mock.patch.object(demo_users, "login_for") as login_for, \
                    mock.patch.object(demo_users, "run_admin") as run_admin:
                with self.assertRaises(SystemExit) as stopped:
                    demo_users.main(["seed", "--file", str(path)])
        self.assertIn("kim@not-verified.example", str(stopped.exception))
        login_for.assert_not_called()
        run_admin.assert_not_called()

    def test_seed_passes_each_login_sub_to_the_host(self):
        spec = {"clinic": "C", "users": [{"email": "Lee@ok.example", "firstName": "Lee", "role": "head"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "users.local.json"
            path.write_text(json.dumps(spec))
            with mock.patch.object(demo_users, "app_output", return_value=APP), \
                    mock.patch.object(demo_users, "verified_inboxes", return_value={"lee@ok.example"}), \
                    mock.patch.object(demo_users, "login_for", return_value="sub-lee") as login_for, \
                    mock.patch.object(demo_users, "run_admin", return_value={"ok": True}) as run_admin, \
                    mock.patch("builtins.print"):
                demo_users.main(["seed", "--file", str(path)])
        login_for.assert_called_once_with("pool", "lee@ok.example")
        sent = run_admin.call_args.args
        self.assertEqual(sent[:2], ("i-1", "seed-users"))
        self.assertEqual(sent[2]["users"][0]["sub"], "sub-lee")

    def test_a_command_that_crashes_reports_its_error_not_a_blank(self):
        crashed = {"Status": "Failed", "StandardOutputContent": "",
                   "StandardErrorContent": "Traceback ...\nbackend.app.lifecycle.StorageDeleteFailed\n"}
        with mock.patch.object(prod_host, "run_shell", return_value=crashed) as run_shell:
            with self.assertRaises(SystemExit) as stopped:
                prod_host.run_admin("i-1", "remove-user", {"cognitoSub": "s"})
        self.assertIn("StorageDeleteFailed", str(stopped.exception))
        self.assertNotIn("2>/dev/null", run_shell.call_args.args[1][0])


if __name__ == "__main__":
    unittest.main()
