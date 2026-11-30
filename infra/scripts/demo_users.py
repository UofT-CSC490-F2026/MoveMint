"""Who is in the prod demo app, and demo accounts people can sign in as.

    python -m infra.scripts.demo_users list                          clinics and users, with sign-in emails
    python -m infra.scripts.demo_users seed --file <users.json>      logins + app accounts (see the template)
    python -m infra.scripts.demo_users remove --email <email>        a patient and their data, or a clinician

Template: infra/envs/prod/demo-users.example.json. Keep real addresses in a git-ignored *.local.json.
Only SES-verified inboxes can receive the sign-in code while SES is in its sandbox, so seed refuses any
other address; name+tag@x counts as x's inbox (the host sends to name@x, EMAIL_STRIP_PLUS).

The app side runs on the host through SSM (backend/app/migrate.py inventory / seed-users / remove-user);
the logins are made and deleted here in Cognito. Needs the AWS identity used for deploys.
"""

import argparse
import base64
import json
from pathlib import Path
import secrets
import subprocess
import time

from .s3_runtime import command_json

REGION = "us-east-2"


def app_output():
    app = command_json("terraform", "-chdir=infra/envs/prod", "output", "-json", "app")
    if not app:
        raise SystemExit("The app isn't deployed (terraform output app is null).")
    return app


def run_on_host(instance_id, command, options=None):
    """python -m backend.app.migrate <command> '<options>' in the API container; returns its JSON."""
    encoded = base64.b64encode(json.dumps(options or {}).encode()).decode()
    shell = (f'docker exec movemint-api python -m backend.app.migrate {command} '
             f'"$(echo {encoded} | base64 -d)" 2>/dev/null')
    sent = command_json("aws", "ssm", "send-command", "--region", REGION, "--output", "json",
                        "--instance-ids", instance_id, "--document-name", "AWS-RunShellScript",
                        "--comment", f"MoveMint admin {command}", "--parameters", json.dumps({"commands": [shell]}))
    command_id = sent["Command"]["CommandId"]
    for _ in range(60):
        time.sleep(2)
        result = subprocess.run(["aws", "ssm", "get-command-invocation", "--region", REGION, "--output", "json",
                                 "--command-id", command_id, "--instance-id", instance_id],
                                capture_output=True, text=True)
        if result.returncode:
            continue
        invocation = json.loads(result.stdout)
        if invocation["Status"] in ("Pending", "InProgress", "Delayed"):
            continue
        output = invocation["StandardOutputContent"].strip().splitlines()
        try:
            return json.loads(output[-1])
        except (IndexError, json.JSONDecodeError):
            raise SystemExit(f"{command} {invocation['Status']}: {invocation['StandardErrorContent'][-1500:]}")
    raise SystemExit(f"{command} still running after 2 minutes (SSM command {command_id}).")


def cognito_users(pool_id):
    """{sub: {"email", "status"}} for every login in the pool."""
    users, token = {}, None
    while True:
        page = command_json("aws", "cognito-idp", "list-users", "--region", REGION, "--output", "json",
                            "--user-pool-id", pool_id, *(["--pagination-token", token] if token else []))
        for user in page["Users"]:
            attributes = {a["Name"]: a["Value"] for a in user["Attributes"]}
            users[attributes["sub"]] = {"email": attributes.get("email"), "status": user["UserStatus"]}
        token = page.get("PaginationToken")
        if not token:
            return users


def inbox(email):
    """name+tag@x -> name@x: the address SES must have verified."""
    local, _, domain = email.strip().lower().partition("@")
    return local.split("+", 1)[0] + "@" + domain


def verified_inboxes():
    identities = command_json("aws", "sesv2", "list-email-identities", "--region", REGION, "--output", "json")
    return {i["IdentityName"].lower() for i in identities["EmailIdentities"]
            if i.get("VerificationStatus") == "SUCCESS" and "@" in i["IdentityName"]}


