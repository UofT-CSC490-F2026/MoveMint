"""Cognito custom email sender: sends the sign-in and sign-up code emails itself, through SES, in the
invite email's layout (backend/app/clinician_invites.py). Cognito encrypts each code with our KMS key;
we decrypt it with the AWS Encryption SDK. STRIP_PLUS=true sends name+tag@x to name@x (demo only)."""

import base64
from html import escape
import os

# triggerSource -> (subject, what the code is for). Others (e.g. AdminCreateUser) aren't used by the app.
MESSAGES = {
    "CustomEmailSender_Authentication": ("Your MoveMint sign-in code", "to sign in to MoveMint"),
    "CustomEmailSender_SignUp": ("Your MoveMint code to finish joining", "to finish creating your MoveMint account"),
    "CustomEmailSender_ResendCode": ("Your MoveMint code to finish joining", "to finish creating your MoveMint account"),
    "CustomEmailSender_ForgotPassword": ("Your MoveMint code", "to get back into MoveMint"),
    "CustomEmailSender_VerifyUserAttribute": ("Your MoveMint code to confirm your email",
                                              "to confirm this email address for MoveMint"),
    "CustomEmailSender_UpdateUserAttribute": ("Your MoveMint code to confirm your email",
                                              "to confirm this email address for MoveMint"),
}


def without_plus(email):
    local, at, domain = email.partition("@")
    return local.split("+", 1)[0] + at + domain if at else email


def message(trigger, code):
    """(subject, text, html), or None for triggers we don't send."""
    if trigger not in MESSAGES:
        return None
    subject, purpose = MESSAGES[trigger]
    text = (f"Hello,\n\nHere is your code {purpose}: {code}\n\nType it into MoveMint. It works for a few minutes."
            "\n\nIf you didn't ask for this, you can ignore it.")
    p = 'style="margin:0 0 20px;font-size:18px;line-height:1.5;color:#14201c"'
    html = f"""<!doctype html>
<html lang="en"><body style="margin:0;padding:24px;background:#f6f4ee;font-family:Verdana,Arial,sans-serif">
<div style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px">
<p {p}>Hello,</p>
<p {p}>Here is your code {escape(purpose)}:</p>
<p style="margin:32px 0;font-size:34px;font-weight:bold;letter-spacing:6px;color:#055443">{escape(code)}</p>
<p {p}>Type it into MoveMint. It works for a few minutes.</p>
<p style="margin:0;font-size:16px;color:#4a5752">If you didn’t ask for this, you can ignore it.</p>
</div></body></html>"""
    return subject, text, html


def decrypt(code):
    import aws_encryption_sdk  # packaged by infra/scripts/build_cognito_sender.py
    from aws_encryption_sdk import CommitmentPolicy

    client = aws_encryption_sdk.EncryptionSDKClient(commitment_policy=CommitmentPolicy.REQUIRE_ENCRYPT_ALLOW_DECRYPT)
    provider = aws_encryption_sdk.StrictAwsKmsMasterKeyProvider(key_ids=[os.environ["KEY_ARN"]])
    plaintext, _ = client.decrypt(source=base64.b64decode(code), key_provider=provider)
    return plaintext.decode()


def send(to, subject, text, html):
    import boto3

    boto3.client("ses").send_email(
        Source=os.environ["FROM_EMAIL"], Destination={"ToAddresses": [to]},
        Message={"Subject": {"Data": subject, "Charset": "UTF-8"},
                 "Body": {"Text": {"Data": text, "Charset": "UTF-8"}, "Html": {"Data": html, "Charset": "UTF-8"}}})


def handler(event, context, decrypt=decrypt, send=send):
    request = event["request"]
    to = request["userAttributes"]["email"]
    if os.environ.get("STRIP_PLUS") == "true":
        to = without_plus(to)
    if request.get("code") and event["triggerSource"] in MESSAGES:
        send(to, *message(event["triggerSource"], decrypt(request["code"])))
    return event
