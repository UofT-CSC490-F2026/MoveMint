import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "cognito_allowlist", Path(__file__).parents[1] / "modules/app/cognito_allowlist/handler.py")
allowlist = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(allowlist)


def sign_up(email, **settings):
    event = {"triggerSource": "PreSignUp_SignUp", "request": {"userAttributes": {"email": email}}, "response": {}}
    with mock.patch.dict(os.environ, {"ALLOWED": "sender@clinic.example,Lee@Clinic.example", **settings}):
        return allowlist.handler(event, None)


class CognitoAllowlistTest(unittest.TestCase):
    def test_ses_inboxes_and_their_plus_aliases_may_sign_up(self):
        for email in ("lee@clinic.example", " LEE+patient2@clinic.example ", "sender+x@clinic.example"):
            self.assertEqual(sign_up(email)["request"]["userAttributes"]["email"], email)

    def test_any_other_address_is_refused(self):
        for email in ("stranger@clinic.example", "lee@other.example", "", "lee"):
            with self.assertRaises(Exception):
                sign_up(email)
            with self.assertRaises(Exception):
                sign_up(email, OPEN="false")

    def test_open_sign_up_lets_anyone_make_a_free_account(self):
        for email in ("stranger@clinic.example", "june@other.example"):
            self.assertEqual(sign_up(email, OPEN="true")["request"]["userAttributes"]["email"], email)


if __name__ == "__main__":
    unittest.main()
