"""Build the workflow image, smoke-test it, publish it to ECR, and pin its digest for dev.

Image builds are a release step, not infrastructure: Terraform deploys only the
immutable, already-tested digest this writes to envs/dev/workflow.auto.tfvars.
"""

import argparse
import base64
from datetime import datetime, timezone
import json
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from a2.pipelines.shared.config import PROJECT_ROOT
from .s3_runtime import command_json


LOCAL_IMAGE = "movemint-workflow:local"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("workflow",), default="workflow", help="Kept for older commands")
    parser.add_argument("--skip-build", action="store_true", help="Publish the existing local image")
    parser.add_argument("--repository", help="ECR repository URL, for machines without the foundation's local state")
    args = parser.parse_args(argv)
    if args.repository:
        match = re.fullmatch(r"\d{12}\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com/[a-z0-9._/-]+", args.repository)
        if not match:
            parser.error("--repository must look like <account>.dkr.ecr.<region>.amazonaws.com/<name>")
        repository, region = args.repository, match.group(1)
    else:
        foundation = command_json("terraform", "-chdir=a2/infra/foundation", "output", "-json")
        repository, region = (foundation[name]["value"] for name in ("repository_url", "region"))
    registry, repository_name = repository.split("/", 1)
    tag = "workflow-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    image = f"{repository}:{tag}"
    if not args.skip_build:
        subprocess.run(["docker", "build", "--platform", "linux/amd64", "--memory", "2g",
                        "--cpu-period", "100000", "--cpu-quota", "100000", "-f",
                        "a2/infra/containers/workflow/Dockerfile", "-t", LOCAL_IMAGE, "."],
                       check=True, cwd=PROJECT_ROOT)
    # Imports alone miss MediaPipe's lazily loaded native libraries. Exercise
    # real CPU inference before any image is published or deployment pinned.
    subprocess.run(["docker", "run", "--rm", "--read-only", "--cpus", "1", "--memory", "2g",
                    "--mount", "type=volume,destination=/tmp", "--entrypoint", "python",
                    LOCAL_IMAGE, "/app/smoke.py"], check=True, cwd=PROJECT_ROOT)
    # Keep temporary registry credentials out of command arguments and logs.
    host = subprocess.check_output(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True).strip()
    # Isolate registry authentication from desktop credential-helper configuration.
    # Docker's temporary registry token file is removed on success or failure.
    with tempfile.TemporaryDirectory(prefix="movemint-registry-") as directory:
        docker = ["docker", "--config", directory, "--host", host]
        password = subprocess.check_output(["aws", "ecr", "get-login-password", "--region", region]).strip()
        auth = base64.b64encode(b"AWS:" + password).decode()
        (Path(directory) / "config.json").write_text(json.dumps({"auths": {registry: {"auth": auth}}}), encoding="utf-8")
        subprocess.run([*docker, "tag", LOCAL_IMAGE, image], check=True)
        # Fargate runs the tested AMD64 manifest; avoid Docker Desktop's extra
        # attestation/index tag writes conflicting with immutable ECR tags.
        subprocess.run([*docker, "push", "--platform", "linux/amd64", image], check=True)
    digest = command_json("aws", "ecr", "describe-images", "--repository-name", repository_name,
                          "--image-ids", f"imageTag={tag}", "--region", region, "--output", "json")["imageDetails"][0]["imageDigest"]
    pinned = f"{repository}@{digest}"
    release = PROJECT_ROOT / "a2/infra/envs/dev/workflow.auto.tfvars"
    release.write_text(f'# Published release: {tag}\nworkflow_image = "{pinned}"\n', encoding="utf-8")
    print(f"Pinned dev release in {release}: {pinned}. Review and apply the Terraform plan next.")


if __name__ == "__main__":
    main()
