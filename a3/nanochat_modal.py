"""Shared Modal pipeline for all architecture presets in variants.py.

Run from the repository root, for example:
    modal run a3/nanochat_modal.py::stage_data
    modal run a3/nanochat_modal.py::stage_tokenizer
    modal run a3/nanochat_modal.py::smoke_test --variant peri-ln-rnope-swa
    modal run --detach a3/nanochat_modal.py --variant peri-ln --no-sft

Data, tokenizer, checkpoints and evals retain the existing nanochat-vol layout.
Model tags retain {variant}-d{depth}-s{seed}; repeated tags overwrite checkpoints.
Adapted from the CSC490 nanochat tutorial Modal script (Angela Sha).
"""

import os
import hashlib
import json
import csv
import re
import statistics
import subprocess
import time
from pathlib import Path
import modal
from modal import App, Image as ModalImage, Volume, Secret
from variants import VARIANTS

# =============================================================================
# CONFIGURATION
# =============================================================================

# ── Experiment variants ──────────────────────────────────────────────────────
# Extra scripts.base_train flags per variant. The flags are stored in the
# checkpoint, so eval/SFT/chat only need the matching --model-tag.
DEFAULT_VARIANT = "baseline"
DEFAULT_SEED = 42  # matches base_train's default

# ── Model depth ──────────────────────────────────────────────────────────────
# Params = matmul ("scaling") params, total incl. embeddings in parentheses.
# Times are 8xH100 pretraining; only d12 and d24 are measured upstream, the
# rest are rough estimates scaled from d24 (compute ~ params x tokens).
#   d12  ~110M  (286M)   ~5 min                good for iterating on code changes
#   d20  ~435M  (897M)   ~1 hr   (est.)        budget run
#   d24  ~730M  (1.4B)   ~1.65 hr at ratio 8   GPT-2 speedrun reference
#   d26  ~920M  (1.7B)   ~4 hr   (est.)
#   d32  ~1.7B  (2.8B)   ~13 hr  (est.)
DEPTH = 12  # picochat

# ── Data:param ratio ─────────────────────────────────────────────────────────
# Training tokens = ratio * scaling params. Upstream default is 12 (compute
# optimal per their scaling laws); the speedrun uses 8 (slightly undertrained)
# because that is just enough to beat GPT-2 on CORE.
TARGET_PARAM_DATA_RATIO = 12  # picochat: 1.32B tokens at d12

# ── Data shards ───────────────────────────────────────────────────────────────
# NVIDIA ClimbMix-400B (re-packaged by Karpathy) is split into 6542 parquet
# shards (~47M tokens each); validation shard also downloaded.
# 170 shards is enough for d24 at ratio 8. Rule of thumb:
#   shards ~= ratio * scaling_params / 45M, plus ~10-20% padding
#   e.g. d20 @ 12 -> ~130, d26 @ 12 -> ~260, d32 @ 12 -> ~460
NUM_SHARDS = 150  # Part 5 plan; shared cache still reuses existing shards

# ── GPU configuration ─────────────────────────────────────────────────────────
# "H100:8" = 8 H100s, the reference configuration for the speedrun leaderboard.
# "H100:4" = 4 H100s, half the speed, same cost per GPU-hour.
# "A100:8" = 8 A100 80GBs, slower than H100s but sometimes cheaper.
# Single GPU works too — code auto-compensates with gradient accumulation.
# GPU_PRETRAIN = "H100:8"
GPU_PRETRAIN = "H100:1"
GPU_FINETUNE = "H100:4"   # SFT and RL don't need all 8 GPUs

# ── FP8 training ──────────────────────────────────────────────────────────────
# The speedrun trains with FP8 matmuls (nanochat/fp8.py). Requires H100 or
# newer; set to False if GPU_PRETRAIN is an A100.
FP8 = True

# ── Device batch size ─────────────────────────────────────────────────────────
# Sequences per GPU per forward pass. Reduce if you hit OOM.
# The training script automatically adjusts gradient accumulation to compensate
# so the effective total batch size (auto-computed per depth) stays the same.
# SFT inherits this value from the pretrained checkpoint.
#
#   H100/A100 80GB: 16 for d24 (speedrun setting), 8 for d32
#   A100 40GB: try 8 for d24
DEVICE_BATCH_SIZE = 32  # picochat: d12

# ── WandB ─────────────────────────────────────────────────────────────────────
# When True, each run is logged under its model tag and grouped by variant, so
# seeds of the same variant aggregate. Needs WANDB_API_KEY in the secret.
WANDB = os.environ.get("NANOCHAT_WANDB", "1") != "0"

# ── Volume mount path ──────────────────────────────────────────────────────────
# All cached data (shards, tokenizer, checkpoints, eval bundle) lives here
# inside the Modal Volume. nanochat defaults to ~/.cache/nanochat; symlink
# the path to here so the code finds everything without modification.
VOLUME_MOUNT = "/vol"
NANOCHAT_CACHE = f"{VOLUME_MOUNT}/nanochat_cache"  # mirrors $NANOCHAT_BASE_DIR
BASE_DIR = "/data/.cache/nanochat"

# ── Timeout ───────────────────────────────────────────────────────────────────
# Modal kills a container after this many seconds of wall-clock time.
# The pretrain timeout must be longer than your expected training time.
PRETRAIN_TIMEOUT_SEC  = 60 * 60 * 6    # 6 hours
FINETUNE_TIMEOUT_SEC  = 60 * 60 * 2    # 2 hours (SFT and RL are much shorter)
DOWNLOAD_TIMEOUT_SEC  = 60 * 90        # 90 min for shard download

# ── Derived: GPU count ────────────────────────────────────────────────────────
# Extract the integer from "H100:8" -> 8.  Used to pass --nproc_per_node.
_N_PRETRAIN_GPUS  = int(GPU_PRETRAIN.split(":")[1]) if ":" in GPU_PRETRAIN else 1
_N_FINETUNE_GPUS  = int(GPU_FINETUNE.split(":")[1]) if ":" in GPU_FINETUNE else 1

# Local nanochat checkout, resolved from this file so `modal run` works from
# any directory.
NANOCHAT_LOCAL_DIR = Path(__file__).parent / "nanochat"

# =============================================================================
# MODAL PRIMITIVES — App, Volume, Secret, Image
# =============================================================================

app = modal.App("nanochat-final")

# Persistent network volume: survives container shutdowns.
# Stores downloaded shards (~16GB), tokenizer, checkpoints, eval bundle.
# First time you run, Modal creates this automatically.
volume = Volume.from_name("nanochat-vol", create_if_missing=True)

