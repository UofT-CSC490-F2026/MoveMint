"""The prod demo app's Terraform output, and commands run on its API host through SSM (deploy_api, demo_users)."""

import base64
import json
import subprocess
import time

from .s3_runtime import command_json

REGION = "us-east-2"  # the workflows and the app share prod's region


def app_output():
    app = command_json("terraform", "-chdir=infra/envs/prod", "output", "-json", "app")
    if not app:
        raise SystemExit("The app isn't deployed (terraform output app is null).")
    return app


def run_shell(instance_id, commands, comment, timeout=120, poll=2):
    """Run shell commands on the host (SSM Run Command) and return the finished invocation:
    Status, StandardOutputContent, StandardErrorContent."""
    sent = command_json("aws", "ssm", "send-command", "--region", REGION, "--output", "json",
                        "--instance-ids", instance_id, "--document-name", "AWS-RunShellScript",
                        "--comment", comment, "--parameters", json.dumps({"commands": commands}))
    command_id = sent["Command"]["CommandId"]
    for _ in range(timeout // poll):
        time.sleep(poll)
        result = subprocess.run(["aws", "ssm", "get-command-invocation", "--region", REGION, "--output", "json",
                                 "--command-id", command_id, "--instance-id", instance_id],
                                capture_output=True, text=True)
        if result.returncode:
            continue  # the invocation isn't registered yet
        invocation = json.loads(result.stdout)
        if invocation["Status"] not in ("Pending", "InProgress", "Delayed"):
            return invocation
    raise SystemExit(f"{comment}: still running after {timeout} s (SSM command {command_id}).")


def run_admin(instance_id, command, options=None):
    """python -m backend.app.migrate <command> '<options>' in the API container; returns its JSON result.
    The command's log goes to stderr, shown only when it ends without a result."""
    encoded = base64.b64encode(json.dumps(options or {}).encode()).decode()
    invocation = run_shell(instance_id, [f'docker exec movemint-api python -m backend.app.migrate {command} '
                                         f'"$(echo {encoded} | base64 -d)"'], f"MoveMint admin {command}")
    try:
        return json.loads(invocation["StandardOutputContent"].strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        error = invocation["StandardErrorContent"].strip()[-1500:] or "no output"
        raise SystemExit(f"{command} {invocation['Status']}:\n{error}")
