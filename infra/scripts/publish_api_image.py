"""Build the API image with the chosen models, smoke-test it, push it, and pin its digest for prod.

    python -m infra.scripts.publish_api_image [--model form-analysis-model/artifacts/<name>/model.joblib]

--model is the sit-to-stand model, by default the one the pinned release names. The other exercises'
models are the ones form-analysis-model/exercise_models.json lists (--registry to use another). They are
copied to infra/containers/api/build/ with a registry pointing at the copies, and the image serves that
folder as /app/model.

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
BUILD = PROJECT_ROOT / "infra/containers/api/build"
REGISTRY = PROJECT_ROOT / "form-analysis-model/exercise_models.json"
RELEASE = PROJECT_ROOT / "infra/envs/prod/api.auto.tfvars"
REPOSITORY = re.compile(r"\d{12}\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com/[a-z0-9._/-]+")


def stage_models(model, registry, build=BUILD):
    """Copy the sit-to-stand model and each registry model into a clean build folder, with a registry
    of the copies (paths relative to it, as exercise_registry reads them). Returns {exercise: source}."""
    entries = json.loads(registry.read_text(encoding="utf-8"))
    sources = {"sit_to_stand": model}
    for exercise, path in entries.items():
        source = Path(path) if Path(path).is_absolute() else registry.parent / path
        if not source.is_file():
            raise FileNotFoundError(f"{registry.name} lists {exercise} at {path}, which doesn't exist")
        sources[exercise] = source
    shutil.rmtree(build, ignore_errors=True)
    build.mkdir(parents=True)
    shutil.copyfile(model, build / "model.joblib")
    for exercise in entries:
        (build / exercise).mkdir()
        shutil.copyfile(sources[exercise], build / exercise / "model.joblib")
    copied = {exercise: f"{exercise}/model.joblib" for exercise in entries}
    (build / "exercise_models.json").write_text(json.dumps(copied, indent=2) + "\n", encoding="utf-8")
    return sources


def release_text(tag, pinned, models):
    """models: {exercise: path}, as stage_models returns them (paths relative to the repository)."""
    listed = ", ".join(f"{exercise}={path}" for exercise, path in models.items())
    return f'# Published release: {tag} (models: {listed})\napi_image = "{pinned}"\n'


def pinned_model(release=RELEASE):
    """The sit-to-stand model the pinned release names, as release_text wrote it."""
    match = re.search(r"sit_to_stand=([^,)]+)", release.read_text(encoding="utf-8")) if release.is_file() else None
    return Path(match.group(1)) if match else None


def relative(path):
    path = Path(path).resolve()
    return path.relative_to(PROJECT_ROOT).as_posix() if path.is_relative_to(PROJECT_ROOT) else path.as_posix()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", type=Path,
                        help="sit-to-stand model.joblib to serve (an evaluated, promoted artifact); "
                             "default: the pinned release's")
    parser.add_argument("--registry", type=Path, default=REGISTRY,
                        help="exercise model registry (default form-analysis-model/exercise_models.json)")
    parser.add_argument("--repository", help="ECR repository URL, for machines without the foundation's local state")
    parser.add_argument("--skip-push", action="store_true", help="Build and smoke-test only")
    args = parser.parse_args(argv)
    args.model = args.model or pinned_model()
    if args.model is None:
        parser.error(f"{relative(RELEASE)} names no sit-to-stand model; pass --model")
    model = (PROJECT_ROOT / args.model).resolve() if not args.model.is_absolute() else args.model
    if not model.is_file():
        parser.error(f"no model at {args.model}")
    registry = (PROJECT_ROOT / args.registry).resolve() if not args.registry.is_absolute() else args.registry
    if not registry.is_file():
        parser.error(f"no registry at {args.registry}")
    if args.skip_push:
        repository = region = None  # only a push needs the repository
    elif args.repository:
        match = REPOSITORY.fullmatch(args.repository)
        if not match:
            parser.error("--repository must look like <account>.dkr.ecr.<region>.amazonaws.com/<name>")
        repository, region = args.repository, match.group(1)
    else:
        foundation = command_json("terraform", "-chdir=infra/foundation", "output", "-json")
        if "repository_url" not in foundation:
            parser.error("infra/foundation has no local state here; pass --repository")
        repository, region = (foundation[name]["value"] for name in ("repository_url", "region"))

    try:
        models = {exercise: relative(path) for exercise, path in stage_models(model, registry).items()}
    except (FileNotFoundError, ValueError) as error:
        parser.error(str(error))
    print("Models:", ", ".join(f"{exercise}={path}" for exercise, path in models.items()))
    subprocess.run(["docker", "build", "--platform", "linux/arm64", "-f", DOCKERFILE, "-t", LOCAL_IMAGE, "."],
                   check=True, cwd=PROJECT_ROOT)
    # Load every model and the heuristics and call /api/health in the read-only image before anything is pushed.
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
    RELEASE.write_text(release_text(tag, pinned, models), encoding="utf-8")
    print(f"Pinned {tag} in {RELEASE.relative_to(PROJECT_ROOT)}. Plan and apply prod, then deploy_api.")


if __name__ == "__main__":
    main()