# Secret: injects WANDB_API_KEY as an env var inside containers.
# Create once with:
#   modal secret create nanochat-secrets WANDB_API_KEY=...
# (nanochat no longer needs HF_TOKEN; all datasets it downloads are public.)
secret = Secret.from_name("nanochat-secrets") if WANDB else Secret.from_dict({})

# Container image -- built once, cached by Modal until you change it.
# Mirrors the environment setup block at the top of speedrun.sh:
#   command -v uv || curl -LsSf https://astral.sh/uv/install.sh | sh
#   uv sync --extra gpu
# The BPE tokenizer trainer (rustbpe) is now a prebuilt pip wheel, so no Rust
# toolchain is needed in the image.
image = (
    # NVIDIA CUDA 12.8 with Python 3.11
    ModalImage.from_registry("nvidia/cuda:12.8.1-devel-ubuntu24.04", add_python="3.11")

    # System dependencies
    .apt_install("git", "build-essential", "curl", "wget", "unzip")

    # Copy nanochat repo into the image, leaving out the local (macOS) venv
    # and caches
    .add_local_dir(
        local_path=NANOCHAT_LOCAL_DIR,
        remote_path="/root/nanochat",
        copy=True,
        ignore=[".venv", ".pytest_cache", "**/__pycache__", ".claude", "wandb"],
    )
    .add_local_file(Path(__file__).parent / "variants.py", "/root/nanochat/variants.py", copy=True)
    .add_local_file(Path(__file__).parent / "experiments/part5/questions.tsv", "/root/part5_questions.tsv", copy=True)
    .workdir("/root/nanochat")

    # Install uv
    .pip_install("uv")
    # Environment variables
    .env({
        "OMP_NUM_THREADS": "1",
        "UV_NO_SYNC": "1",  # keep the +cu128 torch from uv sync --extra gpu; plain `uv run` would swap it
        "NANOCHAT_BASE_DIR": BASE_DIR,
        "HF_HOME": "/data/.cache/huggingface",  # cache for FA3 kernels fetched by `kernels`
    })
    .run_commands(
        "cd /root/nanochat && uv sync --extra gpu --no-install-project",
        # Upstream dataset/base_eval import these without declaring them in pyproject.toml.
        "cd /root/nanochat && uv pip install 'requests>=2.32' 'pyyaml>=6.0'",
    )
)

# =============================================================================
# HELPERS
# =============================================================================

def _model_tag(variant: str, depth: int, seed: int) -> str:
    """Checkpoint directory name for one run, e.g. peri-ln-d12-s42."""
    if variant not in VARIANTS:
        raise ValueError(f"Unknown variant {variant!r}; choose from {sorted(VARIANTS)}")
    return f"{variant}-d{depth}-s{seed}"


def _wandb_run(tag: str, stage: str = "") -> str:
    """WandB run name for a stage, or "dummy" when logging is off."""
    if not WANDB:
        return "dummy"
    return f"{tag}-{stage}" if stage else tag


def _python(module: str, args: list | None = None, *, cwd: str = "/root/nanochat") -> None:
    """Run `python -m {module} [args]` -- for non-distributed scripts."""
    args = args or []
    cmd = f"cd {cwd} && uv run python -m {module} {' '.join(args)}"
    _run(cmd)


def _torchrun(module: str, args: list | None = None, *, nproc: int) -> None:
    """End launcher options before the module so --run is not abbreviated by torchrun."""
    command = ["uv", "run", "torchrun", "--standalone", f"--nproc_per_node={nproc}",
               "-m", "--", module, *(args or [])]
    print(f"\n>>> {command}\n")
    subprocess.run(command, cwd="/root/nanochat", check=True)


