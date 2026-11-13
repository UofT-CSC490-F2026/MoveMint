"""A4 Parts 3-4: GSM8K RL (scripts/chat_rl.py) on Modal, from a Part 2 SFT checkpoint.

Same image, volume and secret as a4/modal_pretrain.py. Everything for one model lives in
/vol/nanochat_cache/a4/<base>/ (the pretraining run directory, which Part 2's SFT also uses):

    chatsft_checkpoints/<sft-tag>/      input (Part 2)
    chatrl_checkpoints/<run>/           RL weights, every --save-every steps and the last step
    chatrl_logs/<run>/                  per-sample JSONL logs + config.json (for analyze_rl.py)
    chatrl_logs/<run>/rl.log            stdout of chat_rl
    chatrl_logs/<run>/eval_*.log        final greedy GSM8K eval (chat_eval), SFT and RL

Smoke test first, on one small GPU (a few steps, tiny eval):
    modal run a4/part3/modal_rl.py --base <dir> --sft-tag <tag> --sft-step <step> --run a4-rl-smoke --smoke

Full replication of Karpathy's run (default chat_rl settings, 8 GPUs like the original):
    modal run --detach a4/part3/modal_rl.py --base <dir> --sft-tag <tag> --sft-step <step> --run a4-rl-baseline

--sft-step is required (pinned). Full runs refuse to start with uncommitted changes in a3/nanochat
or a4/; the commit hash goes into status.json, config.json and the W&B config.

Later runs from the same SFT model can skip the SFT eval with --no-eval-sft.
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

ROOT = Path(__file__).resolve().parents[2]
app = modal.App("movemint-a4-rl")
volume = modal.Volume.from_name("nanochat-vol")
secret = modal.Secret.from_name("nanochat-secrets")
CACHE = Path("/vol/nanochat_cache")
DEFAULT_BASE = "a4-d20-sft-compare-s42-original"  # Part 2 stock SFT run directory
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


def _git_state():
    """Commit hash and whether tracked files under a3/nanochat or a4/ differ from it (run locally)."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    try:
        commit = git("rev-parse", "HEAD")
        # autocrlf=input: CRLF-only differences in a Windows checkout do not count as changes
        dirty = git("-c", "core.autocrlf=input", "status", "--porcelain", "--untracked-files=no", "--", "a3/nanochat", "a4")
    except Exception as e:
        return "unknown", f"git failed: {e}"
    return commit, dirty


def _rl(base, sft_tag, sft_step, run, reward, smoke, extra, gpus, git_commit, git_dirty, eval_sft=False):
    volume.reload()
    base_dir = CACHE / "a4" / base
    sft_dir = base_dir / "chatsft_checkpoints" / sft_tag
    if not sft_dir.is_dir():
        raise FileNotFoundError(f"No SFT checkpoint at {sft_dir}; run Part 2 SFT first")
    log_dir = base_dir / "chatrl_logs" / run
    if log_dir.exists():
        raise FileExistsError(f"Refusing to overwrite {log_dir}; choose a new --run")
    log_dir.mkdir(parents=True)

    args = [f"--model-tag={sft_tag}", f"--model-step={sft_step}", f"--output-tag={run}", f"--log-tag={run}",
            f"--run={run}", "--wandb-project=nanochat-a4", "--wandb-group=a4-rl" + ("-smoke" if smoke else ""),
            f"--wandb-tags=reward:{reward},sft:{sft_tag},base:{base}", f"--reward={reward}"]
    if smoke:
        # A few steps and a tiny eval: checks loading, sampling, logging, saving and eval end to end.
        args += ["--num-steps=4", "--eval-every=2", "--eval-examples=16", "--save-every=1000"]
    args += extra
    env = dict(os.environ, NANOCHAT_BASE_DIR=str(base_dir), WANDB_DIR=str(log_dir), PYTHONUNBUFFERED="1",
               A4_GIT_COMMIT=git_commit, A4_GIT_DIRTY=str(bool(git_dirty)))
    status = {"run": run, "base": base, "sft_tag": sft_tag, "sft_step": sft_step, "reward": reward, "smoke": smoke,
              "gpus": gpus, "args": args, "git_commit": git_commit, "git_dirty": git_dirty,
              "started_unix": time.time(), "status": "running"}
    (log_dir / "status.json").write_text(json.dumps(status, indent=2))
    volume.commit()

    # Commit the volume every 10 minutes so partial logs survive a crash or timeout.
    stop = threading.Event()
    def committer():
        while not stop.wait(600):
            try:
                volume.commit()
            except Exception as e:  # never kill the run over a commit
                print(f"volume.commit failed: {e}")
    threading.Thread(target=committer, daemon=True).start()

    torchrun = ["uv", "run", "torchrun", "--standalone", f"--nproc_per_node={gpus}", "-m", "--"]
    try:
        _run([*torchrun, "scripts.chat_rl", *args], env, log_dir / "rl.log")
        # Greedy GSM8K on the full test set, the same eval as Karpathy's report card (SFT 0.0455, RL 0.0758).
        limit = ["-x", "32"] if smoke else []
        _run([*torchrun, "scripts.chat_eval", "-i", "rl", "-a", "GSM8K", "-g", run, *limit],
             env, log_dir / "eval_rl.log")
        if eval_sft:  # the same eval on the starting SFT checkpoint, for the before/after comparison
            _run([*torchrun, "scripts.chat_eval", "-i", "sft", "-a", "GSM8K", "-g", sft_tag],
                 env, log_dir / "eval_sft.log")
        status["status"] = "completed"
    except BaseException as error:
        status.update(status="failed", error=str(error))
        raise
    finally:
        stop.set()
        status["ended_unix"] = time.time()
        (log_dir / "status.json").write_text(json.dumps(status, indent=2))
        volume.commit()


