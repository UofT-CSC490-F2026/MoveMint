"""Cognito pre sign-up trigger: who may get a login.

Closed (OPEN unset or "false"): only the demo's SES-verified inboxes. Any other address is refused before
Cognito creates the user or sends a code. name+tag@x counts as x (demo, as EMAIL_STRIP_PLUS). ALLOWED is the
comma-separated SES list (var.ses_emails).

Open (OPEN="true", var.open_sign_up): anyone may sign up, for free accounts. Only once SES has production
access: in the sandbox, codes reach only verified inboxes, so strangers would sign up and never get one.
"""

import os


def inbox(email):
    local, _, domain = email.strip().lower().partition("@")
    return local.split("+", 1)[0] + "@" + domain


def handler(event, context):
    if os.environ.get("OPEN", "false") == "true":
        return event
    allowed = {inbox(email) for email in os.environ["ALLOWED"].split(",") if email}
    if inbox(event["request"]["userAttributes"].get("email", "")) not in allowed:
        raise Exception("This demo is invite-only.")  # Cognito: "PreSignUp failed with error ..."
    return event