def _recorded_torchrun(module: str, args: list, *, tag: str, stage: str, nproc: int) -> None:
    """Persist final-architecture logs and wall time independently of W&B."""
    log_dir = Path(NANOCHAT_CACHE) / "part5" / tag
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{stage}.log"
    if log_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing run log: {log_path}")
    command = ["uv", "run", "torchrun", "--standalone", f"--nproc_per_node={nproc}",
               "-m", "--", module, *args]
    started = time.time()
    returncode = None
    try:
        with log_path.open("w", encoding="utf-8") as output:
            output.write(json.dumps({"command": command, "started_unix": started}) + "\n")
            output.flush()
            with subprocess.Popen(command, cwd="/root/nanochat", stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
                for line in process.stdout:
                    print(line, end="", flush=True)
                    output.write(line)
                    output.flush()
                returncode = process.wait()
        if returncode:
            raise subprocess.CalledProcessError(returncode, command)
    finally:
        (log_dir / f"{stage}.json").write_text(json.dumps({
            "tag": tag, "stage": stage, "command": command,
            "started_unix": started, "elapsed_seconds": time.time() - started,
            "returncode": returncode,
            "gpu": f"{GPU_PRETRAIN.split(':')[0]}:{nproc}", "num_gpus": nproc,
        }, indent=2), encoding="utf-8")
        volume.commit()


@app.function(image=image, secrets=[secret], volumes={VOLUME_MOUNT: volume}, cpu=1, memory=2048, timeout=300)
def stage_part5_preflight() -> dict:
    """Verify the frozen 32768-token tokenizer and data before GPU allocation."""
    _setup_cache()
    cache = Path(NANOCHAT_CACHE)
    files = [cache / "tokenizer" / name for name in ("tokenizer.pkl", "token_bytes.pt")]
    missing = [str(path) for path in files if not path.is_file()]
    if missing:
        raise FileNotFoundError("Tokenizer preparation must finish first; missing: " + ", ".join(missing))
    tokenizer_info = subprocess.check_output(
        ["uv", "run", "python", "-c",
         "from nanochat.tokenizer import get_tokenizer; print(get_tokenizer().get_vocab_size())"],
        cwd="/root/nanochat", text=True,
    ).strip()
    if tokenizer_info.splitlines()[-1] != "32768":
        raise ValueError(f"Expected the Part 2 32768-token vocabulary, got {tokenizer_info}")
    shards = sorted((cache / "base_data_climbmix").glob("*.parquet"))
    if not shards or shards[-1].name != "shard_06542.parquet":
        raise ValueError("Missing pinned validation shard shard_06542.parquet")
    collisions = [f"final-d{depth}-s42" for depth in (8, 10, 12, 14)
                  if (cache / "base_checkpoints" / f"final-d{depth}-s42").exists()]
    if collisions:
        raise FileExistsError(f"Existing final checkpoints require review before reuse: {collisions}")
    wandb_check = subprocess.check_output(
        ["uv", "run", "python", "-c",
         "import wandb; r=wandb.init(project='nanochat', name='part5-preflight', "
         "group='final', job_type='preflight'); print(r.url); r.finish()"],
        cwd="/root/nanochat", text=True,
    ).strip()
    manifest = {
        "tokenizer_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
        "vocab_size": 32768, "validation_shard": shards[-1].name,
        "validation_sha256": hashlib.sha256(shards[-1].read_bytes()).hexdigest(),
        "shards": [{"name": path.name, "bytes": path.stat().st_size} for path in shards],
        "variant": "final", "flags": VARIANTS["final"], "qk_norm": True,
        "depths": [8, 10, 12, 14], "ratio": TARGET_PARAM_DATA_RATIO,
        "context": 2048, "window_pattern": "SSSL",
        "gpu": GPU_PRETRAIN, "scope": "steps 1 through 4 only",
        "wandb_preflight_url": wandb_check.splitlines()[-1],
    }
    destination = cache / "part5"
    destination.mkdir(exist_ok=True)
    (destination / "preflight.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    volume.commit()
    print(json.dumps(manifest, indent=2))
    return manifest


def _run(cmd: str) -> None:
    """Shell out to bash, stream stdout/stderr, and raise on failure."""
    print(f"\n>>>  {cmd}\n")
    result = subprocess.run(["bash", "-c", cmd], check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Command exited with code {result.returncode}:\n  {cmd}")


def _setup_cache() -> None:
    """
    Create cache directories and symlink ~/.cache/nanochat -> the volume.

    nanochat hardcodes $NANOCHAT_BASE_DIR (defaulting to ~/.cache/nanochat) as
    the root for all its output: data shards, the tokenizer, checkpoints,
    and the eval bundle.  By symlinking that path to our persistent Modal
    Volume, everything survives across container restarts.

    speedrun.sh:
        export NANOCHAT_BASE_DIR="$HOME/.cache/nanochat"
        mkdir -p $NANOCHAT_BASE_DIR
    """
    os.makedirs(NANOCHAT_CACHE, exist_ok=True)

    if not os.path.lexists(BASE_DIR):
        os.makedirs("/data/.cache/", exist_ok=True)
        os.symlink(NANOCHAT_CACHE, BASE_DIR)
        print(f"Symlinked {BASE_DIR} -> {NANOCHAT_CACHE}")
    else:
        print(f"Cache symlink already exists: {BASE_DIR}")


def _train_tokenizer_if_missing(max_chars: int) -> None:
    """Train the tokenizer unless one is already on the volume, then evaluate it."""
    tokenizer_path = os.path.join(NANOCHAT_CACHE, "tokenizer", "tokenizer.pkl")
    if os.path.exists(tokenizer_path):
        print("Tokenizer already trained. Skipping tok_train.")
    else:
        print(f"Training tokenizer on {max_chars:,} characters...")
        _python("scripts.tok_train", [f"--max-chars={max_chars}"])
        volume.commit()

    # speedrun.sh: python -m scripts.tok_eval
    print("Evaluating tokenizer compression ratio...")
    _python("scripts.tok_eval")


# =============================================================================
# STAGE 0: DATA DOWNLOAD
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    cpu=8,
    memory=16384,
    timeout=DOWNLOAD_TIMEOUT_SEC,
)
def stage_data(num_shards: int = NUM_SHARDS) -> None:
    """
    Download ClimbMix-400B pretraining shards (CPU-only, run once).

    speedrun.sh:
        python -m nanochat.dataset -n 170

    Each shard is one parquet file of ~92MB of text from NVIDIA's ClimbMix
    (a curated blend of web text, code, math, ...), re-packaged by Karpathy
    and hosted on HuggingFace. The last shard (shard_06542) is always
    downloaded as the validation split. nanochat.dataset parallelises the
    download internally and skips shards that are already present on disk --
    this stage is idempotent. Shards land in $NANOCHAT_BASE_DIR/base_data_climbmix/.

    170 shards = ~16GB = enough data for d24 at the speedrun's tokens:params
    ratio of 8 (~150 shards needed, +20 for padding).
    """
    _setup_cache()
    print(f"Downloading {num_shards} ClimbMix shards...")
    _python("nanochat.dataset", [f"-n {num_shards}"])
    data_dir = Path(NANOCHAT_CACHE) / "base_data_climbmix"
    required = [data_dir / f"shard_{index:05d}.parquet" for index in range(num_shards)]
    required.append(data_dir / "shard_06542.parquet")
    missing = [str(path) for path in required if not path.is_file() or path.stat().st_size == 0]
    if missing:
        raise RuntimeError(f"Dataset downloader did not supply every required shard: {missing}")
    volume.commit()
    print(f"Done: {num_shards} shards downloaded.")


# =============================================================================
# STAGE 1: TOKENIZER TRAINING
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    cpu=8,
    memory=32768,
    timeout=60 * 60,
)
def stage_tokenizer() -> None:
    """
    Train a custom BPE tokenizer on 2B characters of ClimbMix.

    speedrun.sh:
        python -m scripts.tok_train
        python -m scripts.tok_eval

    Training uses rustbpe (a Rust BPE trainer installed as a pip package) and
    inference uses tiktoken; both are wrapped in nanochat/tokenizer.py. It uses
    the same algorithm as GPT-4: regex pre-splitting followed by byte-level BPE.
    The default vocab size is 2^15 = 32,768 tokens (9 are reserved as special
    chat tokens like <|user_start|>, <|assistant_start|>, etc.).

    tok_eval prints the compression ratio (chars/token) compared to GPT-2 and
    GPT-4 tokenizers.

    One tokenizer is shared by every variant. This stage takes ~1-2 minutes
    and only needs to run once.
    """
    _setup_cache()
    # speedrun.sh: python -m scripts.tok_train  (default --max-chars=2000000000)
    _train_tokenizer_if_missing(max_chars=2_000_000_000)
    print("Tokenizer ready.")


# =============================================================================
# STAGE 2: BASE MODEL PRETRAINING
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu=GPU_PRETRAIN,
    timeout=PRETRAIN_TIMEOUT_SEC,
)
def stage_pretrain(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
    device_batch_size: int = DEVICE_BATCH_SIZE,
) -> None:
    """Pretrain one calibration model on the configured single-GPU allocation."""
    _pretrain_run(variant, seed, depth, device_batch_size, _N_PRETRAIN_GPUS)


