"""Detached original, OpenMath, UltraChat, and combined SFT from the completed D20 checkpoint."""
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
BASE_TAG = "a4-baseline-d20-s42-r2"
BASE_STEP = 4980
CACHE = Path("/vol/nanochat_cache/a4")
DATA = CACHE / "openmath-train_1M-gsm8k-v1"
ULTRACHAT_DATA = CACHE / "ultrachat_200k-train_sft-ctx2048-v1"
MIXTURES = ("openmath", "original", "original-plus-openmath", "original-plus-ultrachat",
            "original-plus-openmath-plus-ultrachat")
app = modal.App("movemint-a4-sft")
volume = modal.Volume.from_name("nanochat-vol")
secret = modal.Secret.from_name("nanochat-secrets")
image = None
if modal.is_local() and "--worker" not in sys.argv:
    sys.path.insert(0, str(ROOT / "a3"))
    import nanochat_modal as a3
    image = (a3.image.run_commands("cd /root/nanochat && uv pip install modal")
             .add_local_file(__file__, "/root/a4/modal_sft.py", copy=True)
             .add_local_file(ROOT / "a4/part2/openmath_data.py", "/root/a4/openmath_data.py", copy=True)
             .add_local_file(ROOT / "a4/part2/ultrachat_data.py", "/root/a4/ultrachat_data.py", copy=True))


def restored_source():
    """Use the exact nanochat code saved by pretraining, then apply our SFT adapter."""
    target = Path("/tmp/a4-sft-source")
    with zipfile.ZipFile(CACHE / BASE_TAG / "source.zip") as archive:
        # The archive is produced by our own pretraining runner.
        archive.extractall(target)
    return target / "nanochat"


def execute(command, destination, stage, source, extra_env=None):
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(destination), PYTHONUNBUFFERED="1",
               A4_SOURCE=str(source), A4_TAG=destination.name, A4_DATA=str(DATA),
               A4_ULTRACHAT_DATA=str(ULTRACHAT_DATA),
               WANDB_DIR=str(destination), **(extra_env or {}))
    with (destination / f"{stage}.log").open("w", encoding="utf-8") as output:
        with subprocess.Popen(command, cwd=source, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
            for line in process.stdout:
                print(line, end="", flush=True)
                output.write(line)
                output.flush()
            code = process.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)


@app.function(image=image, secrets=[secret], volumes={"/vol": volume},
              cpu=8, memory=16384, timeout=10800, retries=0)
def prepare(tag: str, mixture: str = "openmath"):
    import shutil
    if mixture not in MIXTURES:
        raise ValueError(mixture)
    volume.reload()
    destination = CACHE / tag
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite {destination}")
    base = CACHE / BASE_TAG
    checkpoint = base / "base_checkpoints" / BASE_TAG
    for name in (f"model_{BASE_STEP:06d}.pt", f"meta_{BASE_STEP:06d}.json",
                 f"optim_{BASE_STEP:06d}_rank0.pt"):
        if not (checkpoint / name).is_file():
            raise FileNotFoundError(checkpoint / name)
    destination.mkdir(parents=True)
    shutil.copytree(base / "tokenizer", destination / "tokenizer")
    (destination / "base_checkpoints").symlink_to(base / "base_checkpoints", target_is_directory=True)
    shared_tasks = CACHE.parent / "task_data"
    shared_tasks.mkdir(exist_ok=True)
    (destination / "task_data").symlink_to(shared_tasks, target_is_directory=True)
    source = restored_source()
    status = {"status": "preparing", "tag": tag, "started_unix": time.time()}
    (destination / "status.json").write_text(json.dumps(status, indent=2))
    volume.commit()
    try:
        execute(["/root/nanochat/.venv/bin/python", "/root/a4/modal_sft.py", "--worker", "prepare"],
                destination, "prepare", source, {"A4_MIXTURE": mixture})
        manifest = json.loads((destination / "dataset_manifest.json").read_text())
        manifest.update(base_tag=BASE_TAG, base_step=BASE_STEP, tag=tag, mixture=mixture,
                        optimization="nanochat chat_sft defaults; inherited batch sizes and LRs; one epoch",
                        evaluation="524288 validation tokens every 200 steps; GSM8K first 128 test questions before/after",
                        validation_data="OpenMath held-out 1%" if mixture == "openmath" else "Unchanged original nanochat validation mixture",
                        deviations=["Data mixture: " + mixture,
                                    "OpenMath uses grouped 1% validation and removes over-context examples",
                                    "UltraChat (train_sft) skips conversations over 2048 tokens instead of truncating them",
                                    "Smaller validation budget; ChatCORE replaced by paired GSM8K evaluation",
                                    "Periodic checkpoints every 250 optimizer steps"])
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2))
        shutil.copy("/root/a4/modal_sft.py", destination / "modal_sft.py")
        shutil.copy("/root/a4/openmath_data.py", destination / "openmath_data.py")
        shutil.copy("/root/a4/ultrachat_data.py", destination / "ultrachat_data.py")
        shutil.copy(base / "source.zip", destination / "pretrain_source.zip")
        status["status"] = "prepared"
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        (destination / "status.json").write_text(json.dumps(status, indent=2))
        volume.commit()


