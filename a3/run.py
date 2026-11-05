"""Run baseline nanochat or an experiment in an isolated source copy."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--patch", default="baseline", help="baseline or a patch name in experiments (e.g. part4)")
    cli.add_argument("--target", choices=("local", "modal"), default="local")
    cli.add_argument("--module", help="Python module to run; defaults to scripts.part4 for part4, scripts.base_train otherwise")
    cli.add_argument("--data-dir", type=Path, default=ROOT / "cache", help="shared local dataset/tokenizer/checkpoint cache")
    cli.add_argument("--output-dir", type=Path, default=ROOT / "outputs")
    cli.add_argument("--gpu", default="L4", help="Modal GPU type, or none for CPU preparation")
    cli.add_argument("--timeout", type=int, default=3600, help="Modal timeout in seconds")
    cli.add_argument("--dry-run", action="store_true", help="print the plan without creating files or launching compute")
    cli.add_argument("args", nargs=argparse.REMAINDER, help="module arguments after --")
    return cli


def make_plan(args):
    name = args.patch.removesuffix(".patch")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Patch names must contain only letters, digits, underscores or hyphens")
    patch = None if name == "baseline" else ROOT / "experiments" / name / f"{name}.patch"
    if patch is not None and not patch.is_file():
        raise ValueError(f"Patch does not exist: {patch}")
    module = args.module or ("scripts.part4" if name == "part4" else "scripts.base_train")
    if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", module):
        raise ValueError("--module must be a dotted Python module name")
    module_args = args.args[1:] if args.args[:1] == ["--"] else args.args
    if args.target == "modal" and module == "scripts.part4" and not any(a.split("=")[0] == "--device-type" for a in module_args):
        module_args = ["--device-type", "cpu" if args.gpu.lower() == "none" else "cuda", *module_args]
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S_%fZ}_{name}"
    if module == "scripts.base_train" and not any(a.split("=")[0] == "--model-tag" for a in module_args):
        module_args = ["--model-tag", run_id, *module_args]
    return dict(run_id=run_id, patch=name, module=module, args=module_args,
                target=args.target, data_dir=str(args.data_dir.resolve()),
                output_dir=str(args.output_dir.resolve()), gpu=args.gpu, timeout=args.timeout)


def execute(plan):
    """Called locally and inside the Modal container. Never edits the source tree."""
    run_dir = Path(plan["output_dir"]) / plan["run_id"]
    run_dir.mkdir(parents=True, exist_ok=False)
    data_dir = Path(plan["data_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    metadata = dict(plan, status="running", python=sys.version)
    manifest = run_dir / "run.json"
    patch = None if plan["patch"] == "baseline" else ROOT / "experiments" / plan["patch"] / f"{plan['patch']}.patch"
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(data_dir), NANOCHAT_RUN_DIR=str(run_dir),
               PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    # The copied tree must take precedence over any caller-provided import path.
    env.pop("PYTHONPATH", None)
    log_path = run_dir / f"{plan['run_id']}.log"
    print(f"Run output: {run_dir}", flush=True)
    manifest.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    try:
        with tempfile.TemporaryDirectory(prefix="nanochat-") as temporary:
            source = Path(temporary) / "nanochat"
            shutil.copytree(ROOT / "nanochat", source,
                            ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache"))
            metadata["source_sha256"] = source_digest(source)
            if patch is not None:
                metadata.update(prepare_experiment(source, patch, run_dir))
            command = [sys.executable, "-m", plan["module"], *plan["args"]]
            metadata["command"] = command
            manifest.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
            with log_path.open("w", encoding="utf-8") as log:
                with subprocess.Popen(command, cwd=source, env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as child:
                    try:
                        for line in child.stdout:
                            log.write(line)
                            log.flush()
                            print(line, end="", flush=True)
                        code = child.wait()
                    except BaseException:
                        child.terminate()
                        child.wait()
                        raise
            metadata["returncode"] = code
            if code:
                raise subprocess.CalledProcessError(code, command)
        metadata["status"] = "completed"
    except BaseException as error:
        metadata.update(status="failed", error=str(error))
        raise
    finally:
        metadata["finished_at"] = datetime.now(timezone.utc).isoformat()
        manifest.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return str(run_dir)


def prepare_experiment(source, patch, run_dir):
    """Snapshot the experiment, apply upstream edits, and copy its new files."""
    snapshot = run_dir / patch.name
    shutil.copyfile(patch, snapshot)
    metadata = apply_experiment_patch(source, snapshot)
    files = patch.parent
    if files.is_dir():
        saved_files = run_dir / files.name
        shutil.copytree(files, saved_files,
                        ignore=shutil.ignore_patterns(patch.name, "__pycache__", ".pytest_cache"))
        for path in sorted(p for p in saved_files.rglob("*") if p.is_file()):
            relative = path.relative_to(saved_files)
            destination = source / relative
            if destination.exists():
                raise ValueError(f"Experiment files must be new; use the patch to edit {relative}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
        metadata["experiment_files_sha256"] = source_digest(saved_files)
    return metadata


def normalize_text_line_endings(path):
    """Normalize UTF-8 text only; leave binary assets and the original tree alone."""
    data = path.read_bytes()
    if b"\r\n" not in data or b"\0" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    path.write_bytes(data.replace(b"\r\n", b"\n"))
    return True


def apply_experiment_patch(source, snapshot):
    # Modal uploads Windows files verbatim. Canonicalize the disposable tree and
    # patch snapshot so applying patches does not depend on the host Git config.
    normalized = sum(normalize_text_line_endings(path) for path in source.rglob("*") if path.is_file())
    normalize_text_line_endings(snapshot)
    for flags in (["--check"], []):
        subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false",
                        "apply", *flags, str(snapshot)], cwd=source, check=True)
    return dict(patch_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                normalized_source_files=normalized)


def source_digest(source):
    digest = hashlib.sha256()
    for path in sorted(p for p in source.rglob("*") if p.is_file()):
        digest.update(path.relative_to(source).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cli = parser()
    args = cli.parse_args()
    try:
        plan = make_plan(args)
    except ValueError as error:
        cli.error(str(error))
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return
    if args.target == "modal":
        from modal_runner import launch
        launch(plan)
    else:
        execute(plan)


if __name__ == "__main__":
    main()