def _pretrain_run(variant: str, seed: int, depth: int, device_batch_size: int,
                  nproc: int, defer_validation: bool = False) -> None:
    """
    Pretrain the base GPT model on ClimbMix from random initialization.

    speedrun.sh:
        torchrun --standalone --nproc_per_node=8 -m scripts.base_train -- \\
            --depth=24 \\
            --target-param-data-ratio=8 \\
            --device-batch-size=16 \\
            --fp8 \\
            --run=$WANDB_RUN

    plus the variant's flags from VARIANTS, --seed, and --model-tag so the
    checkpoint lands in base_checkpoints/{variant}-d{depth}-s{seed}/.

    This is the most compute-intensive stage. The training loop in
    scripts/base_train.py implements:
        - Token budget = target-param-data-ratio * scaling params
        - Total batch size auto-computed from depth (rounded to a power of 2)
        - Muon optimizer for weight matrices, AdamW for embeddings/scalars
        - BOS-aligned BestFit-Crop data packing (no midtraining)
        - LR schedule: 40-step warmup, constant, then linear warmdown over
          the final 65% of training to 5% of peak LR
        - Gradient accumulation if device_batch_size * n_gpus < target batch

    Flags:
        --depth                     Transformer depth; controls all other hparams
        --target-param-data-ratio   Tokens:params ratio (default 12; speedrun uses 8)
        --device-batch-size         Sequences per GPU per step (reduce if OOM)
        --fp8                       FP8 matmuls (H100+ only)
        --peri-ln                   Also normalize each attention/MLP output (Peri-LN)
        --matrix-lr                 Muon LR for weight matrices (default 0.02)
        --seed                      Weight-init seed (data order is unchanged)
        --model-tag                 Checkpoint directory name
        --run / --wandb-group       WandB run name ("dummy" to disable) and group
        --save-every                Checkpoint every N steps (resume-friendly)
    """
    _setup_cache()
    tag = _model_tag(variant, depth, seed)

    print(
        f"Starting pretraining: tag={tag}, variant flags={VARIANTS[variant]}, "
        f"device_batch_size={device_batch_size}, nproc={nproc}"
    )

    args = [
        f"--depth={depth}",
        f"--target-param-data-ratio={TARGET_PARAM_DATA_RATIO}",
        f"--device-batch-size={device_batch_size}",
        f"--seed={seed}",
        f"--model-tag={tag}",
        f"--run={_wandb_run(tag)}",
        f"--wandb-group={variant}",
        "--save-every=1000",    # checkpoint every 1k steps for resilience
        *VARIANTS[variant],
    ]
    if variant == "final":
        # CORE and samples are measured in the separate post-pretrain stage.
        args.extend(["--max-seq-len=2048", "--window-pattern=SSSL",
                     "--core-metric-every=-1", "--sample-every=-1"])
    if FP8:
        args.append("--fp8")
    if defer_validation:
        args.append("--eval-every=-1")
    if variant == "final":
        checkpoint_dir = Path(NANOCHAT_CACHE) / "base_checkpoints" / tag
        if checkpoint_dir.exists():
            raise FileExistsError(f"Refusing to overwrite checkpoint directory: {checkpoint_dir}")
        _recorded_torchrun("scripts.base_train", args, tag=tag, stage="pretrain", nproc=nproc)
    else:
        _torchrun("scripts.base_train", args, nproc=nproc)

    volume.commit()
    print(f"Pretraining complete: {tag}")


# Separate allocation: calibration defaults remain on one H100. The user
# authorized a $130 total ceiling and up to $80 for this training job.
D20_GPU_RATE = 8*0.001097 + 8*0.0000131 + 64*0.00000222
D20_TIMEOUT_SEC = int(77 / D20_GPU_RATE)  # reserve $3 of $80 for overhead


@app.function(image=image, secrets=[secret], volumes={VOLUME_MOUNT: volume},
              gpu="H100:8", cpu=(8, 8), memory=(65536, 65536),
              timeout=D20_TIMEOUT_SEC, scaledown_window=2, retries=0)
