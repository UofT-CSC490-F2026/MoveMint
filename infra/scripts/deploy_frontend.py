"""Build the frontend for prod and upload it, or put the previous page back.

    python -m infra.scripts.deploy_frontend              # build, check, upload, invalidate
    python -m infra.scripts.deploy_frontend --rollback   # restore index.rollback.html and invalidate

The build gets its settings from `terraform output app`, not from frontend/.env* files, and any developer
token those files hold is overridden. The upload stops unless `npm run check:bundle` passes (the check CI runs:
the real API, no mock or developer code, no dev token, the entry bundle's size) and the bundle is built for this
Cognito client. Assets go first and are kept, index.html last, so open pages keep working; the live
index.html is saved to index.rollback.html (git-ignored) first. The .wasm files and the web app manifest get
their own content types, which browsers need and the sync's guess may not give.
"""

import argparse
import os
import shutil
import subprocess

from data_pipeline.shared.config import PROJECT_ROOT
from .prod_host import REGION, app_output

DIST = PROJECT_ROOT / "frontend/dist"
ROLLBACK = PROJECT_ROOT / "index.rollback.html"


def build_env(cognito):
    """The build's settings. Variables set here win over every frontend/.env* file (Vite's rule).
    VITE_OFFER_FREE_ACCOUNTS follows offer_free_accounts: on when the user pool lets anyone sign up (app_open_sign_up),
    or for a demo (app_offer_free_accounts), where only the allowlist gets past the email step."""
    return {**os.environ, "VITE_USE_MOCKS": "false", "VITE_COGNITO_REGION": cognito["region"],
            "VITE_COGNITO_CLIENT_ID": cognito["client_id"], "VITE_DEV_TOKEN": "", "VITE_DEV_ID_TOKEN": "",
            "VITE_OFFER_FREE_ACCOUNTS": "true" if cognito.get("offer_free_accounts") else "false"}


def check_bundle(dist, client_id):
    """Raise SystemExit unless the bundle is built for this Cognito client.

    The rest (the real API, no mock code, no dev token, the size) is `npm run check:bundle`, run first. The
    frontend reads each setting on its own (src/config.js), so the bundle holds the client id's value, not a
    VITE_* label beside it.
    """
    bundle = "".join(path.read_text(encoding="utf-8") for path in (dist / "assets").glob("*.js"))
    if client_id not in bundle:
        raise SystemExit(f"The bundle isn't built for Cognito client {client_id}: not uploading.")


def run(*args, env=None):
    subprocess.run([shutil.which(args[0]) or args[0], *args[1:]], check=True, cwd=PROJECT_ROOT, env=env)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rollback", action="store_true", help="Put index.rollback.html back as the live page")
    args = parser.parse_args(argv)
    app = app_output()
    site = f"s3://{app['site_bucket']}"
    page = ["--region", REGION, "--cache-control", "no-cache"]

    if args.rollback:
        if not ROLLBACK.is_file():
            raise SystemExit(f"No {ROLLBACK.name} to restore.")
        run("aws", "s3", "cp", str(ROLLBACK), f"{site}/index.html", *page)
    else:
        run("npm", "--prefix", "frontend", "ci")
        run("npm", "--prefix", "frontend", "run", "build", env=build_env(app["cognito"]))
        run("npm", "--prefix", "frontend", "run", "check:bundle")
        check_bundle(DIST, app["cognito"]["client_id"])
        run("aws", "s3", "cp", f"{site}/index.html", str(ROLLBACK), "--region", REGION)
        run("aws", "s3", "sync", str(DIST), site, "--exclude", "index.html", "--region", REGION)
        # MediaPipe (served from /mediapipe/) and "Add to Home Screen" need these types, not the sync's guess.
        run("aws", "s3", "cp", str(DIST / "mediapipe/wasm"), f"{site}/mediapipe/wasm", "--recursive", "--exclude", "*",
            "--include", "*.wasm", "--content-type", "application/wasm", "--region", REGION)
        run("aws", "s3", "cp", str(DIST / "manifest.webmanifest"), f"{site}/manifest.webmanifest",
            "--content-type", "application/manifest+json", "--region", REGION)
        run("aws", "s3", "cp", str(DIST / "index.html"), f"{site}/index.html", *page)
    run("aws", "cloudfront", "create-invalidation", "--distribution-id", app["distribution_id"], "--paths", "/*")
    print(f"{'Restored' if args.rollback else 'Released'} {app['url']}; check the Network tab for the new "
          "/assets/index-<hash>.js once the invalidation finishes (~1 min).")


if __name__ == "__main__":
    main()
