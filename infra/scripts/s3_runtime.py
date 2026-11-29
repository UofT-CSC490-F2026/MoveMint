"""Environment bucket lookup and temporary CLI credentials for the operator scripts; provisions nothing."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
import subprocess

from a2.pipelines.shared.config import PROJECT_ROOT


BRIDGED = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
_bridged = {}  # credential values this process bridged from the login session; empty for exported keys


def command_json(*args, env=None):
    return json.loads(subprocess.check_output(args, text=True, cwd=PROJECT_ROOT, env=env))


def login_env():
    """This process's environment without the credentials it bridged, so the AWS CLI reads the login session.

    Credentials the operator exported themselves (aws-vault, SSO or STS keys) are kept.
    """
    return {key: value for key, value in os.environ.items()
            if key not in BRIDGED or value != _bridged.get(key)}


@dataclass(frozen=True)
class EnvironmentStorage:
    raw_bucket: str
    cleaned_bucket: str
    region: str
    environment: str = "dev"


@contextmanager
def environment_storage(environment):
    """Read environment outputs and expose temporary credentials only during a run."""
    if environment not in ("dev", "prod"):
        raise ValueError("Environment must be dev or prod")
    identity = command_json("aws", "sts", "get-caller-identity", "--output", "json", "--no-cli-pager")
    buckets = command_json("terraform", f"-chdir=a2/infra/envs/{environment}", "output", "-json", "bucket_names")
    regions = []
    for layer in ("raw", "cleaned"):
        if not buckets[layer].startswith(f"movemint-{environment}-{layer}-"):
            raise ValueError(f"Expected MoveMint {environment} {layer} bucket")
        region = command_json("aws", "s3api", "get-bucket-location", "--bucket", buckets[layer],
                              "--expected-bucket-owner", identity["Account"], "--output", "json",
                              "--no-cli-pager")["LocationConstraint"]
        regions.append("eu-west-1" if region == "EU" else region or "us-east-1")
    if regions[0] != regions[1]:
        raise ValueError(f"MoveMint {environment} bucket regions differ")
    with aws_credentials(regions[0]):
        yield EnvironmentStorage(buckets["raw"], buckets["cleaned"], regions[0], environment)


@contextmanager
def development_storage():
    """Backward-compatible development environment helper."""
    with environment_storage("dev") as storage:
        yield storage


# Kept for callers and tests written before explicit environment selection.
DevelopmentStorage = EnvironmentStorage


def credential_settings(region):
    """Current aws login credentials as environment variables (temporary; about an hour)."""
    credentials = command_json("aws", "configure", "export-credentials", "--format", "process", env=login_env())
    if not credentials.get("AccessKeyId") or not credentials.get("SecretAccessKey"):
        raise ValueError("AWS CLI returned incomplete credentials")
    return {"AWS_ACCESS_KEY_ID": credentials["AccessKeyId"],
            "AWS_SECRET_ACCESS_KEY": credentials["SecretAccessKey"],
            "AWS_SESSION_TOKEN": credentials.get("SessionToken") or "",
            "AWS_REGION": region, "AWS_DEFAULT_REGION": region}


def refresh_credentials(region):
    """Renew the bridged credentials inside aws_credentials, for long-running commands."""
    import boto3

    # Ask the login session, not the expired credentials bridged into this process's environment.
    command_json("aws", "sts", "get-caller-identity", "--output", "json", env=login_env())
    settings = credential_settings(region)
    os.environ.update(settings)
    if _bridged:
        _bridged.update((key, settings[key]) for key in BRIDGED)
    boto3.setup_default_session()  # the default session caches the credentials it first loaded


@contextmanager
def aws_credentials(region):
    """Bridge aws login credentials to Arrow and Terraform's S3 backend in memory."""
    exported = bool(os.environ.get("AWS_ACCESS_KEY_ID"))  # the operator's own keys, kept on refresh
    settings = credential_settings(region)
    previous = {key: os.environ.get(key) for key in settings}
    try:
        os.environ.update(settings)
        if not exported:
            _bridged.update((key, settings[key]) for key in BRIDGED)
        yield
    finally:
        if not exported:
            _bridged.clear()
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