def stage_d20_pretrain() -> None:
    """Train d20 now; no post-pretrain evaluation, scaling fit, or SFT is invoked."""
    _setup_cache()
    volume.reload()
    cache = Path(NANOCHAT_CACHE)
    tag = "final-d20-s42"
    destination = cache / "part5" / tag
    record = destination / "launch.json"
    if record.exists() or (cache / "base_checkpoints" / tag).exists():
        raise FileExistsError("Existing d20 launch/checkpoint must be reviewed before retrying")
    manifest = json.loads((cache / "part5" / "preflight.json").read_text(encoding="utf-8"))
    for name, expected in manifest["tokenizer_sha256"].items():
        actual = hashlib.sha256((cache / "tokenizer" / name).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Tokenizer changed since calibration preflight: {name}")
    data_dir = cache / "base_data_climbmix"
    required = [data_dir / f"shard_{index:05d}.parquet" for index in range(150)]
    required.append(data_dir / "shard_06542.parquet")
    if any(not path.is_file() or path.stat().st_size == 0 for path in required):
        raise FileNotFoundError("Required d20 training/validation data are incomplete")
    if hashlib.sha256(required[-1].read_bytes()).hexdigest() != manifest["validation_sha256"]:
        raise ValueError("Validation shard changed since calibration preflight")
    destination.mkdir(parents=True, exist_ok=True)
    state = {"status": "starting", "tag": tag, "gpu": "H100:8", "num_gpus": 8,
             "device_batch_size": 32, "ratio": 12, "seed": 42, "flags": VARIANTS["final"],
             "tokenizer_sha256": manifest["tokenizer_sha256"], "timeout_seconds": D20_TIMEOUT_SEC,
             "started_unix": time.time(), "training_budget_usd": 80, "total_budget_usd": 130,
             "prediction_timing": "Training started before prediction; freeze prediction before final evaluation",
             "in_training_validation": "deferred to avoid seeing target scores before prediction",
             "post_pretrain_evaluation": "separate; not launched by this function"}
    def save():
        record.write_text(json.dumps(state, indent=2), encoding="utf-8")
        volume.commit()
    save()
    try:
        try:
            _pretrain_run("final", 42, 20, 32, 8, defer_validation=True)
        except subprocess.CalledProcessError:
            output = (destination / "pretrain.log").read_text(encoding="utf-8")
            if "out of memory" not in output.lower() or (cache / "base_checkpoints" / tag).exists():
                raise
            # Only retry an initial OOM, before any saved updates. Keep global
            # batch/horizon unchanged; gradient accumulation adjusts itself.
            history = destination / "attempt-batch32"
            history.mkdir()
            for name in ("pretrain.log", "pretrain.json"):
                (destination / name).rename(history / name)
            state["device_batch_size"] = 16
            state["retry_reason"] = "initial CUDA out of memory at microbatch 32"
            save()
            _pretrain_run("final", 42, 20, 16, 8, defer_validation=True)
        state["status"] = "pretraining-complete-awaiting-prediction-and-evaluation"
    except BaseException as error:
        state["status"] = "failed"
        state["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        state["elapsed_seconds"] = time.time() - state["started_unix"]
        state["estimated_compute_usd"] = state["elapsed_seconds"] * D20_GPU_RATE
        save()


def _part5_run_summary(depth: int) -> dict:
    """Read measured logs/checkpoint metadata; never fill results from estimates."""
    tag = _model_tag("final", depth, 42)
    cache = Path(NANOCHAT_CACHE)
    log_dir = cache / "part5" / tag
    train_log = (log_dir / "pretrain.log").read_text(encoding="utf-8")
    eval_log = (log_dir / "eval.log").read_text(encoding="utf-8")
    meta_path = sorted((cache / "base_checkpoints" / tag).glob("meta_*.json"))[-1]
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    train_runtime = json.loads((log_dir / "pretrain.json").read_text(encoding="utf-8"))
    eval_runtime = json.loads((log_dir / "eval.json").read_text(encoding="utf-8"))
    def integer(label):
        return int(re.search(rf"^{label}\s*:\s*([\d,]+)", train_log, re.MULTILINE)[1].replace(",", ""))
    speeds = [int(value.replace(",", "")) for value in re.findall(r"tok/sec:\s*([\d,]+)", train_log)]
    eval_csv = cache / "base_eval" / f"{tag}_{metadata['step']:06d}.csv"
    with eval_csv.open(encoding="utf-8") as source:
        core = next(float(row[2]) for row in csv.reader(source) if row[0].strip() == "CORE")
    elapsed = train_runtime["elapsed_seconds"] + eval_runtime["elapsed_seconds"]
    urls = re.findall(r"https://[^\s\x1b]+", train_log + "\n" + eval_log)
    result = {
        "tag": tag, "depth": depth, "gpus": 1,
        "scaling_params": integer("transformer_matrices") + integer("lm_head"),
        "total_params": integer("total"),
        "tokens": metadata["step"] * metadata["total_batch_size"],
        "val_bpb": float(re.findall(r"val bpb:\s*([\d.]+)", eval_log)[-1]),
        "training_final_val_bpb": metadata["val_bpb"], "core": core,
        "pretrain_wall_seconds": train_runtime["elapsed_seconds"],
        "eval_wall_seconds": eval_runtime["elapsed_seconds"],
        "training_loop_seconds": metadata["loop_state"]["total_training_time"],
        "median_tokens_per_second": statistics.median(speeds[10:] or speeds),
        "estimated_compute_usd": elapsed * (0.001097 + 4*0.0000131 + 32*0.00000222),
        "cost_basis": "Published H100 rate plus requested CPU/RAM; not billing readback",
        "wandb_urls": sorted(set(url for url in urls if "/runs/" in url)),
        "model_config": metadata["model_config"],
    }
    (log_dir / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


@app.function(image=image, volumes={VOLUME_MOUNT: volume}, cpu=0.125, memory=512,
              timeout=24*60*60, scaledown_window=2)
def run_part5_small(budget_usd: float = 45.0, retry_smoke: bool = False) -> dict:
    """Detached, sequential smoke + d8/10/12/14 pretrain/eval; stops at step 4.

    Data/tokenizer preparation must finish first. Reserve $5 of the user's $50
    for that preparation and overhead. This is a runtime-based spending guard,
    not a provider billing limit. No d20, fitting, or SFT is invoked here.
    """
    if not 0 < budget_usd <= 45:
        raise ValueError("Small-run budget must be positive and at most $45")
    if not WANDB or GPU_PRETRAIN != "H100:1":
        raise ValueError("Step 4 requires W&B enabled and exactly one H100")
    _setup_cache()
    destination = Path(NANOCHAT_CACHE) / "part5"
    destination.mkdir(exist_ok=True)
    state_path = destination / "execution.json"
    previous_spend = 0.0
    if state_path.exists():
        previous = json.loads(state_path.read_text(encoding="utf-8"))
        if (not retry_smoke or previous["status"] != "failed" or previous["runs"]
                or any(stage["stage"] != "smoke" for stage in previous["stages"])):
            raise FileExistsError("Review existing execution.json; only a failed initial smoke may be retried")
        previous_spend = previous["spent_estimate_usd"]
        history = destination / "history" / str(time.time_ns())
        history.mkdir(parents=True)
        state_path.rename(history / "execution.json")
        smoke_dir = destination / "final-d12-s42-smoke"
        if smoke_dir.exists():
            smoke_dir.rename(history / smoke_dir.name)
        volume.commit()
    state = {"status": "preflight", "budget_usd": budget_usd, "spent_estimate_usd": previous_spend,
             "started_unix": time.time(), "stages": [], "runs": []}
    def save():
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        volume.commit()
    def gpu_stage(function, stage, **kwargs):
        remaining = budget_usd - state["spent_estimate_usd"]
        rate = 0.001097 + 4*0.0000131 + 32*0.00000222
        timeout = min(PRETRAIN_TIMEOUT_SEC, int(remaining / rate) - 120)
        if timeout < 300:
            raise RuntimeError("Insufficient remaining budget for another stage")
        state["status"] = stage
        save()
        started = time.time()
        try:
            function.with_options(cpu=(4, 4), memory=(32768, 32768),
                                  scaledown_window=2, timeout=timeout).remote(**kwargs)
        finally:
            elapsed = time.time() - started
            volume.reload()
            cost = (elapsed + 30) * rate
            state["spent_estimate_usd"] += cost
            state["stages"].append({"stage": stage, "elapsed_seconds": elapsed,
                                    "estimated_usd": cost})
            save()
    save()
    try:
        state["preflight"] = stage_part5_preflight.remote()
        volume.reload()
        save()
        gpu_stage(smoke_test, "smoke", variant="final", seed=42)
        smoke = (destination / "final-d12-s42-smoke" / "smoke.log").read_text(encoding="utf-8")
        losses = [float(value) for value in re.findall(r"\| loss:\s*([\d.]+)", smoke)]
        if len(losses) < 2 or losses[-1] >= losses[0]:
            raise RuntimeError("Smoke test did not show falling training loss; inspect its log")
        for depth in (8, 10, 12, 14):
            gpu_stage(stage_pretrain, f"d{depth}-pretrain", variant="final", depth=depth)
            gpu_stage(stage_post_pretrain_eval, f"d{depth}-eval", variant="final", depth=depth)
            state["runs"].append(_part5_run_summary(depth))
            save()
            fields = ["tag", "depth", "gpus", "scaling_params", "total_params", "tokens",
                      "val_bpb", "core", "pretrain_wall_seconds", "eval_wall_seconds",
                      "median_tokens_per_second", "estimated_compute_usd", "wandb_urls"]
            with (destination / "run_log.csv").open("w", newline="", encoding="utf-8") as output:
                writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(state["runs"])
            volume.commit()
        state["status"] = "completed-through-step-4"
    except BaseException as error:
        state["status"] = "failed"
        state["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        state["updated_unix"] = time.time()
        save()
    return state


# =============================================================================
# STAGE 3: POST-PRETRAIN EVALUATION
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu=GPU_PRETRAIN,
    timeout=60 * 60 * 2,
)
def stage_post_pretrain_eval(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
    device_batch_size: int = DEVICE_BATCH_SIZE,
    eval_modes: str = "core,bpb,sample",
) -> None:
    """
    Evaluate the base model immediately after pretraining.

    speedrun.sh:
        torchrun ... -m scripts.base_eval -- --device-batch-size=16

    scripts.base_eval runs three evaluations by default (--eval=core,bpb,sample):
        - CORE metric: zero-shot evaluation across 22 diverse benchmarks from
          the DCLM paper (HellaSwag, ARC, BoolQ, LAMBADA, TriviaQA, ...).
          The target is 0.256525 (GPT-2's score). Recent d24 speedruns
          average ~0.26.
        - bits-per-byte on train/val splits
        - a few text samples from the model

    Final CORE and train/val bpb are logged to WandB as {tag}-eval, in the same
    group as the training run. The per-task CORE table is saved on the volume as
    base_eval/{tag}_{step}.csv.

    The eval bundle (benchmark data files) is downloaded by base_eval itself on
    first run and cached in the volume for subsequent runs.
    """
    if not set(eval_modes.split(",")) <= {"core", "bpb", "sample"}:
        raise ValueError(f"Invalid evaluation modes: {eval_modes}")
    _setup_cache()
    tag = _model_tag(variant, depth, seed)

    print(f"Running base model evaluation for {tag} ({eval_modes})...")
    runner = _torchrun
    extra = {}
    if variant == "final":
        runner = _recorded_torchrun
        extra = {"tag": tag, "stage": "eval"}
    runner(
        "scripts.base_eval",
        [
            f"--model-tag={tag}",
            f"--eval={eval_modes}",
            f"--device-batch-size={device_batch_size}",
            f"--run={_wandb_run(tag, 'eval')}",
            f"--wandb-group={variant}",
        ],
        nproc=_N_PRETRAIN_GPUS,
        **extra,
    )

    volume.commit()
    print("Post-pretrain eval complete.")


# =============================================================================
# STAGE 4: SUPERVISED FINE-TUNING (SFT)
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu=GPU_FINETUNE,
    timeout=FINETUNE_TIMEOUT_SEC,
)
def stage_sft(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
) -> None:
    """
    Supervised fine-tuning: teach the model to follow chat instructions.

    speedrun.sh:
        torchrun ... -m scripts.chat_sft -- --run=$WANDB_RUN
        torchrun ... -m scripts.chat_eval -- -i sft

    chat_sft trains on a curated mixture of conversation data with loss masked
    to assistant-only tokens. This is the key structural difference from
    pretraining: the model sees the full context (user + assistant turns) but
    only gets gradient signal from its own tokens. User prompt tokens have
    their targets set to -1, which F.cross_entropy ignores.

    Data mixture:
        - SmolTalk:  ~460K general conversations (dominant)
        - MMLU:      ~100K multiple-choice questions per epoch, x3 epochs
        - GSM8K:     ~8K math word problems with calculator tool use, x4 epochs

    --model-tag loads base_checkpoints/{tag}/ and saves to
    chatsft_checkpoints/{tag}/. All architecture settings come
    from the base checkpoint, as do max_seq_len, batch sizes and LRs.

    chat_eval -i sft runs task-specific evals (ARC-Easy/Challenge, MMLU, GSM8K,
    HumanEval) on the SFT checkpoint and prints the ChatCORE metric.
    """
    _setup_cache()
    tag = _model_tag(variant, depth, seed)

    print(f"Running SFT for {tag}...")
    _torchrun(
        "scripts.chat_sft",
        [f"--model-tag={tag}", f"--run={_wandb_run(tag, 'sft')}"],
        nproc=_N_FINETUNE_GPUS,
    )

    # -i sft tells chat_eval to load the SFT checkpoint (not rl)
    print("Evaluating SFT checkpoint on task benchmarks...")
    _torchrun("scripts.chat_eval", ["-i", "sft", "-g", tag], nproc=_N_FINETUNE_GPUS)

    volume.commit()
    print("SFT complete.")

# =============================================================================
# STAGE 5: REINFORCEMENT LEARNING (optional)
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu=GPU_FINETUNE,
    timeout=FINETUNE_TIMEOUT_SEC,
)
def stage_rl(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
) -> None:
    """
    Optional RL stage to boost math reasoning on GSM8K.

        torchrun ... -m scripts.chat_rl -- --run=$WANDB_RUN
        torchrun ... -m scripts.chat_eval -- -i rl

    Uses a simplified GRPO/REINFORCE variant trained on GSM8K math word
    problems. The model generates multiple candidate answers, checks each
    against the ground truth integer, and uses correct/incorrect as a binary
    reward signal. No value network, no KL penalty against the SFT reference.

    chat_rl starts from chatsft_checkpoints/{tag}/ and saves to
    chatrl_checkpoints/{tag}/.

    This stage is NOT part of the default pipeline. Run it separately after
    stage_sft:
        modal run nanochat_modal.py::stage_rl --variant peri-ln
    """
    _setup_cache()
    tag = _model_tag(variant, depth, seed)

    print(f"Running RL (GRPO on GSM8K) for {tag}...")
    _torchrun(
        "scripts.chat_rl",
        [f"--model-tag={tag}", f"--run={_wandb_run(tag, 'rl')}"],
        nproc=_N_FINETUNE_GPUS,
    )

    print("Evaluating RL checkpoint...")
    _torchrun("scripts.chat_eval", ["-i", "rl", "-g", tag], nproc=_N_FINETUNE_GPUS)

    volume.commit()
    print("RL complete.")


# =============================================================================
# STAGE 6: CHAT SAMPLE
# =============================================================================

@app.function(image=image, volumes={VOLUME_MOUNT: volume}, gpu="H100:1",
              cpu=(2, 2), memory=(16384, 16384), timeout=300, scaledown_window=2, retries=0)
def stage_base_prompt(prompt: str, depth: int = 20, temperature: float = 0.0, max_tokens: int = 64) -> None:
    """Ask final d12 or d20 a question using the comparison's three-shot Q/A format."""
    if depth not in (12, 20) or not prompt.strip() or not 1 <= max_tokens <= 256 or not 0 <= temperature <= 2:
        raise ValueError("Use depth 12/20, a question, 1–256 max tokens, and temperature 0–2")
    _setup_cache()
    subprocess.run(["uv", "run", "python", "-m", "scripts.base_prompt", "--depth", str(depth),
                    "--prompt", prompt, "--temperature", str(temperature), "--max-tokens", str(max_tokens)],
                   cwd="/root/nanochat", check=True)


@app.function(image=image, volumes={VOLUME_MOUNT: volume}, gpu="H100:1",
              cpu=(2, 2), memory=(16384, 16384), timeout=900, scaledown_window=2, retries=0)
def stage_part5_questions() -> None:
    """Run the frozen 80-question pool on final d12/d20 base checkpoints."""
    _setup_cache()
    destination = Path(NANOCHAT_CACHE) / "part5/questions_base_v1"
    started = time.time()
    try:
        subprocess.run(["uv", "run", "python", "-m", "scripts.part5_questions",
                        "--questions", "/root/part5_questions.tsv", "--output", str(destination)],
                       cwd="/root/nanochat", check=True)
    finally:
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "runtime.json").write_text(json.dumps({
            "elapsed_seconds": time.time() - started, "requested_gpu": "H100:1",
            "timeout_seconds": 900,
        }, indent=2), encoding="utf-8")
        volume.commit()


