"""
Run the Peri-LN experiments on Modal.

Adapted from the CSC490 nanochat tutorial's Modal script (Angela Sha). Every
stage takes a --variant and --seed, which pick the base_train flags from
VARIANTS and a checkpoint tag of the form {variant}-d{depth}-s{seed}, so runs
never overwrite each other and later stages load the right checkpoint.

Usage (run from a3-peri-ln/)
---------------------------------
Full pipeline for one variant and seed (mirrors `bash runs/speedrun.sh`):
    modal run nanochat_modal.py --variant baseline
    modal run nanochat_modal.py --variant peri-ln --seed 1

Skip SFT/chat and stop after base eval (enough to compare pretraining):
    modal run nanochat_modal.py --variant peri-ln --no-sft

Individual stages (to re-run one step; same --variant/--seed/--depth flags):
    modal run nanochat_modal.py::stage_data
    modal run nanochat_modal.py::stage_tokenizer
    modal run nanochat_modal.py::stage_pretrain --variant peri-ln
    modal run nanochat_modal.py::stage_post_pretrain_eval --variant peri-ln
    modal run nanochat_modal.py::stage_sft --variant peri-ln
    modal run nanochat_modal.py::stage_rl --variant peri-ln        # optional
    modal run nanochat_modal.py::stage_chat_sample --variant peri-ln

Cheap smoke test (60 steps on 1 H100; needs stage_data and stage_tokenizer first):
    modal run nanochat_modal.py::smoke_test --variant peri-ln

Full smoke test (full d12 pretrain + SFT on 4 H100s, much more expensive):
    modal run nanochat_modal.py::quick_test --variant peri-ln

Variants (see README.md)
------------------------
    baseline       upstream nanochat (Pre-LN only)
    peri-ln        --peri-ln (normalize attention and MLP outputs)
    baseline-lr04  --matrix-lr=0.04 (2x the default Muon LR)
    peri-ln-lr04   --peri-ln --matrix-lr=0.04

Cost reference (8xH100 at ~$31/hr for the node)
-----------------------------------------------
    quick_test  d12, 8 shards    : ~15-30 min on 4xH100
    speedrun    d24, 170 shards  : ~1.65 hr pretraining (+ eval, SFT)
Each variant x seed is a separate pretraining run at that cost.

Notes
-----
- Modal Volumes persist data between runs, so downloaded shards, the
  tokenizer and checkpoints survive container restarts. Stages skip work
  already done where possible. Data and tokenizer are shared by all variants.
- The local nanochat/ folder is copied into the image, so code changes there
  are picked up on the next `modal run`.
- Last synced against nanochat repo commit 92d63d4.
"""

import os
import subprocess
from pathlib import Path
import modal
from modal import App, Image as ModalImage, Volume, Secret

# =============================================================================
# CONFIGURATION
# =============================================================================

# ── Experiment variants ──────────────────────────────────────────────────────
# Extra scripts.base_train flags per variant. The flags are stored in the
# checkpoint, so eval/SFT/chat only need the matching --model-tag.
VARIANTS = {
    "baseline": [],
    "peri-ln": ["--peri-ln"],
    # Stability check: 2x the default Muon LR (0.02). Peri-LN should tolerate it better than Pre-LN.
    "baseline-lr04": ["--matrix-lr=0.04"],
    "peri-ln-lr04": ["--peri-ln", "--matrix-lr=0.04"],
}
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
NUM_SHARDS = 75  # picochat: d12 needs ~35, d16 needs ~75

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
WANDB = True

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

app = modal.App("nanochat-peri-ln")

# Persistent network volume: survives container shutdowns.
# Stores downloaded shards (~16GB), tokenizer, checkpoints, eval bundle.
# First time you run, Modal creates this automatically.
volume = Volume.from_name("nanochat-vol", create_if_missing=True)

# Secret: injects WANDB_API_KEY as an env var inside containers.
# Create once with:
#   modal secret create nanochat-secrets WANDB_API_KEY=...
# (nanochat no longer needs HF_TOKEN; all datasets it downloads are public.)
secret = Secret.from_name("nanochat-secrets")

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
    """
    Run a nanochat training script under torchrun for multi-GPU distributed execution.

    Mirrors the pattern used throughout speedrun.sh:
        torchrun --standalone --nproc_per_node=$NPROC_PER_NODE -m {module} -- {args}

    torchrun spawns `nproc` processes (one per GPU), assigns each a local rank,
    and sets up NCCL for gradient synchronisation across GPUs.
    --standalone means single-node (no multi-machine rendezvous server needed).
    The -- separates torchrun's own flags from the script's argument parser.
    """
    args = args or []
    args_str = (" -- " + " ".join(args)) if args else ""
    cmd = (
        f"cd /root/nanochat && "
        f"uv run torchrun --standalone --nproc_per_node={nproc} -m {module}{args_str}"
    )
    _run(cmd)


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
    volume.commit()
    print(f"Done: {num_shards} shards downloaded.")


# =============================================================================
# STAGE 1: TOKENIZER TRAINING
# =============================================================================

@app.function(
    image=image,
    secrets=[secret],
    volumes={VOLUME_MOUNT: volume},
    gpu="H100:1",
    timeout=60 * 30,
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
        f"device_batch_size={device_batch_size}, nproc={_N_PRETRAIN_GPUS}"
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
    if FP8:
        args.append("--fp8")
    _torchrun("scripts.base_train", args, nproc=_N_PRETRAIN_GPUS)

    volume.commit()
    print(f"Pretraining complete: {tag}")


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
    _setup_cache()
    tag = _model_tag(variant, depth, seed)

    print(f"Running base model evaluation for {tag} (CORE + bpb + samples)...")
    _torchrun(
        "scripts.base_eval",
        [
            f"--model-tag={tag}",
            f"--device-batch-size={device_batch_size}",
            f"--run={_wandb_run(tag, 'eval')}",
            f"--wandb-group={variant}",
        ],
        nproc=_N_PRETRAIN_GPUS,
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
    chatsft_checkpoints/{tag}/. The Peri-LN setting comes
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
    print("nanochat Peri-LN -- Modal Edition")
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