COMMON = dict(image=image, secrets=[secret], volumes={"/vol": volume}, retries=0, scaledown_window=2)


@app.function(gpu="L4", cpu=4, memory=32768, timeout=3600, **COMMON)
def rl_smoke(base: str, sft_tag: str, sft_step: int, run: str, reward: str, extra: list, git_commit: str, git_dirty: str):
    # One small GPU: device batch 4 keeps a d20 rollout batch inside 24 GB.
    _rl(base, sft_tag, sft_step, run, reward, True,
        ["--device-batch-size=4", "--examples-per-step=2", "--num-samples=4", *extra], 1, git_commit, git_dirty)


@app.function(gpu="H100:8", cpu=32, memory=131072, timeout=6 * 3600, **COMMON)
def rl_full(base: str, sft_tag: str, sft_step: int, run: str, reward: str, extra: list, eval_sft: bool,
            git_commit: str, git_dirty: str):
    _rl(base, sft_tag, sft_step, run, reward, False, extra, 8, git_commit, git_dirty, eval_sft=eval_sft)


@app.local_entrypoint()
def main(sft_tag: str, run: str, sft_step: int, base: str = DEFAULT_BASE,
         reward: str = "correct", smoke: bool = False, extra: str = "", eval_sft: bool = True,
         allow_dirty: bool = False):
    """--extra passes further chat_rl flags, e.g. --extra "--num-epochs=2 --temperature=0.8"."""
    if not run or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in run):
        raise ValueError("--run must contain only letters, digits, hyphens and underscores")
    if sft_step < 0:
        raise ValueError("Pin --sft-step (e.g. 467) so every RL run starts from the same SFT weights")
    git_commit, git_dirty = _git_state()
    if git_dirty and not (smoke or allow_dirty):
        raise RuntimeError(f"Uncommitted changes in a3/nanochat or a4/ (commit first, or pass --allow-dirty):\n{git_dirty}")
    print(f"Source commit {git_commit}{' (DIRTY)' if git_dirty else ''}")
    if smoke:
        call = rl_smoke.spawn(base, sft_tag, sft_step, run, reward, extra.split(), git_commit, git_dirty)
    else:
        call = rl_full.spawn(base, sft_tag, sft_step, run, reward, extra.split(), eval_sft, git_commit, git_dirty)
    print(f"Submitted {run} ({'smoke' if smoke else 'full'}): {call.object_id}")
    if smoke:
        call.get()  # smoke tests are short: wait so errors show up here