@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="H100:1",
    timeout=60 * 10,
)
def stage_chat_sample(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
    prompt: str = "Why is the sky blue?",
    source: str = "sft",
) -> None:
    """
    Get a single response from the finetuned model to confirm inference works.

    speedrun.sh (commented out at the end):
        python -m scripts.chat_cli -p "Why is the sky blue?"

    For an interactive chat, run chat_cli without -p in a Modal shell instead.
    """
    _setup_cache()
    tag = _model_tag(variant, depth, seed)
    _python("scripts.chat_cli", ["-i", source, "-g", tag, "-p", repr(prompt)])


# =============================================================================
# NEEDLE-IN-A-HAYSTACK EVAL
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="H100:1",
    timeout=60 * 30,
)
def stage_needle_eval(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
    num_trials: int = 200,
    distractors: int = 0,
    distances: str = "20,100,400,800,1200,1900",
) -> None:
    """
    Test long-range recall on an existing checkpoint, with no retraining.

    Every variant gets identical trials. Results are saved on the volume as
    needle_eval/{tag}_{step}_k{distractors}.csv and logged to WandB as
    {tag}-needle-k{distractors}.
    """
    _setup_cache()
    tag = _model_tag(variant, depth, seed)
    _python(
        "scripts.needle_eval",
        [
            f"--model-tag={tag}",
            f"--num-trials={num_trials}",
            f"--distractors={distractors}",
            f"--distances={distances}",
            f"--run={_wandb_run(tag, f'needle-k{distractors}')}",
            f"--wandb-group={variant}",
        ],
    )
    volume.commit()
    print("Needle eval complete.")


