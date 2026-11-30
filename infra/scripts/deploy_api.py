"""Restart the demo API host on the image pinned in prod, after checking nothing else is running.

    python -m infra.scripts.deploy_api            # refuses while any MoveMint workflow is running
    python -m infra.scripts.deploy_api --check    # only report running workflows

Order: publish_api_image.py → terraform plan/apply prod (updates the IMAGE setting) → this script, which
runs the host's /opt/movemint/movemint-api.sh through SSM (migrations, then the new container; ~30 s
without the API) and checks /api/health through CloudFront.
"""

import argparse
import json
import subprocess
import time
import ssl
import urllib.request

from .s3_runtime import command_json

PREFIX = "movemint-"
SCRIPT = "/opt/movemint/movemint-api.sh"
REGION = "us-east-2"  # the workflows and the app share prod's region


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

    app = command_json("terraform", "-chdir=infra/envs/prod", "output", "-json", "app")
    if not app:
        raise SystemExit("The app isn't deployed (terraform output app is null).")
    region = app["cognito"]["region"]

    live = command_json("aws", "ssm", "get-parameter", "--region", region, "--output", "json",
                        "--name", "/movemint-prod/api/IMAGE")["Parameter"]["Value"]
    if live != pinned_image():
        raise SystemExit("The IMAGE setting differs from api.auto.tfvars: plan and apply prod first.")

    command = command_json("aws", "ssm", "send-command", "--region", region, "--output", "json",
                           "--instance-ids", app["instance_id"], "--document-name", "AWS-RunShellScript",
                           "--comment", "MoveMint API deploy", "--parameters", json.dumps({"commands": [SCRIPT]}))
    command_id = command["Command"]["CommandId"]
    for _ in range(60):
        time.sleep(5)
        result = subprocess.run(["aws", "ssm", "get-command-invocation", "--region", region, "--output", "json",
                                 "--command-id", command_id, "--instance-id", app["instance_id"]],
                                capture_output=True, text=True)
        if result.returncode:
            continue  # the invocation isn't registered yet
        invocation = json.loads(result.stdout)
        if invocation["Status"] in ("Pending", "InProgress", "Delayed"):
            continue
        if invocation["Status"] != "Success":
            raise SystemExit(f"Deploy {invocation['Status']}:\n{invocation['StandardErrorContent'][-2000:]}")
        break
    else:
        raise SystemExit(f"Deploy still running after 5 minutes (SSM command {command_id}).")

    with urllib.request.urlopen(f"{app['url']}/api/health", timeout=15, context=https_context()) as response:
        print(f"Deployed {live.split('@')[1][:19]}; health {response.status} {response.read().decode().strip()}")


if __name__ == "__main__":
    main()
