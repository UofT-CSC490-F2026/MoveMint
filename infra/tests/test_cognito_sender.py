import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "cognito_sender", Path(__file__).parents[1] / "modules/app/cognito_sender/handler.py")
sender = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sender)


def event(trigger, email="lee+demo@clinic.example"):
    return {"triggerSource": trigger, "request": {"code": "ZW5j", "userAttributes": {"email": email}}}


class CognitoSenderTest(unittest.TestCase):
    def run_handler(self, trigger, strip="true"):
        sent = []
        with mock.patch.dict(os.environ, {"STRIP_PLUS": strip}):
            sender.handler(event(trigger), None, decrypt=lambda code: "12345678",
                           send=lambda *args: sent.append(args))
        return sent

    def test_sign_in_code_goes_to_the_base_inbox_in_the_invite_layout(self):
        [(to, subject, text, html)] = self.run_handler("CustomEmailSender_Authentication")
        self.assertEqual((to, subject), ("lee@clinic.example", "Your MoveMint sign-in code"))
        self.assertIn("12345678", text)
        self.assertIn("12345678", html)
        self.assertIn("background:#f6f4ee", html)

    def test_exact_address_without_strip_plus(self):
        [(to, *_)] = self.run_handler("CustomEmailSender_SignUp", strip="false")
        self.assertEqual(to, "lee+demo@clinic.example")

    def test_unused_triggers_send_nothing(self):
        self.assertEqual(self.run_handler("CustomEmailSender_AdminCreateUser"), [])


if __name__ == "__main__":
    unittest.main()