# =============================================================================
# FULL PIPELINE (main entrypoint)
# =============================================================================

@app.local_entrypoint()
def main(
    variant: str = DEFAULT_VARIANT,
    seed: int = DEFAULT_SEED,
    depth: int = DEPTH,
    sft: bool = True,
) -> None:
    """
    Run the complete pipeline for one variant and seed, mirroring
    runs/speedrun.sh end-to-end.

    This is what executes when you run: modal run nanochat_modal.py --variant ...

    Stage order (matches speedrun.sh top to bottom):
        0. Download ClimbMix shards          (CPU, ~15 min for 170 shards)
        1. Train BPE tokenizer               (1 GPU, ~2 min)
        2. Pretrain base model               (8 GPU, ~1.65 hours for d24)
        3. Post-pretrain eval (CORE + bpb)   (8 GPU, ~20-30 min)
        4. SFT + chat_eval                   (4 GPU, ~30-45 min)  [skip: --no-sft]
        5. Chat sample                       (1 GPU, ~1 min)      [skip: --no-sft]

    Stages 0 and 1 are no-ops once the data and tokenizer are on the volume,
    so running a second variant goes almost straight to pretraining.

    Each stage is a separate Modal function call with its own container, GPU
    allocation, and log stream. If a stage fails, re-run it individually:
        modal run nanochat_modal.py::stage_pretrain --variant peri-ln
    """
    tag = _model_tag(variant, depth, seed)  # validates variant before spending anything
    run = dict(variant=variant, seed=seed, depth=depth)

    w = 64
    print("\n" + "=" * w)
    print("nanochat experiments -- Modal Edition")
    print(f"  variant={variant}  flags={VARIANTS[variant] or '(none)'}  tag={tag}")
    print(f"  depth={depth}  ratio={TARGET_PARAM_DATA_RATIO}  shards={NUM_SHARDS}  "
          f"gpu={GPU_PRETRAIN}  fp8={FP8}  wandb={WANDB}")
    print("=" * w + "\n")

    print("[0/5] Downloading ClimbMix shards...")
    stage_data.remote(num_shards=NUM_SHARDS)

    print("[1/5] Training tokenizer...")
    stage_tokenizer.remote()

    print(f"[2/5] Pretraining {tag} (the long one)...")
    stage_pretrain.remote(**run)

    print("[3/5] Evaluating base model (CORE + bits-per-byte)...")
    stage_post_pretrain_eval.remote(**run)

    if sft:
        print("[4/5] Supervised fine-tuning + eval...")
        stage_sft.remote(**run)

        print("[5/5] Chat sample...")
        stage_chat_sample.remote(**run)
    else:
        print("[4-5/5] Skipping SFT and chat sample (--no-sft).")

    print("\n" + "=" * w)
    print(f"Pipeline complete for {tag}!")
    print("  Checkpoints are in the 'nanochat-vol' Modal Volume.")
    print(f"  Optional RL stage: modal run nanochat_modal.py::stage_rl --variant {variant} --seed {seed}")
    print("=" * w + "\n")