@app.function(image=image, secrets=[secret], volumes={"/vol": volume},
              gpu="H100:1", cpu=8, memory=32768, timeout=43200, retries=0,
              scaledown_window=2)
def train(tag: str, smoke: bool = False, mixture: str = "openmath"):
    import shutil
    volume.reload()
    destination = CACHE / tag
    if smoke:
        destination.mkdir(parents=True, exist_ok=False)
        shutil.copytree(CACHE / BASE_TAG / "tokenizer", destination / "tokenizer")
        (destination / "base_checkpoints").symlink_to(CACHE / BASE_TAG / "base_checkpoints", target_is_directory=True)
        (destination / "task_data").symlink_to(CACHE.parent / "task_data", target_is_directory=True)
        parent_tag = tag.rsplit("-smoke-", 1)[0]
        shutil.copy(CACHE / parent_tag / "manifest.json", destination / "manifest.json")
    source = restored_source()
    args = [f"--model-tag={BASE_TAG}", f"--model-step={BASE_STEP}", f"--run={tag}",
            "--eval-every=200", "--eval-tokens=524288", "--chatcore-every=-1"]
    if smoke:
        args += ["--num-iterations=4", "--total-batch-size=32768", "--eval-tokens=32768"]
    command = ["/root/nanochat/.venv/bin/python", "/root/a4/modal_sft.py", "--worker", "train", *args]
    status = {"status": "running", "tag": tag, "smoke": smoke, "command": command,
              "mixture": mixture,
              "base_tag": BASE_TAG, "base_step": BASE_STEP, "started_unix": time.time()}
    status_path = destination / "status.json"
    status_path.write_text(json.dumps(status, indent=2))
    volume.commit()
    try:
        execute(command, destination, "sft", source,
                {"A4_SMOKE": str(int(smoke)), "A4_MIXTURE": mixture})
        output = destination / "chatsft_checkpoints" / tag
        steps = sorted(int(p.stem.split("_")[1]) for p in output.glob("model_*.pt"))
        if not steps or steps[-1] < 1:
            raise RuntimeError("Training returned without an updated checkpoint")
        step = steps[-1]
        for name in (f"model_{step:06d}.pt", f"meta_{step:06d}.json", f"optim_{step:06d}_rank0.pt"):
            if not (output / name).is_file():
                raise FileNotFoundError(output / name)
        status.update(status="completed", final_step=step, checkpoint=str(output))
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        status["ended_unix"] = time.time()
        status_path.write_text(json.dumps(status, indent=2))
        volume.commit()
    print(json.dumps(status, indent=2))


@app.function(image=image, cpu=0.25, memory=512, timeout=57600, retries=0)
def pipeline(tag: str, mixture: str = "openmath"):
    prepare.remote(tag, mixture)
    train.remote(tag + "-smoke-" + str(time.time_ns()), smoke=True, mixture=mixture)
    train.remote(tag, mixture=mixture)


