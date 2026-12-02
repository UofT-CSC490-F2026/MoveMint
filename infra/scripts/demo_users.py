"""Who is in the prod demo app, and demo accounts people can sign in as.

    python -m infra.scripts.demo_users list                          clinics and users, with sign-in emails
    python -m infra.scripts.demo_users seed --file <users.json>      logins + app accounts (see the template)
    python -m infra.scripts.demo_users remove --email <email>        a patient and their data, or a clinician
    python -m infra.scripts.demo_users export --file <logins.local.json>   every login's email and sub (before teardown),
                                                                     also kept in Secrets Manager (LOGINS_SECRET)
    python -m infra.scripts.demo_users relink [--file <logins.local.json>] after a restore: recreate those logins in
                                                                     the new pool and re-link the app's users
                                                                     (no --file: read the secret)

Template: infra/envs/prod/demo-users.example.json. Keep real addresses in a git-ignored *.local.json.
Only SES-verified inboxes can receive the sign-in code while SES is in its sandbox, so seed refuses any
other address; name+tag@x counts as x's inbox (the host sends to name@x, EMAIL_STRIP_PLUS).

The app side runs on the host through SSM (backend/app/migrate.py inventory / seed-users / remove-user);
the logins are made and deleted here in Cognito. Needs the AWS identity used for deploys.
"""

import argparse
import json
from pathlib import Path
import secrets
import subprocess

from .prod_host import REGION, app_output, run_admin
from .s3_runtime import command_json

# Outlives the teardown, so a restore doesn't depend on one person's local export file.
LOGINS_SECRET = "movemint-prod-app-logins"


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


def find_login(pool_id, email):
    """The Cognito user with this email, or None."""
    users = command_json("aws", "cognito-idp", "list-users", "--region", REGION, "--output", "json",
                         "--user-pool-id", pool_id, "--filter", f'email = "{email}"')["Users"]
    return users[0] if users else None


def sub_of(user):
    return next(a["Value"] for a in user["Attributes"] if a["Name"] == "sub")


def login_for(pool_id, email):
    """The sub of the login with this email, made (confirmed, email verified, no invitation email) if missing.
    Sign-in is by emailed code; the random password only moves the user out of FORCE_CHANGE_PASSWORD."""
    user = find_login(pool_id, email)
    if user is None:
        user = command_json("aws", "cognito-idp", "admin-create-user", "--region", REGION, "--output", "json",
                            "--user-pool-id", pool_id, "--username", email, "--message-action", "SUPPRESS",
                            "--user-attributes", f"Name=email,Value={email}", "Name=email_verified,Value=true")["User"]
        subprocess.run(["aws", "cognito-idp", "admin-set-user-password", "--region", REGION,
                        "--user-pool-id", pool_id, "--username", email, "--permanent",
                        "--password", secrets.token_urlsafe(24) + "aA1!"], check=True, capture_output=True)
    return sub_of(user)


def store_logins(path):
    """Put the export file in LOGINS_SECRET (made on first use). Passed as file://, so emails stay off the
    command line."""
    value = f"file://{path.resolve()}"
    put = subprocess.run(["aws", "secretsmanager", "put-secret-value", "--region", REGION, "--secret-id", LOGINS_SECRET,
                          "--secret-string", value], capture_output=True, text=True)
    if put.returncode and "ResourceNotFoundException" in put.stderr:
        subprocess.run(["aws", "secretsmanager", "create-secret", "--region", REGION, "--name", LOGINS_SECRET,
                        "--description", "MoveMint app logins (email, old sub) for re-linking after a restore",
                        "--secret-string", value], check=True, capture_output=True)
    elif put.returncode:
        raise SystemExit(put.stderr.strip())


def stored_logins():
    return command_json("aws", "secretsmanager", "get-secret-value", "--region", REGION, "--output", "json",
                        "--secret-id", LOGINS_SECRET)["SecretString"]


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
    commands.add_parser("export").add_argument("--file", type=Path, required=True, help="a git-ignored *.local.json")
    commands.add_parser("relink").add_argument("--file", type=Path,
                                               help=f"the export (default: the {LOGINS_SECRET} secret)")
    args = parser.parse_args(argv)
    app = app_output()
    pool_id, instance = app["cognito"]["user_pool_id"], app["instance_id"]

    if args.command == "export":
        # Cognito has no backup: this file (emails, so keep it out of git) is what a restore re-links from.
        logins = [{"email": login["email"], "sub": sub} for sub, login in sorted(cognito_users(pool_id).items())
                  if login["email"]]
        args.file.write_text(json.dumps({"logins": logins}, indent=2) + "\n", encoding="utf-8")
        store_logins(args.file)
        print(f"Wrote {len(logins)} login(s) to {args.file} and the {LOGINS_SECRET} secret.")
        return

    if args.command == "relink":
        text = args.file.read_text(encoding="utf-8") if args.file else stored_logins()
        pairs = [{"oldSub": login["sub"], "newSub": login_for(pool_id, login["email"])}
                 for login in json.loads(text)["logins"]]
        result = run_admin(instance, "relink-users", {"users": pairs})
        print(json.dumps(result, indent=2))
        if not result.get("ok"):
            raise SystemExit(1)
        if result.get("notFound") or result.get("notInExport"):
            # The matched users are linked; the rest are listed above for a manual check.
            raise SystemExit("Not a clean re-link: notFound = exported logins with no user here, "
                             "notInExport = users who still can't sign in.")
        return

    if args.command == "list":
        listing = run_admin(instance, "inventory")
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
        result = run_admin(instance, "seed-users", spec)
        print(json.dumps(result, indent=2))
        if result.get("ok"):
            print("They sign in at", app["url"], "with their email; the code goes to the verified inbox.")
        return

    email = args.email.strip().lower()
    login = find_login(pool_id, email)
    if login is None:
        raise SystemExit(f"No login for {email}.")
    result = run_admin(instance, "remove-user", {"cognitoSub": sub_of(login)})
    print(json.dumps(result, indent=2))
    no_account = "No MoveMint user" in (result.get("error") or "")
    if (result.get("ok") or no_account) and not args.keep_login:
        subprocess.run(["aws", "cognito-idp", "admin-delete-user", "--region", REGION, "--user-pool-id", pool_id,
                        "--username", login["Username"]], check=True)
        print(f"Deleted the login for {email}.")


if __name__ == "__main__":
    main()
