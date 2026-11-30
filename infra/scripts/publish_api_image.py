"""Build the API image with a chosen model, smoke-test it, push it, and pin its digest for prod.

    python -m infra.scripts.publish_api_image --model form-analysis-model/artifacts/kinecal-v4/model.joblib

Like publish_image.py, a build is a release step: Terraform deploys only the tested digest this writes
to infra/envs/prod/api.auto.tfvars. The image is arm64, for the t4g demo host.
"""

import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4

from data_pipeline.shared.config import PROJECT_ROOT
from .s3_runtime import command_json

LOCAL_IMAGE = "movemint-api:local"
DOCKERFILE = "infra/containers/api/Dockerfile"
BUILD_MODEL = PROJECT_ROOT / "infra/containers/api/build/model.joblib"
RELEASE = PROJECT_ROOT / "infra/envs/prod/api.auto.tfvars"
REPOSITORY = re.compile(r"\d{12}\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com/[a-z0-9._/-]+")


def release_text(tag, pinned, model):
    return f'# Published release: {tag} (model: {model})\napi_image = "{pinned}"\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True, type=Path, help="model.joblib to serve (an evaluated, promoted artifact)")
    parser.add_argument("--repository", help="ECR repository URL, for machines without the foundation's local state")
    parser.add_argument("--skip-push", action="store_true", help="Build and smoke-test only")
    args = parser.parse_args(argv)
    model = (PROJECT_ROOT / args.model).resolve() if not args.model.is_absolute() else args.model
    if not model.is_file():
        parser.error(f"no model at {args.model}")
    if args.repository:
        match = REPOSITORY.fullmatch(args.repository)
        if not match:
            parser.error("--repository must look like <account>.dkr.ecr.<region>.amazonaws.com/<name>")
        repository, region = args.repository, match.group(1)
    else:
        foundation = command_json("terraform", "-chdir=infra/foundation", "output", "-json")
        if "repository_url" not in foundation:
            parser.error("infra/foundation has no local state here; pass --repository")
        repository, region = (foundation[name]["value"] for name in ("repository_url", "region"))

    BUILD_MODEL.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(model, BUILD_MODEL)
    subprocess.run(["docker", "build", "--platform", "linux/arm64", "-f", DOCKERFILE, "-t", LOCAL_IMAGE, "."],
                   check=True, cwd=PROJECT_ROOT)
    # Load the model and heuristics and call /api/health in the read-only image before anything is pushed.
    subprocess.run(["docker", "run", "--rm", "--read-only", "--mount", "type=tmpfs,destination=/tmp",
                    LOCAL_IMAGE, "python", "/app/smoke.py"], check=True, cwd=PROJECT_ROOT)
    if args.skip_push:
        print("Built and smoke-tested; not pushed.")
        return

    registry, repository_name = repository.split("/", 1)
    tag = "api-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    host = subprocess.check_output(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True).strip()
    # Registry credentials stay in a temporary Docker config, never in arguments or logs.
    with tempfile.TemporaryDirectory(prefix="movemint-registry-") as directory:
        docker = ["docker", "--config", directory, "--host", host]
        password = subprocess.check_output(["aws", "ecr", "get-login-password", "--region", region]).strip()
        auth = base64.b64encode(b"AWS:" + password).decode()
        (Path(directory) / "config.json").write_text(json.dumps({"auths": {registry: {"auth": auth}}}), encoding="utf-8")
        subprocess.run([*docker, "tag", LOCAL_IMAGE, f"{repository}:{tag}"], check=True)
        subprocess.run([*docker, "push", "--platform", "linux/arm64", f"{repository}:{tag}"], check=True)
    digest = command_json("aws", "ecr", "describe-images", "--repository-name", repository_name,
                          "--image-ids", f"imageTag={tag}", "--region", region, "--output", "json")["imageDetails"][0]["imageDigest"]
    pinned = f"{repository}@{digest}"
    RELEASE.write_text(release_text(tag, pinned, args.model.as_posix()), encoding="utf-8")
    print(f"Pinned {tag} in {RELEASE.relative_to(PROJECT_ROOT)}. Plan and apply prod, then deploy_api.")


if __name__ == "__main__":
    main()
