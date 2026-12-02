import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from infra.scripts import demo_users, prod_host

APP = {"cognito": {"user_pool_id": "pool"}, "instance_id": "i-1", "url": "https://d.example"}
CLEAN = {"ok": True, "relinked": 1, "notFound": [], "notInExport": []}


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

    def test_export_then_relink_maps_each_old_login_to_the_new_one_by_email(self):
        old_pool = {"sub-lee": {"email": "lee@ok.example", "status": "CONFIRMED"},
                    "sub-none": {"email": None, "status": "CONFIRMED"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "logins.local.json"
            with mock.patch.object(demo_users, "app_output", return_value=APP), \
                    mock.patch.object(demo_users, "cognito_users", return_value=old_pool), \
                    mock.patch.object(demo_users, "store_logins") as store_logins, \
                    mock.patch("builtins.print"):
                demo_users.main(["export", "--file", str(path)])
            self.assertEqual(json.loads(path.read_text())["logins"], [{"email": "lee@ok.example", "sub": "sub-lee"}])
            store_logins.assert_called_once_with(path)
            with mock.patch.object(demo_users, "app_output", return_value=APP), \
                    mock.patch.object(demo_users, "login_for", return_value="new-lee") as login_for, \
                    mock.patch.object(demo_users, "run_admin", return_value=CLEAN) as run_admin, \
                    mock.patch("builtins.print"):
                demo_users.main(["relink", "--file", str(path)])
        login_for.assert_called_once_with("pool", "lee@ok.example")
        run_admin.assert_called_once_with("i-1", "relink-users", {"users": [{"oldSub": "sub-lee", "newSub": "new-lee"}]})

    def test_relink_without_a_file_reads_the_secret(self):
        stored = json.dumps({"logins": [{"email": "lee@ok.example", "sub": "sub-lee"}]})
        with mock.patch.object(demo_users, "app_output", return_value=APP), \
                mock.patch.object(demo_users, "stored_logins", return_value=stored), \
                mock.patch.object(demo_users, "login_for", return_value="new-lee"), \
                mock.patch.object(demo_users, "run_admin", return_value=CLEAN) as run_admin, \
                mock.patch("builtins.print"):
            demo_users.main(["relink"])
        self.assertEqual(run_admin.call_args.args[2], {"users": [{"oldSub": "sub-lee", "newSub": "new-lee"}]})

    def test_relink_fails_when_anyone_is_left_out(self):
        for missed in ({"notFound": ["sub-gone"]}, {"notInExport": ["sub-kim"]}):
            with mock.patch.object(demo_users, "app_output", return_value=APP), \
                    mock.patch.object(demo_users, "stored_logins", return_value='{"logins": []}'), \
                    mock.patch.object(demo_users, "run_admin", return_value={**CLEAN, **missed}), \
                    mock.patch("builtins.print"):
                with self.assertRaises(SystemExit) as stopped:
                    demo_users.main(["relink"])
            self.assertIn("Not a clean re-link", str(stopped.exception))

    def test_relink_fails_loudly_when_the_host_refuses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "logins.local.json"
            path.write_text(json.dumps({"logins": [{"email": "lee@ok.example", "sub": "sub-lee"}]}))
            with mock.patch.object(demo_users, "app_output", return_value=APP), \
                    mock.patch.object(demo_users, "login_for", return_value="new-lee"), \
                    mock.patch.object(demo_users, "run_admin", return_value={"ok": False, "error": "taken"}), \
                    mock.patch("builtins.print"):
                with self.assertRaises(SystemExit):
                    demo_users.main(["relink", "--file", str(path)])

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
