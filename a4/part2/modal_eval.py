"""Part Two evaluation: full chat_eval on the SFT checkpoints and CORE on the pretrained baseline.

Same conventions as modal_sft.py: the nanochat source is restored from the pretraining
source.zip, every evaluation gets a fresh folder, and the training runs are only read.

  nanochat_cache/a4/eval/<tag>/
    chatsft_checkpoints -> ../../<tag>/chatsft_checkpoints    (SFT runs, read-only)
    base_checkpoints    -> ../../<base>/base_checkpoints      (pretrained baseline, read-only)
    tokenizer/  task_data -> shared  eval_bundle -> shared (CORE only)
    chat_eval.log  core.log  base_eval/<model>.csv  results.json  status.json

SFT checkpoints: all of ARC-Easy, ARC-Challenge, MMLU, GSM8K (1,319) and HumanEval, plus ChatCORE.
Pretrained baseline: CORE, and the multiple-choice chat tasks (ARC-Easy, ARC-Challenge, MMLU).
Generation settings are chat_eval's defaults (greedy, 512 new tokens), the same as the
128-question GSM8K check in modal_sft.py.

  modal run --detach a4/part2/modal_eval.py                  # baseline + the four Part Two SFT runs
  modal run a4/part2/modal_eval.py --smoke                   # 8 problems per task; waits and prints results
  modal run --detach a4/part2/modal_eval.py --tags a4-d20-sft-compare-s42-original
"""
import json
import os
from pathlib import Path
import re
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
SFT_TAGS = ("a4-d20-sft-compare-s42-original",
            "a4-d20-sft-compare-s42-original-plus-openmath1m",
            "a4-d20-sft-compare-s42-original-plus-ultrachat",
            "a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat")
BASE_CHAT_TASKS = "ARC-Easy|ARC-Challenge|MMLU"
app = modal.App("movemint-a4-eval")
volume = modal.Volume.from_name("nanochat-vol")
secret = modal.Secret.from_name("nanochat-secrets")
image = None
if modal.is_local() and "--worker" not in sys.argv:
    sys.path.insert(0, str(ROOT / "a3"))
    import nanochat_modal as a3
    image = (a3.image.run_commands("cd /root/nanochat && uv pip install modal")
             .add_local_file(__file__, "/root/a4/modal_eval.py", copy=True))


def restored_source():
    """The exact nanochat code saved by pretraining, as in modal_sft.py."""
    target = Path("/tmp/a4-eval-source")
    with zipfile.ZipFile(CACHE / BASE_TAG / "source.zip") as archive:
        archive.extractall(target)
    return target / "nanochat"


def run_logged(command, destination, log_name, source):
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(destination), PYTHONUNBUFFERED="1")
    lines = []
    with (destination / log_name).open("w", encoding="utf-8") as output:
        with subprocess.Popen(command, cwd=source, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
            for line in process.stdout:
                print(line, end="", flush=True)
                output.write(line)
                output.flush()
                lines.append(line)
            code = process.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)
    return "".join(lines)


def parse_chat_eval(text):
    """chat_eval prints '<task> accuracy: 12.34%' per task and 'ChatCORE metric: 0.1234'."""
    results = {task: float(value) / 100 for task, value in re.findall(r"^(\S+) accuracy: ([\d.]+)%$", text, re.M)}
    chatcore = re.search(r"^ChatCORE metric: ([\d.\-]+)$", text, re.M)
    if chatcore:
        results["ChatCORE"] = float(chatcore.group(1))
    return results


def parse_core_csv(path):
    """base_eval writes 'Task, Accuracy, Centered' rows and a final CORE row."""
    tasks, core = {}, None
    for line in Path(path).read_text().splitlines()[1:]:
        cells = [cell.strip() for cell in line.split(",")]
        if len(cells) != 3:
            continue
        if cells[0] == "CORE":
            core = float(cells[2])
        else:
            tasks[cells[0]] = {"accuracy": float(cells[1]), "centered": float(cells[2])}
    return {"CORE": core, "tasks": tasks}


def final_sft_step(tag):
    status = json.loads((CACHE / tag / "status.json").read_text())
    if status.get("status") != "completed":
        raise RuntimeError(f"{tag} is not completed: {status.get('status')}")
    return int(status["final_step"])


