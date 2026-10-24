"""Dev bucket lookup and temporary CLI credentials for the operator scripts; provisions nothing."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
import subprocess

from a2.pipelines.shared.config import PROJECT_ROOT


def command_json(*args):
    return json.loads(subprocess.check_output(args, text=True, cwd=PROJECT_ROOT))


@dataclass(frozen=True)
class DevelopmentStorage:
    raw_bucket: str
    cleaned_bucket: str
    region: str


@contextmanager
def development_storage():
    """Read dev Terraform outputs and expose temporary credentials only during a run."""
    identity = command_json("aws", "sts", "get-caller-identity", "--output", "json", "--no-cli-pager")
    buckets = command_json("terraform", "-chdir=a2/infra/envs/dev", "output", "-json", "bucket_names")
    regions = []
    for layer in ("raw", "cleaned"):
        if not buckets[layer].startswith(f"movemint-dev-{layer}-"):
            raise ValueError("Expected MoveMint development buckets")
        region = command_json("aws", "s3api", "get-bucket-location", "--bucket", buckets[layer],
                              "--expected-bucket-owner", identity["Account"], "--output", "json",
                              "--no-cli-pager")["LocationConstraint"]
        regions.append("eu-west-1" if region == "EU" else region or "us-east-1")
    if regions[0] != regions[1]:
        raise ValueError("Development bucket regions differ")
    with aws_credentials(regions[0]):
        yield DevelopmentStorage(buckets["raw"], buckets["cleaned"], regions[0])


@contextmanager
def aws_credentials(region):
    """Bridge aws login credentials to Arrow and Terraform's S3 backend in memory."""
    credentials = command_json("aws", "configure", "export-credentials", "--format", "process")
    if not credentials.get("AccessKeyId") or not credentials.get("SecretAccessKey"):
        raise ValueError("AWS CLI returned incomplete credentials")
    settings = {"AWS_ACCESS_KEY_ID": credentials["AccessKeyId"],
                "AWS_SECRET_ACCESS_KEY": credentials["SecretAccessKey"],
                "AWS_SESSION_TOKEN": credentials.get("SessionToken") or "",
                "AWS_REGION": region, "AWS_DEFAULT_REGION": region}
    previous = {key: os.environ.get(key) for key in settings}
    try:
        os.environ.update(settings)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

