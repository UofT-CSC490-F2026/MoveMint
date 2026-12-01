"""Cognito pre sign-up trigger: only the demo's SES-verified inboxes may get a login. Any other address is
refused before Cognito creates the user or sends a code. name+tag@x counts as x (demo, as EMAIL_STRIP_PLUS).
ALLOWED is the comma-separated SES list (var.ses_emails)."""

import os


def inbox(email):
    local, _, domain = email.strip().lower().partition("@")
    return local.split("+", 1)[0] + "@" + domain


def handler(event, context):
    allowed = {inbox(email) for email in os.environ["ALLOWED"].split(",") if email}
    if inbox(event["request"]["userAttributes"].get("email", "")) not in allowed:
        raise Exception("This demo is invite-only.")  # Cognito: "PreSignUp failed with error ..."
    return event
