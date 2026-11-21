"""A4 baseline pretraining, using the frozen A3 nanochat implementation."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

import modal

# Repository root, used only locally to build the image. Inside Modal containers this
# file is copied to /root/<name>.py, which has no grandparent directory.
_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[2] if len(_HERE.parents) > 2 else _HERE.parent
app = modal.App("movemint-a4-pretrain")
volume = modal.Volume.from_name("nanochat-vol")
secret = modal.Secret.from_name("nanochat-secrets")
CACHE = Path("/vol/nanochat_cache")
image = None
if modal.is_local() and "--worker" not in sys.argv:
    sys.path.insert(0, str(ROOT / "a3"))
    import nanochat_modal as a3
    image = (a3.image.run_commands("cd /root/nanochat && uv pip install modal")
             .add_local_file(__file__, "/root/a4/modal_pretrain.py", copy=True))


def location(tag):
    return CACHE / "a4" / tag


@app.function(image=image, secrets=[secret], volumes={"/vol": volume},
              cpu=2, memory=4096, timeout=600, retries=0)
def prepare(tag: str, resume_step: int = -1, depth: int = 20):
    import shutil

    volume.reload()
    destination = location(tag)
    if resume_step < 0 and destination.exists():
        raise FileExistsError(f"Refusing to overwrite {destination}; choose a new tag or resume explicitly")
    required = [CACHE / "tokenizer" / name for name in ("tokenizer.pkl", "token_bytes.pt")]
    # Validate all cached shards before launching the larger d20 baseline.
    required += [CACHE / "base_data_climbmix" / f"shard_{i:05d}.parquet" for i in range(150)]
    required += [CACHE / "base_data_climbmix" / "shard_06542.parquet"]
    missing = [str(p) for p in required if not p.is_file() or not p.stat().st_size]
    if missing:
        raise FileNotFoundError(f"Prepare the A3 data/tokenizer first; missing: {missing}")
    if resume_step >= 0:
        checkpoint = destination / "base_checkpoints" / tag
        for name in (f"model_{resume_step:06d}.pt", f"meta_{resume_step:06d}.json",
                     f"optim_{resume_step:06d}_rank0.pt"):
            if not (checkpoint / name).is_file():
                raise FileNotFoundError(checkpoint / name)
        return
    destination.mkdir(parents=True)
    shutil.copytree(CACHE / "tokenizer", destination / "tokenizer")
    (destination / "base_data_climbmix").symlink_to(CACHE / "base_data_climbmix", target_is_directory=True)
    with zipfile.ZipFile(destination / "source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in Path("/root/nanochat").rglob("*"):
            if path.is_file() and not any(part in {".venv", ".git", "__pycache__", ".pytest_cache", "wandb"} for part in path.parts):
                archive.write(path, "nanochat/" + str(path.relative_to("/root/nanochat")))
        archive.write("/root/a4/modal_pretrain.py", "modal_pretrain.py")
    manifest = {"tag": tag, "variant": "baseline", "depth": depth, "seed": 42,
                "gpu": "H100:1", "ratio": 12, "context": 2048,
                "tokenizer_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in required[:2]},
                "source_sha256": hashlib.sha256((destination / "source.zip").read_bytes()).hexdigest(),
                "created_unix": time.time(), "wandb_project": "nanochat-a4"}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2))
    volume.commit()
    print(json.dumps(manifest, indent=2))


@app.function(image=image, secrets=[secret], volumes={"/vol": volume},
              gpu="H100:1", cpu=8, memory=32768, timeout=43200, retries=0,
              scaledown_window=2)
def train(tag: str, smoke: bool = False, resume_step: int = -1, depth: int = 20):
    volume.reload()
    destination = location(tag)
    if smoke and resume_step >= 0:
        raise ValueError("Smoke tests cannot resume")
    args = [f"--depth={depth}", "--seed=42", "--max-seq-len=2048", "--window-pattern=SSSL",
            "--target-param-data-ratio=12", f"--device-batch-size={16 if depth >= 20 else 32}", "--fp8",
            f"--model-tag={tag}", f"--run={tag}", "--wandb-group=a4-baseline",
            "--save-every=250", "--core-metric-every=-1", "--sample-every=-1"]
    if smoke:
        args += ["--num-iterations=4", "--eval-every=4", "--eval-tokens=524288"]
    if resume_step >= 0:
        args += [f"--resume-from-step={resume_step}"]
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(destination), A4_TAG=tag,
               WANDB_DIR=str(destination), PYTHONUNBUFFERED="1")
    attempt = f"resume-{resume_step}" if resume_step >= 0 else "pretrain"
    log = destination / f"{attempt}.log"
    if log.exists():
        raise FileExistsError(log)
    command = ["uv", "run", "python", "/root/a4/modal_pretrain.py", "--worker", *args]
    status = {"tag": tag, "status": "running", "smoke": smoke, "command": command,
              "started_unix": time.time(), "resume_step": resume_step}
    status_path = destination / "status.json"
    status_path.write_text(json.dumps(status, indent=2))
    volume.commit()
    try:
        with log.open("w", encoding="utf-8") as output:
            with subprocess.Popen(command, cwd="/root/nanochat", env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
                for line in process.stdout:
                    print(line, end="", flush=True)
                    output.write(line)
                    output.flush()
                returncode = process.wait()
        if returncode:
            raise subprocess.CalledProcessError(returncode, command)
        status["status"] = "completed"
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        status["ended_unix"] = time.time()
        status_path.write_text(json.dumps(status, indent=2))
        volume.commit()
    print(f"Saved reusable base model: {destination}/base_checkpoints/{tag}")


@app.function(image=image, cpu=0.25, memory=512, timeout=45000, retries=0)
def pipeline(tag: str, resume_step: int, smoke_only: bool, depth: int):
    if depth not in (12, 20):
        raise ValueError("Supported baseline depths: 12, 20")
    if not tag or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in tag):
        raise ValueError("Tag must contain only letters, digits, hyphens and underscores")
    if resume_step >= 0 and smoke_only:
        raise ValueError("Cannot combine resume and smoke-only")
    if resume_step < 0:
        smoke_tag = tag + "-smoke-" + str(time.time_ns())
        prepare.remote(smoke_tag, depth=depth)
        train.remote(smoke_tag, smoke=True, depth=depth)
        if smoke_only:
            return
    prepare.remote(tag, resume_step, depth=depth)
    train.remote(tag, resume_step=resume_step, depth=depth)


@app.local_entrypoint()
def main(tag: str = "", depth: int = 20, resume_step: int = -1, smoke_only: bool = False):
    tag = tag or f"a4-baseline-d{depth}-s42"
    # Submit without a local result waiter, which can cancel on client shutdown.
    # Use modal run --detach so the submitted pipeline stays alive independently.
    call = pipeline.spawn(tag, resume_step, smoke_only, depth)
    print(f"Submitted {tag}: {call.object_id}")


def worker():
    """Keep baseline training intact; commit each complete save and record W&B identity."""
    import runpy
    import wandb
    from nanochat import checkpoint_manager

    init = wandb.init

    def tracked_init(*args, **kwargs):
        kwargs.update(project="nanochat-a4", id=os.environ["A4_TAG"], resume="allow")
        run = init(*args, **kwargs)
        (Path(os.environ["NANOCHAT_BASE_DIR"]) / "wandb.json").write_text(
            json.dumps({"id": run.id, "url": run.url, "project": run.project}, indent=2))
        return run

    wandb.init = tracked_init
    original_save = checkpoint_manager.save_checkpoint

    def durable_save(*args, **kwargs):
        original_save(*args, **kwargs)
        # This runner uses one GPU: all optimizer and weight files are now closed.
        volume.commit()

    checkpoint_manager.save_checkpoint = durable_save
    sys.argv = ["scripts.base_train", *sys.argv[2:]]
    runpy.run_module("scripts.base_train", run_name="__main__")


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--worker":
    sys.path.insert(0, "/root/nanochat")
    worker()