@app.function(image=image, cpu=0.25, memory=512, timeout=57600, retries=0)
def comparison_pipeline(prefix: str):
    runs = [(prefix + "-original", "original"),
            (prefix + "-original-plus-openmath1m", "original-plus-openmath")]
    # Prepare shared original datasets once before concurrent GPU jobs access them.
    for tag, mixture in runs:
        prepare.remote(tag, mixture)
    checks = [train.spawn(tag + "-smoke-" + str(time.time_ns()), smoke=True, mixture=mixture)
              for tag, mixture in runs]
    for check in checks:
        check.get()
    calls = [train.spawn(tag, mixture=mixture) for tag, mixture in runs]
    for call in calls:
        call.get()


@app.local_entrypoint()
def main(tag: str = "a4-d20-openmath1m-sft-s42-r2", comparison: bool = False, mixture: str = "openmath"):
    if not tag or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in tag):
        raise ValueError("Tag must contain only letters, digits, hyphens and underscores")
    if mixture not in MIXTURES:
        raise ValueError(f"mixture must be one of {MIXTURES}")
    call = comparison_pipeline.spawn(tag) if comparison else pipeline.spawn(tag, mixture)
    print(f"Submitted {tag}: {call.object_id}")


def adapted_sft(source, mixture="openmath"):
    """Targeted adapter around the frozen upstream script; retain its optimizer/packing."""
    text = (source / "scripts/chat_sft.py").read_text()
    start = text.index("train_tasks = [")
    end = text.index("# DataLoader is defined here", start)
    if mixture == "openmath":
        block = '''from openmath_data import OpenMathTask
train_dataset = OpenMathTask(os.environ["A4_DATA"], "train")
val_dataset = OpenMathTask(os.environ["A4_DATA"], "val")
print0(f"OpenMath: {len(train_dataset):,} train / {len(val_dataset):,} validation rows")
'''
    elif mixture in ("original", "original-plus-openmath", "original-plus-ultrachat",
                     "original-plus-openmath-plus-ultrachat"):
        block = text[start:end]
        if "plus-openmath" in mixture:
            block = block.replace("train_dataset = TaskMixture(train_tasks)",
                                  'from openmath_data import OpenMathTask\n'
                                  'train_tasks.append(OpenMathTask(os.environ["A4_DATA"], "train"))\n'
                                  'train_dataset = TaskMixture(train_tasks)')
        if "plus-ultrachat" in mixture:
            block = block.replace("train_dataset = TaskMixture(train_tasks)",
                                  'from ultrachat_data import UltraChatTask\n'
                                  'train_tasks.append(UltraChatTask(os.environ["A4_ULTRACHAT_DATA"]))\n'
                                  'train_dataset = TaskMixture(train_tasks)')
    else:
        raise ValueError(mixture)
    text = text[:start] + block + text[end:]
    # The upstream counter counts microbatches, while the CLI promises optimizer steps.
    # One batch is prefetched before the loop; stop after N updates, not N-1.
    text = text.replace("0 < args.num_iterations <= it and split", "0 < args.num_iterations * grad_accum_steps < it and split")
    text = text.replace("approx_progress = it / args.num_iterations", "approx_progress = min(1.0, (it - 1) / (args.num_iterations * grad_accum_steps))")
    needle = "    if last_step:\n        output_dirname = args.model_tag if args.model_tag else f\"d{depth}\""
    replacement = "    if last_step or (step > 0 and step % 250 == 0):\n        output_dirname = args.run"
    if text.count(needle) != 1:
        raise ValueError("Unexpected upstream checkpoint block")
    text = text.replace(needle, replacement)
    # Dataset size is known only at runtime; log the resolved inherited settings too.
    text = text.replace("orig_model = model", "wandb_run.config.update(vars(args), allow_val_change=True)\norig_model = model")
    return text