# =============================================================================
# SMOKE TEST (cheap, 1 GPU)
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="H100:1",
    timeout=60 * 30,
)
def smoke_test(variant: str = DEFAULT_VARIANT, seed: int = DEFAULT_SEED, steps: int = 60) -> None:
    """
    Cheap check that a variant trains and logs to WandB before paying for a full run.

    Runs `steps` optimizer steps of the d12 model on 1 H100 (a few minutes,
    well under $1), with a val-bpb eval and residual-norm log at step 0, the
    middle and the end. Logs to WandB as {variant}-d12-s{seed}-smoke in the
    "smoke" group. Needs the data and tokenizer on the volume first:
        modal run nanochat_modal.py::stage_data
        modal run nanochat_modal.py::stage_tokenizer
    """
    _setup_cache()
    tokenizer_path = os.path.join(NANOCHAT_CACHE, "tokenizer", "tokenizer.pkl")
    if not os.path.exists(tokenizer_path):
        raise RuntimeError("No tokenizer on the volume yet: run stage_data and then stage_tokenizer first.")
    tag = _model_tag(variant, 12, seed) + "-smoke"
    print(f"Smoke test: tag={tag}, flags={VARIANTS[variant] or '(none)'}, steps={steps}")
    args = [
        "--depth=12",
        f"--device-batch-size={DEVICE_BATCH_SIZE}",
        f"--seed={seed}",
        f"--model-tag={tag}",
        f"--run={_wandb_run(tag)}",
        "--wandb-group=smoke",
        f"--num-iterations={steps}",
        f"--eval-every={max(steps // 2, 1)}",
        f"--eval-tokens={4 * 524288}",   # small val set, just to see the number move
        "--core-metric-every=-1",        # CORE is slow and meaningless this early
        "--sample-every=-1",
        "--save-every=-1",
        *VARIANTS[variant],
    ]
    if FP8:
        args.append("--fp8")
    if variant == "final":
        _recorded_torchrun("scripts.base_train", args, tag=tag, stage="smoke", nproc=1)
    else:
        _torchrun("scripts.base_train", args, nproc=1)
    print("\nSmoke test passed. Check WandB for val/bpb and resid_rms/* under the 'smoke' group.")


# =============================================================================
# QUICK TEST
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="H100:4",
    timeout=60 * 60 * 2,
)
def quick_test(variant: str = DEFAULT_VARIANT, seed: int = DEFAULT_SEED) -> None:
    """
    End-to-end smoke test for one variant using a tiny d12 model and only 8
    data shards.

    d12 = 12-layer transformer, ~110M matmul params (GPT-1 scale).
    Downloads only 8 shards (~800MB) + the validation shard.

    If this passes without errors, you know:
        - The container image built correctly (uv / CUDA deps all work)
        - The volume mount is working (data persists)
        - torchrun multi-GPU distributed training works
        - The variant's flags reach base_train and survive the checkpoint
        - The full code path from data -> tokenizer -> pretrain -> SFT -> chat runs
    """
    _setup_cache()
    # Separate tag so the smoke test never collides with a real d12 run
    tag = _model_tag(variant, 12, seed) + "-quick"

    nproc = 4

    # 1. Download a handful of shards to get data on the volume
    print("Downloading 8 shards for quick test...")
    _python("nanochat.dataset", ["-n 8"])
    volume.commit()

    # 2. Train tokenizer on 500M chars instead of 2B (much faster). Reuses an
    #    existing tokenizer so we never overwrite the one a full run trained on.
    #    Note the reverse: if this runs first, full runs reuse this smaller
    #    tokenizer. Run stage_tokenizer first if that matters.
    _train_tokenizer_if_missing(max_chars=500_000_000)

    # 3. Quick pretrain: d12, skip CORE metric (slow), skip intermediate saves
    print(f"Pretraining {tag} (no CORE metric, no intermediate saves)...")
    _torchrun(
        "scripts.base_train",
        [
            "--depth=12",
            "--device-batch-size=32",
            f"--seed={seed}",
            f"--model-tag={tag}",
            "--run=dummy",
            "--core-metric-every=999999",   # skip CORE during training (it's slow)
            "--sample-every=-1",            # skip intermediate samples
            "--save-every=-1",              # skip intermediate checkpoints
            *VARIANTS[variant],
        ],
        nproc=nproc,
    )

    # 4. Minimal SFT to verify the code path runs end-to-end.
    print("Quick SFT...")
    _torchrun("scripts.chat_sft", ["--run=dummy", f"--model-tag={tag}"], nproc=nproc)

    # 5. Chat sample to confirm inference works
    print("Chat sample...")
    _python("scripts.chat_cli", ['-p "Hello, who are you?"', "-i sft", f"-g {tag}"])

    volume.commit()
    print("\nQuick test passed! Ready for the full run.")


# =============================================================================
# PART 3: HARDWARE BENCHMARK
# =============================================================================

BENCHMARK_VARIANT = "peri-ln"
BENCHMARK_SEED = 42


def _hardware_benchmark(hardware: str, steps: int, device_batch_size: int, variant: str) -> None:
    """Run a fixed-step benchmark without touching the original checkpoints."""
    _setup_cache()
    base_tag = _model_tag(variant, DEPTH, BENCHMARK_SEED)
    tag = f"{base_tag}-bench-{hardware}-{steps}steps"
    args = [
        f"--depth={DEPTH}",
        f"--device-batch-size={device_batch_size}",
        f"--seed={BENCHMARK_SEED}",
        f"--model-tag={tag}",
        f"--run={_wandb_run(tag)}",
        "--wandb-group=hardware-benchmark",
        f"--num-iterations={steps}",
        "--eval-every=-1",
        "--core-metric-every=-1",
        "--sample-every=-1",
        "--save-every=-1",
        *VARIANTS[variant],
    ]
    _torchrun("scripts.base_train", args, nproc=1)
    volume.commit()
    print(f"Benchmark complete: {tag}")


@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="L40S",
    timeout=PRETRAIN_TIMEOUT_SEC,
)
def bench_l40s(steps: int, device_batch_size: int = DEVICE_BATCH_SIZE,
               variant: str = BENCHMARK_VARIANT) -> None:
    _hardware_benchmark("l40s", steps, device_batch_size, variant)


@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="A100-80GB",
    timeout=PRETRAIN_TIMEOUT_SEC,
)
def bench_a100(steps: int, device_batch_size: int = DEVICE_BATCH_SIZE,
               variant: str = BENCHMARK_VARIANT) -> None:
    _hardware_benchmark("a100", steps, device_batch_size, variant)


@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="H100!",
    timeout=PRETRAIN_TIMEOUT_SEC,
)
def bench_h100(steps: int, device_batch_size: int = DEVICE_BATCH_SIZE,
               variant: str = BENCHMARK_VARIANT) -> None:
    _hardware_benchmark("h100", steps, device_batch_size, variant)
