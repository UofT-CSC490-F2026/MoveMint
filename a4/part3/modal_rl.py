"""A4 Parts 3-4: GSM8K RL (scripts/chat_rl.py) on Modal, from a Part 2 SFT checkpoint.

Same image, volume and secret as a4/modal_pretrain.py. Everything for one model lives in
/vol/nanochat_cache/a4/<base>/ (the pretraining run directory, which Part 2's SFT also uses):

    chatsft_checkpoints/<sft-tag>/      input (Part 2)
    chatrl_checkpoints/<run>/           RL weights, every --save-every steps and the last step
    chatrl_logs/<run>/                  per-sample JSONL logs + config.json (for analyze_rl.py)
    chatrl_logs/<run>/rl.log            stdout of chat_rl
    chatrl_logs/<run>/eval_*.log        final greedy GSM8K eval (chat_eval), SFT and RL

Smoke test first, on one small GPU (a few steps, tiny eval):
    modal run a4/part3/modal_rl.py --sft-tag <tag> --run a4-rl-smoke --smoke

Full replication of Karpathy's run (default chat_rl settings, 8 GPUs like the original):
    modal run --detach a4/part3/modal_rl.py --sft-tag <tag> --run a4-rl-baseline

Later runs from the same SFT model can skip the SFT eval with --no-eval-sft.
Part 4/5 runs stopped at a matched step (same LR schedule as the full run): --stop-step 240 --group part4
Eval one checkpoint (e.g. the baseline at step 240):
    modal run a4/part3/modal_rl.py --eval-only rl --run a4-rl-baseline --eval-step 240
Check the W&B key in the Modal secret (CPU only): modal run a4/part3/modal_rl.py --check-wandb
Part 4 rewards: add them to a3/nanochat/tasks/gsm8k_rewards.py and pass --reward <name>.

Copy the logs locally for analysis:
    modal volume get nanochat-vol nanochat_cache/a4/<base>/chatrl_logs/<run> ./a4/outputs/chatrl_logs/<run>
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import modal

# Repository root, used only locally (image build, git commit check). Inside Modal containers this
# file is copied to /root/modal_rl.py, which has no grandparent directory (same fix as a4/part2/modal_sft.py).
_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[2] if len(_HERE.parents) > 2 else _HERE.parent
app = modal.App("movemint-a4-rl")
volume = modal.Volume.from_name("nanochat-vol")
secret = modal.Secret.from_name("nanochat-secrets")
CACHE = Path("/vol/nanochat_cache")
DEFAULT_BASE = "a4-d20-sft-compare-s42-original"  # Part 2 stock SFT run directory (holds the SFT checkpoint + tokenizer)
image = None
if modal.is_local():
    sys.path.insert(0, str(ROOT / "a3"))
    import nanochat_modal as a3
    image = a3.image


def _run(command, env, log_path):
    """Run a command, teeing its output to the console and to log_path."""
    with open(log_path, "w", encoding="utf-8") as out:
        with subprocess.Popen(command, cwd="/root/nanochat", env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, bufsize=1) as proc:
            for line in proc.stdout:
                print(line, end="", flush=True)
                out.write(line)
            code = proc.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)


def _rl(base, sft_tag, sft_step, run, reward, smoke, extra, gpus, opts, eval_sft=False):
    """opts: {"commit": git hash (+"-dirty"), "group": W&B group, "stop_step": int, -1 = full run}."""
    volume.reload()
    base_dir = CACHE / "a4" / base
    sft_dir = base_dir / "chatsft_checkpoints" / sft_tag
    if not sft_dir.is_dir():
        raise FileNotFoundError(f"No SFT checkpoint at {sft_dir}; run Part 2 SFT first")
    log_dir = base_dir / "chatrl_logs" / run
    if log_dir.exists():
        raise FileExistsError(f"Refusing to overwrite {log_dir}; choose a new --run")
    log_dir.mkdir(parents=True)

    args = [f"--model-tag={sft_tag}", f"--output-tag={run}", f"--log-tag={run}", f"--run={run}",
            "--wandb-project=nanochat-a4", f"--wandb-group={opts['group']}", f"--reward={reward}",
            f"--wandb-tags=reward:{reward},sft:{sft_tag}@{sft_step},base:{base}"]
    if opts["stop_step"] >= 0:  # keeps the full-run LR schedule, unlike --num-steps
        args.append(f"--stop-step={opts['stop_step']}")
    if sft_step >= 0:
        args.append(f"--model-step={sft_step}")
    if smoke:
        # A few steps and a tiny eval: checks loading, sampling, logging, saving and eval end to end.
        args += ["--num-steps=4", "--eval-every=2", "--eval-examples=16", "--save-every=1000"]
    args += extra
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(base_dir), WANDB_DIR=str(log_dir), PYTHONUNBUFFERED="1",
               A4_GIT_COMMIT=opts["commit"], A4_GIT_DIRTY=opts.get("dirty", ""))
    status = {"run": run, "base": base, "sft_tag": sft_tag, "sft_step": sft_step, "reward": reward, "smoke": smoke,
              "gpus": gpus, "args": args, **opts, "started_unix": time.time(), "status": "running"}
    (log_dir / "status.json").write_text(json.dumps(status, indent=2))
    volume.commit()

    # Commit the volume every 3 minutes so partial logs survive a crash, preemption or timeout.
    stop = threading.Event()
    def committer():
        while not stop.wait(180):
            try:
                volume.commit()
            except Exception as e:  # never kill the run over a commit
                print(f"volume.commit failed: {e}")
    threading.Thread(target=committer, daemon=True).start()

    # Modal sends SIGTERM on preemption/stop. Python's default handler exits without running `finally`,
    # so record the kill and commit before exiting (status.json would otherwise stay "running").
    import signal
    def on_sigterm(signum, frame):
        status.update(status="killed", error=f"signal {signum} (preempted or stopped)", ended_unix=time.time())
        status["elapsed_seconds"] = status["ended_unix"] - status["started_unix"]
        (log_dir / "status.json").write_text(json.dumps(status, indent=2))
        volume.commit()
        raise SystemExit(128 + signum)
    try:
        signal.signal(signal.SIGTERM, on_sigterm)
    except ValueError:  # only allowed in the main thread; never fail the run over bookkeeping
        print("SIGTERM handler not installed (not on the main thread)")

    torchrun = ["uv", "run", "torchrun", "--standalone", f"--nproc_per_node={gpus}", "-m", "--"]
    try:
        _run([*torchrun, "scripts.chat_rl", *args], env, log_dir / "rl.log")
        # Greedy GSM8K on the full test set, the same eval as Karpathy's report card (SFT 0.0455, RL 0.0758).
        limit = ["-x", "32"] if smoke else []
        # --save-outputs: per-problem results (greedy_rl/GSM8K_rank*.jsonl) for paired tests between runs
        _run([*torchrun, "scripts.chat_eval", "-i", "rl", "-a", "GSM8K", "-g", run, *limit,
              "--save-outputs", str(log_dir / "greedy_rl")], env, log_dir / "eval_rl.log")
        if eval_sft:  # the same eval on the starting SFT checkpoint, for the before/after comparison
            _run([*torchrun, "scripts.chat_eval", "-i", "sft", "-a", "GSM8K", "-g", sft_tag,
                  "--save-outputs", str(log_dir / "greedy_sft")], env, log_dir / "eval_sft.log")
        status["status"] = "completed"
    except BaseException as error:
        if status["status"] != "killed":  # keep the SIGTERM handler's record
            status.update(status="failed", error=str(error))
        raise
    finally:
        stop.set()
        status["ended_unix"] = time.time()
        status["elapsed_seconds"] = status["ended_unix"] - status["started_unix"]
        (log_dir / "status.json").write_text(json.dumps(status, indent=2))
        volume.commit()


COMMON = dict(image=image, secrets=[secret], volumes={"/vol": volume}, retries=0, scaledown_window=2)


@app.function(gpu=["L4", "A10G", "L40S"], cpu=4, memory=32768, timeout=3600, **COMMON)
def rl_smoke(base: str, sft_tag: str, sft_step: int, run: str, reward: str, extra: list, opts: dict):
    # One small GPU: device batch 4 keeps a d20 rollout batch inside 24 GB.
    _rl(base, sft_tag, sft_step, run, reward, True,
        ["--device-batch-size=4", "--examples-per-step=2", "--num-samples=4", *extra], gpus=1, opts=opts)


@app.function(gpu="H100:8", cpu=32, memory=131072, timeout=6 * 3600, **COMMON)
def rl_full(base: str, sft_tag: str, sft_step: int, run: str, reward: str, extra: list, opts: dict, eval_sft: bool):
    _rl(base, sft_tag, sft_step, run, reward, False, extra, gpus=8, opts=opts, eval_sft=eval_sft)


# Same algorithm and total batch (16 problems x 16 samples per step, 4 problems per GPU instead of 2),
# about 2x slower. 4xH100 is much easier to schedule on Modal than a full 8xH100 node.
@app.function(gpu="H100:4", cpu=16, memory=98304, timeout=8 * 3600, **COMMON)
def rl_full_4gpu(base: str, sft_tag: str, sft_step: int, run: str, reward: str, extra: list, opts: dict, eval_sft: bool):
    _rl(base, sft_tag, sft_step, run, reward, False, extra, gpus=4, opts=opts, eval_sft=eval_sft)


@app.function(gpu="H100", cpu=8, memory=65536, timeout=2 * 3600, **COMMON)
def evaluate(base: str, source: str, tag: str, step: int, log_name: str):
    """Greedy GSM8K on the full test set for one checkpoint, e.g. the baseline's step 240."""
    volume.reload()
    base_dir = CACHE / "a4" / base
    log_dir = base_dir / "chatrl_logs" / log_name
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"eval_{source}_step{step}.log"
    if log_path.exists():
        raise FileExistsError(log_path)
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(base_dir), PYTHONUNBUFFERED="1")
    try:
        _run(["uv", "run", "python", "-m", "scripts.chat_eval", "-i", source, "-a", "GSM8K",
              "-g", tag, "-s", str(step), "--save-outputs", str(log_dir / f"greedy_{source}_step{step}")], env, log_path)
    finally:
        volume.commit()