def login_for(pool_id, email):
    """The sub of the login with this email, made (confirmed, email verified, no invitation email) if missing.
    Sign-in is by emailed code; the random password only moves the user out of FORCE_CHANGE_PASSWORD."""
    found = command_json("aws", "cognito-idp", "list-users", "--region", REGION, "--output", "json",
                         "--user-pool-id", pool_id, "--filter", f'email = "{email}"')["Users"]
    if not found:
        command_json("aws", "cognito-idp", "admin-create-user", "--region", REGION, "--output", "json",
                     "--user-pool-id", pool_id, "--username", email, "--message-action", "SUPPRESS",
                     "--user-attributes", f"Name=email,Value={email}", "Name=email_verified,Value=true")
        subprocess.run(["aws", "cognito-idp", "admin-set-user-password", "--region", REGION,
                        "--user-pool-id", pool_id, "--username", email, "--permanent",
                        "--password", secrets.token_urlsafe(24) + "aA1!"], check=True, capture_output=True)
        found = command_json("aws", "cognito-idp", "list-users", "--region", REGION, "--output", "json",
                             "--user-pool-id", pool_id, "--filter", f'email = "{email}"')["Users"]
    return next(a["Value"] for a in found[0]["Attributes"] if a["Name"] == "sub")


def show(listing, logins):
    for clinic in listing["clinics"]:
        print(f"Clinic {clinic['name']} ({clinic['id']}): {clinic['heads']} head(s), "
              f"{clinic['clinicians']} clinician(s), {clinic['openInvites']} open invite(s)")
    print()
    for user in listing["users"]:
        login = logins.get(user["cognitoSub"] or "", {})
        who = login.get("email") or ("demo, no login" if (user["cognitoSub"] or "").startswith("demo-") else "no login")
        if user["role"] == "clinician":
            detail = (f"{user['clinicRole'] or 'no clinic'}{' (removed)' if user['removed'] else ''} at {user['clinic']}; "
                      f"main clinician of {user['mainClinicianOf']}, on {user['careTeams']} care team(s), "
                      f"{user['notesWritten']} note(s)")
        else:
            detail = (f"{user['status']} at {user['clinic']}; plan {user['planItems']}, baselines {user['baselines']}, "
                      f"results {user['results']}, recordings {user['recordings']}, unwell {user['unwellReports']}")
        print(f"{user['role']:9} {user['firstName']:12} {who:34} {detail}")
    stray = [l["email"] for sub, l in logins.items() if sub not in {u["cognitoSub"] for u in listing["users"]}]
    if stray:
        print("\nLogins with no MoveMint account (never finished joining):", ", ".join(sorted(stray)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    seed = commands.add_parser("seed")
    seed.add_argument("--file", type=Path, required=True)
    remove = commands.add_parser("remove")
    remove.add_argument("--email", required=True)
    remove.add_argument("--keep-login", action="store_true", help="leave the Cognito login (they could join again)")
    args = parser.parse_args(argv)
    app = app_output()
    pool_id, instance = app["cognito"]["user_pool_id"], app["instance_id"]

    if args.command == "list":
        listing = run_on_host(instance, "inventory")
        if not listing.get("ok"):
            raise SystemExit(listing.get("error"))
        show(listing, cognito_users(pool_id))
        return

    if args.command == "seed":
        spec = json.loads(args.file.read_text(encoding="utf-8"))
        verified = verified_inboxes()
        refused = sorted({u["email"] for u in spec["users"] if inbox(u["email"]) not in verified})
        if refused:
            raise SystemExit(f"Not SES-verified (they couldn't get a sign-in code): {', '.join(refused)}. "
                             "Add them to app_ses_emails, apply, and click AWS's email first.")
        for user in spec["users"]:
            user["sub"] = login_for(pool_id, user["email"].strip().lower())
        result = run_on_host(instance, "seed-users", spec)
        print(json.dumps(result, indent=2))
        if result.get("ok"):
            print("They sign in at", app["url"], "with their email; the code goes to the verified inbox.")
        return

    email = args.email.strip().lower()
    found = command_json("aws", "cognito-idp", "list-users", "--region", REGION, "--output", "json",
                         "--user-pool-id", pool_id, "--filter", f'email = "{email}"')["Users"]
    if not found:
        raise SystemExit(f"No login for {email}.")
    sub = next(a["Value"] for a in found[0]["Attributes"] if a["Name"] == "sub")
    result = run_on_host(instance, "remove-user", {"cognitoSub": sub})
    print(json.dumps(result, indent=2))
    no_account = "No MoveMint user" in (result.get("error") or "")
    if (result.get("ok") or no_account) and not args.keep_login:
        subprocess.run(["aws", "cognito-idp", "admin-delete-user", "--region", REGION, "--user-pool-id", pool_id,
                        "--username", found[0]["Username"]], check=True)
        print(f"Deleted the login for {email}.")


if __name__ == "__main__":
    main()
