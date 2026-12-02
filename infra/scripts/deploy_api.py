"""Restart the demo API host on the image pinned in prod, after checking nothing else is running.

    python -m infra.scripts.deploy_api            # refuses while any MoveMint workflow is running
    python -m infra.scripts.deploy_api --check    # only report running workflows

Order: publish_api_image.py → terraform plan/apply prod (updates the IMAGE setting) → this script, which
runs the host's /opt/movemint/movemint-api.sh through SSM (migrations, then the new container; ~30 s
without the API), then checks the live app: /api/health through CloudFront, the database from the running
container, every model loading there (smoke.py), and Cognito's signing keys.
"""

import argparse
import json
import ssl
import urllib.request

from .prod_host import REGION, app_output, run_shell
from .s3_runtime import command_json

PREFIX = "movemint-"
SCRIPT = "/opt/movemint/movemint-api.sh"
# One container, so these see the same image, settings and database as the API itself.
CHECKS = "docker exec movemint-api sh -c 'python -m backend.app.migrate current && python /app/smoke.py'"


def running_executions(region):
    """Names of RUNNING executions across every MoveMint state machine (training must not be disturbed)."""
    machines = command_json("aws", "stepfunctions", "list-state-machines", "--region", region, "--output", "json")["stateMachines"]
    running = []
    for machine in machines:
        if not machine["name"].startswith(PREFIX):
            continue
        executions = command_json("aws", "stepfunctions", "list-executions", "--region", region, "--output", "json",
                                  "--state-machine-arn", machine["stateMachineArn"], "--status-filter", "RUNNING")
        running += [f"{machine['name']}/{e['name']}" for e in executions["executions"]]
    return running


def pinned_image():
    for line in open("infra/envs/prod/api.auto.tfvars", encoding="utf-8"):
        if line.startswith("api_image"):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("No api_image in infra/envs/prod/api.auto.tfvars: run publish_api_image first.")


def https_context():
    """python.org's macOS Python has no CA certificates of its own; use certifi's when installed."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def get(url):
    with urllib.request.urlopen(url, timeout=15, context=https_context()) as response:
        return response.status, response.read().decode().strip()


def check_live(app):
    """Raise SystemExit unless the API answers, reaches the database, loads every model, and sign-in has keys."""
    status, body = get(f"{app['url']}/api/health")
    invocation = run_shell(app["instance_id"], [CHECKS], "MoveMint post-deploy checks")
    if invocation["Status"] != "Success":
        raise SystemExit(f"Post-deploy checks {invocation['Status']}:\n{invocation['StandardErrorContent'][-2000:]}")
    lines = invocation["StandardOutputContent"].splitlines()
    revision = next(json.loads(line)["revision"] for line in lines if line.startswith('{"ok"'))
    models = next(line for line in lines if line.startswith("smoke ok"))
    cognito = app["cognito"]
    keys = json.loads(get(f"https://cognito-idp.{cognito['region']}.amazonaws.com/{cognito['user_pool_id']}"
                          "/.well-known/jwks.json")[1])["keys"]
    if not keys:
        raise SystemExit("Cognito's user pool publishes no signing keys: sign-in can't work.")
    print(f"health {status} {body}\ndatabase revision {revision}\n{models}\n"
          f"cognito {len(keys)} signing key(s)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="Only list running workflows")
    args = parser.parse_args(argv)
    running = running_executions(REGION)
    if running or args.check:
        print("Running workflows:", ", ".join(running) or "none")
        if running:
            raise SystemExit("Not deploying while workflows run; wait for them to finish.")
        return

    app = app_output()
    live = command_json("aws", "ssm", "get-parameter", "--region", REGION, "--output", "json",
                        "--name", "/movemint-prod/api/IMAGE")["Parameter"]["Value"]
    if live != pinned_image():
        raise SystemExit("The IMAGE setting differs from api.auto.tfvars: plan and apply prod first.")

    invocation = run_shell(app["instance_id"], [SCRIPT], "MoveMint API deploy", timeout=300, poll=5)
    if invocation["Status"] != "Success":
        raise SystemExit(f"Deploy {invocation['Status']}:\n{invocation['StandardErrorContent'][-2000:]}")
    print(f"Deployed {live.split('@')[1][:19]}")
    check_live(app)


if __name__ == "__main__":
    main()