@app.function(image=modal.Image.debian_slim().pip_install("wandb"), secrets=[secret], timeout=300)
def wandb_check():
    """CPU-only: checks the W&B key in the Modal secret and shows where runs will land."""
    import wandb
    run = wandb.init(project="nanochat-a4", name="wandb-check", group="setup", job_type="check")
    run.log({"ok": 1})
    print(f"W&B OK: entity={run.entity} project={run.project} url={run.url}")
    run.finish()


def _git_commit(smoke):
    """Commit hash for W&B/status.json. Full runs refuse uncommitted code changes."""
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    # autocrlf=input: CRLF-only differences in a Windows checkout do not count as changes
    dirty = subprocess.check_output(["git", "-c", "core.autocrlf=input", "status", "--porcelain", "--untracked-files=no",
                                     "--", "a3/nanochat", "a4/part3/modal_rl.py"], cwd=ROOT, text=True).strip()
    if dirty and not smoke:
        raise RuntimeError("Commit code changes before a full run:\n" + dirty)
    return commit + ("-dirty" if dirty else ""), dirty


@app.local_entrypoint()
def main(sft_tag: str = "", run: str = "", base: str = DEFAULT_BASE, sft_step: int = -1,
         reward: str = "correct", smoke: bool = False, extra: str = "", eval_sft: bool = True,
         stop_step: int = -1, group: str = "", check_wandb: bool = False,
         eval_only: str = "", eval_step: int = -1, gpus: int = 8):
    """--extra passes further chat_rl flags, e.g. --extra "--num-epochs=2 --temperature=0.8".
    --check-wandb: CPU-only W&B check. --eval-only rl|sft --eval-step N: eval one checkpoint
    (rl: --run names the RL run; sft: --sft-tag)."""
    if check_wandb:
        wandb_check.remote()
        return
    if eval_only:
        if eval_only not in ("rl", "sft") or eval_step < 0 or not (run if eval_only == "rl" else sft_tag):
            raise ValueError("--eval-only rl --run R --eval-step N, or --eval-only sft --sft-tag T --eval-step N")
        tag = run if eval_only == "rl" else sft_tag
        evaluate.remote(base, eval_only, tag, eval_step, run or f"eval-{sft_tag}")
        return
    if not sft_tag:
        raise ValueError("--sft-tag is required")
    if sft_step < 0:
        raise ValueError("Pin --sft-step (e.g. 467) so every RL run starts from the same SFT weights")
    if not run or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in run):
        raise ValueError("--run must contain only letters, digits, hyphens and underscores")
    commit, dirty = _git_commit(smoke)
    opts = {"commit": commit, "dirty": dirty, "stop_step": stop_step,
            "group": group or ("part3-smoke" if smoke else "part3")}
    if smoke:
        call = rl_smoke.spawn(base, sft_tag, sft_step, run, reward, extra.split(), opts)
    else:
        if gpus not in (4, 8):
            raise ValueError("--gpus must be 4 or 8")
        fn = rl_full if gpus == 8 else rl_full_4gpu
        call = fn.spawn(base, sft_tag, sft_step, run, reward, extra.split(), opts, eval_sft)
    print(f"Submitted {run} ({'smoke' if smoke else 'full'}): {call.object_id}")
    if smoke:
        call.get()  # smoke tests are short: wait so errors show up here
