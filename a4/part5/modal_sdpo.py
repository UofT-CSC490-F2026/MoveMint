"""Detached multi-H100 SDPO with CPU preflight and a separate GPU smoke run."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

import modal

# Modal imports the entrypoint as /root/modal_sdpo.py; companion files live at
# the explicit image path, rather than next to that automatically mounted file.
HERE = Path(__file__).resolve().parent if modal.is_local() else Path("/root/a4/part5")
sys.path.insert(0, str(HERE))
from sdpo import parser, pilot_options, resolve_checkpoint, resolve_sft_tag, training_command, validate_args, validate_tag

ROOT = HERE.parents[1]
CACHE = Path("/vol/nanochat_cache/a4")
app = modal.App("movemint-a4-sdpo")
volume = modal.Volume.from_name("nanochat-vol")
secret = modal.Secret.from_name("nanochat-secrets")
image = None
if modal.is_local():
    sys.path.insert(0, str(ROOT / "a3"))
    import nanochat_modal as a3
    image = a3.image.run_commands("cd /root/nanochat && uv pip install modal")
    for name in ("modal_sdpo.py", "sdpo.py", "hypothesis.md", "pilot_plan.md"):
        image = image.add_local_file(HERE / name, "/root/a4/part5/" + name, copy=True)


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def restore_source(destination):
    target = Path("/tmp/a4-sdpo-source") / destination.name
    with zipfile.ZipFile(destination / "pretrain_source.zip") as archive:
        # Archives are created by our pretraining runner; still reject path escapes.
        for member in archive.infolist():
            resolved = (target / member.filename).resolve()
            if not resolved.is_relative_to(target.resolve()):
                raise ValueError("Unsafe path in source archive")
        archive.extractall(target)
    return target / "nanochat"


def execute(command, destination, source, stage, sft_root):
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(sft_root), PYTHONUNBUFFERED="1",
               WANDB_DIR=str(destination), A4_MODAL_COMMIT="1",
               PYTHONPATH=str(source))
    with (destination / f"{stage}.log").open("w", encoding="utf-8") as stream:
        with subprocess.Popen(command, cwd=source, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
            for line in process.stdout:
                print(line, end="", flush=True)
                stream.write(line)
                stream.flush()
            code = process.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)


@app.function(image=image, volumes={"/vol": volume}, cpu=4, memory=8192, timeout=1800)
def prepare(tag: str, sft_tag: str, sft_step: int, options: list, gpus: int = 4):
    volume.reload()
    validate_tag(tag)
    validate_tag(sft_tag)
    parent = CACHE / sft_tag
    checkpoint, step = resolve_checkpoint(parent, sft_tag, sft_step)
    destination = CACHE / tag
    worker_args = ["--sft-root", str(parent), "--sft-tag", sft_tag, "--sft-step", str(step),
                   "--output", str(destination), "--run", tag, *options]
    resolved = parser().parse_args(worker_args)
    validate_args(resolved)
    if gpus not in (1, 2, 4, 8) or resolved.examples_per_step % gpus:
        raise ValueError("Choose 1, 2, 4 or 8 GPUs and a divisible global examples-per-step")
    command = training_command("/root/nanochat/.venv/bin/python", "/root/a4/part5/sdpo.py", worker_args, gpus)
    # Source provenance belongs to the selected SFT run, not a hard-coded base tag.
    archive = parent / "pretrain_source.zip"
    if not archive.is_file():
        raise FileNotFoundError(f"Selected SFT needs its frozen pretrain_source.zip: {archive}")
    destination.mkdir(parents=True, exist_ok=False)
    status = {"status": "preparing", "tag": tag, "sft_tag": sft_tag, "sft_step": step}
    try:
        shutil.copytree(parent / "tokenizer", destination / "tokenizer")
        shared_tasks = CACHE.parent / "task_data"
        shared_tasks.mkdir(exist_ok=True)
        task_link = parent / "task_data"
        if not task_link.exists():
            raise FileNotFoundError(f"Selected SFT has no task_data directory: {task_link}")
        (destination / "task_data").symlink_to(task_link.resolve(), target_is_directory=True)
        shutil.copy(archive, destination / "pretrain_source.zip")
        for name in ("sdpo.py", "modal_sdpo.py", "hypothesis.md", "pilot_plan.md"):
            shutil.copy(HERE / name, destination / name)
        manifest = {"tag": tag, "sft_tag": sft_tag, "sft_step": step, "gpus": gpus,
                    "sft_checkpoint": str(checkpoint), "command": command,
                    "tokenizer_sha256": {name: digest(parent / "tokenizer" / name)
                                         for name in ("tokenizer.pkl", "token_bytes.pt")},
                    "source_sha256": digest(archive),
                    "implementation_sha256": {name: digest(HERE / name)
                                              for name in ("sdpo.py", "modal_sdpo.py", "hypothesis.md", "pilot_plan.md")},
                    "created_unix": time.time()}
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        source = restore_source(destination)
        execute([command[0], "-c", "from tasks.gsm8k import GSM8K; "
                 "print(len(GSM8K(subset='main', split='train'))); "
                 "print(len(GSM8K(subset='main', split='test')))"],
                destination, source, "prepare", parent)
        status["status"] = "prepared"
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        (destination / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
        volume.commit()
    return step


@app.function(image=image, secrets=[secret], volumes={"/vol": volume},
              gpu="H100:4", cpu=16, memory=65536, timeout=43200, retries=0,
              scaledown_window=2)
def train(tag: str):
    volume.reload()
    destination = CACHE / tag
    status_path = destination / "status.json"
    status = json.loads(status_path.read_text())
    if status["status"] != "prepared":
        raise ValueError(f"Run must be prepared, got {status['status']}")
    manifest = json.loads((destination / "manifest.json").read_text())
    status.update(status="running", started_unix=time.time())
    status_path.write_text(json.dumps(status, indent=2), encoding="utf-8")
    volume.commit()
    try:
        source = restore_source(destination)
        execute(manifest["command"], destination, source, "sdpo", CACHE / manifest["sft_tag"])
        result = json.loads((destination / "result.json").read_text())
        directory = destination / "chatrl_checkpoints" / tag
        step = result["final_step"]
        names = [f"model_{step:06d}.pt", f"meta_{step:06d}.json"]
        names += [f"optim_{step:06d}_rank{rank}.pt" for rank in range(manifest["gpus"])]
        for name in names:
            if not (directory / name).is_file():
                raise FileNotFoundError(directory / name)
        status.update(status="completed", **result)
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        status["ended_unix"] = time.time()
        status_path.write_text(json.dumps(status, indent=2), encoding="utf-8")
        volume.commit()
    return status


@app.function(image=image, cpu=0.25, memory=512, timeout=57600, retries=0)
def pipeline(tag: str, sft_tag: str, sft_step: int, options: list, smoke_only: bool, gpus: int = 4):
    step = prepare.remote(tag, sft_tag, sft_step, options, gpus)
    smoke_tag = tag + "-smoke-" + str(time.time_ns())
    # Preserve the actual peer count/rollout length to exercise production memory.
    smoke_options = [*options, "--max-steps", "2", "--examples-per-step", str(gpus),
                     "--eval-examples", str(max(2, gpus)), "--save-every", "1", "--eval-every", "1", "--no-wandb",
                     "--require-update"]
    prepare.remote(smoke_tag, sft_tag, step, smoke_options, gpus)
    trainer = train.with_options(gpu=f"H100:{gpus}")
    trainer.remote(smoke_tag)
    if not smoke_only:
        return trainer.remote(tag)
    return {"status": "smoke_completed", "smoke_tag": smoke_tag, "prepared_tag": tag}


@app.function(image=image, volumes={"/vol": volume}, cpu=0.25, memory=512, timeout=10800, retries=0)
def pilot_suite(prefix: str, sft_tag: str, sft_step: int, max_steps: int = 15):
    """Bounded smoke + four independent one-H100 pure-SDPO pilots. No promotion."""
    validate_tag(prefix)
    variants = pilot_options(max_steps)
    runs = [(prefix + "-" + name, options) for name, options in variants.items()]
    resolved_step = prepare.remote(runs[0][0], sft_tag, sft_step, runs[0][1], 1)
    for tag, options in runs[1:]:
        prepare.remote(tag, sft_tag, resolved_step, options, 1)
    smoke_tag = prefix + "-smoke"
    smoke_options = [*variants["ema-successes"], "--max-steps", "2", "--examples-per-step", "4",
                     "--eval-examples", "4", "--eval-every", "1", "--save-every", "2",
                     "--early-stop-drop", "-1", "--no-wandb", "--require-update"]
    prepare.remote(smoke_tag, sft_tag, resolved_step, smoke_options, 1)
    trainer = train.with_options(gpu="H100:1", cpu=8, memory=32768, timeout=5400)
    trainer.remote(smoke_tag)
    calls = [(tag, trainer.spawn(tag)) for tag, _ in runs]
    results = {}
    for tag, call in calls:
        try:
            results[tag] = call.get()
        except Exception as error:
            results[tag] = {"status": "failed", "error": str(error)}
    volume.reload()
    destination = CACHE / "sdpo-pilots" / prefix
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    volume.commit()
    print(json.dumps(results, indent=2), flush=True)
    return results


@app.local_entrypoint()
def pilots(prefix: str = "a4-d20-sdpo-pilot-v1", sft: str = "original-plus-openmath-plus-ultrachat",
           sft_tag: str = "", sft_step: int = 1123, max_steps: int = 15):
    validate_tag(prefix)
    pilot_options(max_steps)  # validate the budget before submission
    selected = resolve_sft_tag(sft, sft_tag)
    call = pilot_suite.spawn(prefix, selected, sft_step, max_steps)
    print(f"Submitted pure-SDPO pilots: {call.object_id}; SFT={selected}:{sft_step}; max_steps={max_steps}")


@app.local_entrypoint()
def full(tag: str = "a4-d20-sdpo-successes-full-v1", gpus: int = 4,
         sft: str = "original-plus-openmath-plus-ultrachat", sft_step: int = 1123):
    """One fresh SFT-to-SDPO epoch using the successful-attempts pilot settings."""
    validate_tag(tag)
    if gpus not in (1, 2, 4, 8):
        raise ValueError("Choose 1, 2, 4 or 8 GPUs")
    selected = resolve_sft_tag(sft, "")
    options = [*pilot_options()["successes"], "--max-steps", "-1",
               "--eval-every", "20", "--save-every", "20"]
    validate_args(parser().parse_args(["--sft-root", str(CACHE / selected), "--sft-tag", selected,
                                       "--sft-step", str(sft_step), "--output", str(CACHE / tag),
                                       "--run", tag, *options]))
    call = pipeline.spawn(tag, selected, sft_step, options, False, gpus)
    print(f"Submitted full pure-SDPO run {tag}: {call.object_id}; SFT={selected}:{sft_step}; GPUs={gpus}")


@app.local_entrypoint()
def main(tag: str, sft: str = "original-plus-openmath", sft_tag: str = "", sft_step: int = -1,
         smoke_only: bool = True, max_steps: int = -1, num_samples: int = 16,
         examples_per_step: int = 16, device_batch_size: int = 8, max_new_tokens: int = 256,
         sdpo_weight: float = 1.0, rl_weight: float = 0.0, feedback: str = "solution",
         eval_examples: int = 128, gpus: int = 4):
    validate_tag(tag)
    selected = resolve_sft_tag(sft, sft_tag)
    if tag == selected:
        raise ValueError("Output tag must differ from the SFT tag")
    if gpus not in (1, 2, 4, 8) or examples_per_step % gpus:
        raise ValueError("Choose 1, 2, 4 or 8 GPUs and a divisible global examples-per-step")
    options = []
    for key, value in dict(max_steps=max_steps, num_samples=num_samples, examples_per_step=examples_per_step,
                           device_batch_size=device_batch_size, max_new_tokens=max_new_tokens,
                           sdpo_weight=sdpo_weight, rl_weight=rl_weight, feedback=feedback,
                           eval_examples=eval_examples).items():
        options.extend(["--" + key.replace("_", "-"), str(value)])
    # Fail locally for invalid settings before submitting any remote work.
    validate_args(parser().parse_args(["--sft-root", str(CACHE / selected), "--sft-tag", selected,
                                       "--sft-step", str(sft_step), "--output", str(CACHE / tag),
                                       "--run", tag, *options]))
    call = pipeline.spawn(tag, selected, sft_step, options, smoke_only, gpus)
    print(f"Submitted {tag}: {call.object_id}; SFT={selected}, step={sft_step}; GPUs={gpus}; smoke_only={smoke_only}")