def worker():
    source = Path(os.environ["A4_SOURCE"])
    sys.path.insert(0, str(source))
    sys.path.insert(0, "/root/a4")
    mixture = os.environ.get("A4_MIXTURE", "openmath")
    if sys.argv[2] == "prepare":
        manifest = {"mixture": mixture}
        if mixture != "openmath":
            from tasks.smoltalk import SmolTalk
            from tasks.mmlu import MMLU
            from tasks.gsm8k import GSM8K
            # Match the frozen chat_sft.py defaults exactly, including validation.
            counts = {}
            for name, constructor in [
                ("smoltalk_train", lambda: SmolTalk(split="train")),
                ("smoltalk_val", lambda: SmolTalk(split="test")),
                ("mmlu_train", lambda: MMLU(subset="all", split="auxiliary_train")),
                ("mmlu_val", lambda: MMLU(subset="all", split="test", stop=5200)),
                ("gsm8k_train", lambda: GSM8K(subset="main", split="train")),
                ("gsm8k_val", lambda: GSM8K(subset="main", split="test", stop=420)),
            ]:
                task = constructor()
                counts[name] = len(task)
                print(f"Prepared {name}: {len(task):,} rows", flush=True)
                del task
            manifest["original_counts"] = counts
            manifest["original_repetitions"] = {"smoltalk": 1, "mmlu": 3, "gsm8k": 4}
            manifest["original_train_rows"] = counts["smoltalk_train"] + 3 * counts["mmlu_train"] + 4 * counts["gsm8k_train"]
        if "openmath" in mixture:
            from nanochat.tokenizer import get_tokenizer
            from openmath_data import prepare_dataset
            manifest["openmath"] = prepare_dataset(DATA, get_tokenizer())
        if "ultrachat" in mixture:
            from nanochat.tokenizer import get_tokenizer
            from ultrachat_data import prepare_dataset as prepare_ultrachat
            manifest["ultrachat"] = prepare_ultrachat(ULTRACHAT_DATA, get_tokenizer())
        (Path(os.environ["NANOCHAT_BASE_DIR"]) / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2))
        print(json.dumps(manifest, indent=2))
        return
    import wandb
    from nanochat import checkpoint_manager
    original_init = wandb.init
    original_save = checkpoint_manager.save_checkpoint
    destination = Path(os.environ["NANOCHAT_BASE_DIR"])
    smoke = os.environ["A4_SMOKE"] == "1"

    def tracked_init(*args, **kwargs):
        kwargs.update(project="nanochat-a4", id=os.environ["A4_TAG"], group="a4-sft-comparison",
                      resume="allow")
        kwargs.setdefault("config", {}).update(dataset_manifest=json.loads((destination / "manifest.json").read_text()),
                                                base_tag=BASE_TAG, base_step=BASE_STEP, smoke=smoke, mixture=mixture)
        run = original_init(*args, **kwargs)
        (destination / "wandb.json").write_text(json.dumps({"id": run.id, "url": run.url}, indent=2))
        return run

    def durable_save(*args, **kwargs):
        original_save(*args, **kwargs)
        volume.commit()

    wandb.init = tracked_init
    checkpoint_manager.save_checkpoint = durable_save
    text = adapted_sft(source, mixture)
    path = destination / "chat_sft_adapted.py"
    path.write_text(text)
    # Evaluate the exact same held-out GSM8K questions with identical generation settings.
    # run_chat_eval does not modify the model; evaluation runs before compile and after training.
    if not smoke:
        before = '''
from nanochat.engine import Engine
from scripts.chat_eval import run_chat_eval
model.eval()
before_accuracy = run_chat_eval("GSM8K", model, tokenizer, Engine(model, tokenizer), max_problems=128)
wandb_run.log({"gsm8k/pretrained_accuracy": before_accuracy, "gsm8k/examples": 128})
(Path(os.environ["NANOCHAT_BASE_DIR"]) / "gsm8k_before.json").write_text(json.dumps({"accuracy": before_accuracy, "examples": 128}))
model.train()
'''
        after = '''
orig_model.eval()
after_accuracy = run_chat_eval("GSM8K", orig_model, tokenizer, Engine(orig_model, tokenizer), max_problems=128)
wandb_run.log({"gsm8k/sft_accuracy": after_accuracy, "gsm8k/examples": 128})
(Path(os.environ["NANOCHAT_BASE_DIR"]) / "gsm8k_after.json").write_text(json.dumps({"accuracy": after_accuracy, "examples": 128}))
'''
        text = "from pathlib import Path\nimport json\n" + text
        text = text.replace("orig_model = model", before + "\norig_model = model")
        text = text.replace("wandb_run.finish()", after + "\nwandb_run.finish()")
        path.write_text(text)
    sys.argv = [str(path), *sys.argv[3:]]
    exec(compile(text, str(path), "exec"), {"__name__": "__main__", "__file__": str(path)})


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--worker":
    worker()