@app.function(image=image, secrets=[secret], volumes={"/vol": volume},
              gpu="H100:1", cpu=8, memory=32768, timeout=6 * 3600, retries=0,
              scaledown_window=2)
def evaluate(tag: str, smoke: bool = False):
    import shutil
    volume.reload()
    is_base = tag == BASE_TAG
    step = BASE_STEP if is_base else final_sft_step(tag)
    name = tag + ("-smoke-" + str(time.time_ns()) if smoke else "")
    destination = CACHE / "eval" / name
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite {destination}; delete it to re-evaluate")
    destination.mkdir(parents=True)
    run_dir = CACHE / tag
    shutil.copytree(run_dir / "tokenizer", destination / "tokenizer")
    shared_tasks = CACHE.parent / "task_data"
    shared_tasks.mkdir(exist_ok=True)
    (destination / "task_data").symlink_to(shared_tasks, target_is_directory=True)
    if is_base:
        (destination / "base_checkpoints").symlink_to(run_dir / "base_checkpoints", target_is_directory=True)
        if (CACHE.parent / "eval_bundle").is_dir():  # reuse the A3 download when present
            (destination / "eval_bundle").symlink_to(CACHE.parent / "eval_bundle", target_is_directory=True)
    else:
        (destination / "chatsft_checkpoints").symlink_to(run_dir / "chatsft_checkpoints", target_is_directory=True)

    status = {"status": "running", "tag": tag, "source": "base" if is_base else "sft", "step": step,
              "smoke": smoke, "started_unix": time.time()}
    status_path = destination / "status.json"
    status_path.write_text(json.dumps(status, indent=2))
    volume.commit()
    source = restored_source()
    python = "/root/nanochat/.venv/bin/python"
    limit = ["-x", "8"] if smoke else []
    results = {"tag": tag, "step": step, "smoke": smoke}
    try:
        chat_args = ["-i", "base" if is_base else "sft", "-g", tag, "-s", str(step), *limit]
        if is_base:
            chat_args += ["-a", BASE_CHAT_TASKS]
        results["chat_eval"] = parse_chat_eval(
            run_logged([python, "-m", "scripts.chat_eval", *chat_args], destination, "chat_eval.log", source))
        if is_base:
            core_args = ["--eval", "core", "--model-tag", tag, "--step", str(step)]
            if smoke:
                # core_eval draws each question's few-shot examples from the same truncated
                # task list, so it needs more questions than the largest few-shot count (10).
                core_args += ["--max-per-task", "32"]
            run_logged([python, "-m", "scripts.base_eval", *core_args], destination, "core.log", source)
            csv_files = sorted((destination / "base_eval").glob("*.csv"))
            if not csv_files:
                raise FileNotFoundError("base_eval wrote no CSV")
            results["core"] = parse_core_csv(csv_files[-1])
        (destination / "results.json").write_text(json.dumps(results, indent=2))
        status["status"] = "completed"
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        status["ended_unix"] = time.time()
        status_path.write_text(json.dumps(status, indent=2))
        volume.commit()
    print(json.dumps(results, indent=2))
    return results


@app.function(image=image, cpu=0.25, memory=512, timeout=7 * 3600, retries=0)
def pipeline(tags: list, smoke: bool):
    calls = [evaluate.spawn(tag, smoke) for tag in tags]
    failures = []
    for tag, call in zip(tags, calls):
        try:
            call.get()
        except Exception as error:  # keep the other evaluations going
            failures.append(f"{tag}: {error}")
    if failures:
        raise RuntimeError("Some evaluations failed:\n" + "\n".join(failures))


@app.local_entrypoint()
def main(tags: str = "", smoke: bool = False):
    selected = [t for t in tags.split(",") if t] if tags else [BASE_TAG, *SFT_TAGS]
    for tag in selected:
        if not tag or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in tag):
            raise ValueError(f"Bad tag {tag!r}")
    if smoke:
        # Short check: wait here and print the results. Works with or without --detach.
        pipeline.remote(selected, smoke)
        print(f"Smoke evaluation of {len(selected)} models finished")
        return
    # Full run: one CPU pipeline fans out one H100 job per model. Use `modal run --detach`,
    # otherwise the app (and these jobs) stop as soon as this command returns.
    call = pipeline.spawn(selected, smoke)
    print(f"Submitted evaluation of {len(selected)} models: {call.object_id}")
