"""
Reinforcement learning on GSM8K via "GRPO".

I put GRPO in quotes because we actually end up with something a lot
simpler and more similar to just REINFORCE:

1) Delete trust region, so there is no KL regularization to a reference model
2) We are on policy, so there's no need for PPO ratio+clip.
3) We use DAPO style normalization that is token-level, not sequence-level.
4) Instead of z-score normalization (r - mu)/sigma, only use (r - mu) as the advantage.

1 GPU:
python -m scripts.chat_rl

8 GPUs:
torchrun --standalone --nproc_per_node=8 -m scripts.chat_rl -- --run=default
"""

import argparse
import json
import os
import itertools
import wandb
import torch
import torch.distributed as dist
from nanochat.common import compute_init, compute_cleanup, print0, get_base_dir, DummyWandb, autodetect_device_type
from nanochat.checkpoint_manager import save_checkpoint, load_model
from nanochat.engine import Engine
from tasks.gsm8k import GSM8K
from tasks.gsm8k_rewards import REWARDS, compute_reward, reference_answer, parse_response
from nanochat.stop_token import append_stop_tokens

# -----------------------------------------------------------------------------
# CLI arguments
parser = argparse.ArgumentParser(description="Reinforcement learning on GSM8K")
# Logging
parser.add_argument("--run", type=str, default="dummy", help="wandb run name ('dummy' disables wandb logging)")
parser.add_argument("--wandb-project", type=str, default="nanochat-rl", help="wandb project")
parser.add_argument("--wandb-group", type=str, default=None, help="wandb group (e.g. part3, part4, part3-smoke)")
parser.add_argument("--wandb-tags", type=str, default="", help="comma-separated wandb tags")
# Runtime
parser.add_argument("--device-type", type=str, default="", help="cuda|cpu|mps (empty = autodetect)")
# Model loading
parser.add_argument("--model-tag", type=str, default=None, help="model tag to load from")
parser.add_argument("--model-step", type=int, default=None, help="model step to load from")
parser.add_argument("--output-tag", type=str, default=None, help="chatrl_checkpoints/ subdirectory to save to (default: --model-tag); set it so several RL runs from one SFT model do not overwrite each other")
# Training horizon
parser.add_argument("--num-epochs", type=int, default=1, help="number of epochs over GSM8K")
parser.add_argument("--num-steps", type=int, default=-1, help="override the number of steps (-1 = one pass per epoch); for smoke tests. NOTE: changes the LR schedule")
parser.add_argument("--stop-step", type=int, default=-1, help="save a checkpoint at this step and exit, keeping the full-run LR schedule (-1 = run to the end); for matched-step comparisons")
parser.add_argument("--seed", type=int, default=0, help="rollout sampling seed (0 = upstream's seeds exactly)")
# Reward (A4 Part 4 adds entries to tasks/gsm8k_rewards.REWARDS)
parser.add_argument("--train-stop-token", action="store_true", help="A4 H3.1: also train on the sampled terminal token (upstream drops it, so stopping never gets a gradient); default off = upstream")
parser.add_argument("--reward", type=str, default="correct", help=f"reward function: one of {sorted(REWARDS)}")
# Per-sample logging (A4 Part 3): every rollout and eval sample goes to JSONL
parser.add_argument("--log-tag", type=str, default=None, help="subdirectory of chatrl_logs/ for per-sample logs (default: --run, or the model tag)")
parser.add_argument("--no-sample-log", action="store_true", help="disable the per-sample JSONL logs")
# Batch sizes / sampling
parser.add_argument("--device-batch-size", type=int, default=8, help="max batch size per forward pass")
parser.add_argument("--examples-per-step", type=int, default=16, help="total examples per optimization step across all ranks")
parser.add_argument("--num-samples", type=int, default=16, help="number of samples per example/question")
# Generation
parser.add_argument("--max-new-tokens", type=int, default=256, help="max tokens to generate per sample")
parser.add_argument("--temperature", type=float, default=1.0, help="sampling temperature")
parser.add_argument("--top-k", type=int, default=50, help="top-k sampling (0 = disabled)")
# Optimization
parser.add_argument("--embedding-lr", type=float, default=0.2, help="learning rate for embedding parameters (Adam)")
parser.add_argument("--unembedding-lr", type=float, default=0.004, help="learning rate for unembedding parameters (Adam)")
parser.add_argument("--matrix-lr", type=float, default=0.02, help="learning rate for matrix parameters (Muon)")
parser.add_argument("--weight-decay", type=float, default=0.0, help="weight decay for embedding/unembedding parameters (Adam)")
parser.add_argument("--init-lr-frac", type=float, default=0.05, help="initial LR as fraction of base LR")
# Evaluation / checkpointing
parser.add_argument("--eval-every", type=int, default=60, help="evaluate pass@k every N steps")
parser.add_argument("--eval-examples", type=int, default=400, help="number of examples for pass@k evaluation")
parser.add_argument("--save-every", type=int, default=60, help="save checkpoint every N steps")
args = parser.parse_args()
user_config = vars(args).copy()
user_config["git_commit"] = os.environ.get("A4_GIT_COMMIT", "unknown") # set by a4/part3/modal_rl.py
user_config["git_dirty"] = os.environ.get("A4_GIT_DIRTY", "unknown") # uncommitted files at launch, if any
# -----------------------------------------------------------------------------

# Init compute/precision
device_type = autodetect_device_type() if args.device_type == "" else args.device_type
ddp, ddp_rank, ddp_local_rank, ddp_world_size, device = compute_init(device_type)
master_process = ddp_rank == 0 # this process will do logging, checkpointing etc.

# wandb logging init
use_dummy_wandb = args.run == "dummy" or not master_process
wandb_run = DummyWandb() if use_dummy_wandb else wandb.init(project=args.wandb_project, name=args.run, group=args.wandb_group, config=user_config,
                                                                tags=[t for t in args.wandb_tags.split(",") if t])
if not use_dummy_wandb: # plot everything against the RL step, not wandb's internal log counter
    wandb_run.define_metric("step")
    wandb_run.define_metric("*", step_metric="step")

# Init model and tokenizer
model, tokenizer, meta = load_model("sft", device, phase="eval", model_tag=args.model_tag, step=args.model_step)
engine = Engine(model, tokenizer) # for sampling rollouts

# -----------------------------------------------------------------------------
# Rollout / sampling generator loop that yields batches of examples for training

train_task = GSM8K(subset="main", split="train")
val_task = GSM8K(subset="main", split="test")
num_steps = (len(train_task) // args.examples_per_step) * args.num_epochs
if args.num_steps > 0:
    num_steps = args.num_steps
print0(f"Calculated number of steps: {num_steps}")
assert args.stop_step < num_steps, f"--stop-step={args.stop_step} must be < num_steps={num_steps}"

# Per-sample JSONL logs, one file per rank so ranks never contend for a file.
# rollouts_rank{r}.jsonl: one row per sampled training completion
# eval_rank{r}.jsonl:     one row per sampled eval completion
log_tag = args.log_tag or (args.run if args.run != "dummy" else (args.model_tag or "default"))
log_dir = os.path.join(get_base_dir(), "chatrl_logs", log_tag)
rollout_log = eval_log = None
if not args.no_sample_log:
    os.makedirs(log_dir, exist_ok=True)
    rollout_log = open(os.path.join(log_dir, f"rollouts_rank{ddp_rank}.jsonl"), "a", encoding="utf-8")
    eval_log = open(os.path.join(log_dir, f"eval_rank{ddp_rank}.jsonl"), "a", encoding="utf-8")
    if master_process:
        with open(os.path.join(log_dir, "config.json"), "w", encoding="utf-8") as f:
            json.dump({**user_config, "num_steps": num_steps, "world_size": ddp_world_size}, f, indent=2)
    print0(f"Per-sample logs: {log_dir}")

def write_rows(fh, rows):
    if fh is None:
        return
    for row in rows:
        fh.write(json.dumps(row) + "\n")
    fh.flush()

@torch.no_grad()
def get_batch():
    assistant_end = tokenizer.encode_special("<|assistant_end|>") # ok to use this token, it's only for padding and isn't used in the loss.
    rank_indices = range(ddp_rank, len(train_task), ddp_world_size) # each rank is responsible for different examples in the training data
    for example_idx in itertools.cycle(rank_indices):

        # First get the full conversation of both user and assistant messages
        conversation = train_task[example_idx]

        # Tokenize the conversation, deleting the last Assistant message and priming the Assistant for a completion instead
        # (i.e. keep the <|assistant_start|>, but delete everything after it)
        tokens = tokenizer.render_for_completion(conversation)
        prefix_length = len(tokens)

        # Generate num_samples samples using batched generation, use loop to avoid OOMs
        model.eval() # ensure the model is in eval mode
        generated_token_sequences = []
        masks = []
        terminals = []
        num_sampling_steps = args.num_samples // args.device_batch_size # go sequentially to prevent OOMs
        for sampling_step in range(num_sampling_steps):
            seed_key = (step, example_idx, sampling_step) if args.seed == 0 else (args.seed, step, example_idx, sampling_step)
            seed = hash(seed_key) & 0x7FFFFFFF # positive half of int32 (int tuples hash deterministically)
            generated_token_sequences_batch, masks_batch, terminals_batch = engine.generate_batch(
                tokens,
                num_samples=args.device_batch_size,
                max_tokens=args.max_new_tokens,
                temperature=args.temperature,
                top_k=args.top_k,
                seed=seed, # must make sure to change the seed for each sampling step
                return_terminals=True, # A4: sampling is unchanged; only reports which token ended each sample
            )
            generated_token_sequences.extend(generated_token_sequences_batch)
            masks.extend(masks_batch)
            terminals.extend(terminals_batch)

        # Calculate the rewards for each sample
        rewards = []
        rows = []
        ref = reference_answer(conversation)
        for sample_idx, sample_tokens in enumerate(generated_token_sequences):
            # Get just the generated tokens (after the prompt)
            generated_tokens = sample_tokens[prefix_length:]
            # Decode the generated response
            generated_text = tokenizer.decode(generated_tokens)
            # Calculate the reward (args.reward="correct" is identical to train_task.reward)
            reward, components, parsed, correct = compute_reward(args.reward, conversation, generated_text)
            rewards.append(reward)
            rows.append({
                "step": step, "rank": ddp_rank, "example_idx": example_idx, "sample_idx": sample_idx,
                "reward": reward, "components": components, "correct": correct,
                "pred": parsed["pred"], "ref": ref, "has_marker": parsed["has_marker"],
                "num_tool_calls": parsed["num_tool_calls"],
                "num_tokens": len(generated_tokens),
                "truncated": len(generated_tokens) >= args.max_new_tokens,
                "stop_token": None if terminals[sample_idx] is None else ("assistant_end" if terminals[sample_idx] == assistant_end else "bos"),
                "response": generated_text,
            })
        group_mean = sum(rewards) / len(rewards)
        for row in rows:
            row["advantage"] = row["reward"] - group_mean
        write_rows(rollout_log, rows)
        rollout_stats.append(rows)

        # A4 H3.1: append the sampled terminal token (mask 1) after rewards are computed, so rewards and logs are
        # identical to upstream and only the loss changes. Off by default.
        stop_pos = [-1] * len(generated_token_sequences)
        if args.train_stop_token:
            generated_token_sequences, masks, stop_pos = append_stop_tokens(generated_token_sequences, masks, terminals)
        # Pad the sequences so that their lengths (in time) match
        max_length = max(len(seq) for seq in generated_token_sequences)
        padded_generated_token_sequences = [seq + [assistant_end] * (max_length - len(seq)) for seq in generated_token_sequences]
        padded_masks = [mask + [0] * (max_length - len(mask)) for mask in masks]
        # Stack up the sequences and masks into PyTorch tensors
        ids = torch.tensor(padded_generated_token_sequences, dtype=torch.long, device=device)
        mask_ids = torch.tensor(padded_masks, dtype=torch.long, device=device)
        # Generate autoregressive inputs and targets to the Transformer
        inputs = ids[:, :-1]
        targets = ids[:, 1:].clone() # clone to avoid in-place modification:
        targets[mask_ids[:, 1:] == 0] = -1 # <-- inplace modification right here. -1 is the ignore index
        # NOTE also that the Engine returns mask=0 for BOTH the prompt tokens AND the tool use tokens.
        # So we will (correctly) end up not training on the prompt tokens, or the tool use forced tokens.
        rewards = torch.tensor(rewards, dtype=torch.float, device=device)
        # Calculate the advantages by simply subtracting the mean (instead of z-score (x-mu)/sigma)
        mu = rewards.mean()
        advantages = rewards - mu
        # A4: stop-token position in targets (targets = ids[:, 1:]), -1 if none; and whether the sample has an answer line
        stop_target_pos = torch.tensor([p - 1 if p >= 0 else -1 for p in stop_pos], dtype=torch.long, device=device)
        has_marker = torch.tensor([row["has_marker"] for row in rows], dtype=torch.bool, device=device)
        # yield inputs/targets as (B, T) of ids and rewards as (B,) of floats
        yield generated_token_sequences, inputs, targets, rewards, advantages, (stop_target_pos, has_marker)

# -----------------------------------------------------------------------------
# Simple evaluation loop for GSM8K pass@k
def run_gsm8k_eval(task, tokenizer, engine,
    max_examples=None,
    num_samples=1,
    max_completion_tokens=256,
    temperature=0.0,
    top_k=50
):
    """
    Evaluates GSM8K task and returns a list of records of evaluation outcomes.
    In a distributed setting, all ranks cooperate but this function will NOT
    do the reduction across ranks. This is the responsibility of the caller.
    Because the evaluation can take a while, this function will yield records one by one.
    """
    max_examples = min(max_examples, len(task)) if max_examples is not None else len(task)
    for idx in range(ddp_rank, max_examples, ddp_world_size):
        conversation = task[idx]
        tokens = tokenizer.render_for_completion(conversation)
        prefix_length = len(tokens)
        # Generate k samples using batched generation inside the Engine
        assert num_samples <= args.device_batch_size # usually this is true. we can add a loop if not...
        generated_token_sequences, masks = engine.generate_batch(
            tokens,
            num_samples=num_samples,
            max_tokens=max_completion_tokens,
            temperature=temperature,
            top_k=top_k
        )
        # Check each sample for correctness
        outcomes = []
        for sample_tokens in generated_token_sequences:
            generated_tokens = sample_tokens[prefix_length:]
            generated_text = tokenizer.decode(generated_tokens)
            is_correct = task.evaluate(conversation, generated_text)
            parsed = parse_response(generated_text)
            outcomes.append({
                "is_correct": is_correct,
                "pred": parsed["pred"],
                "has_marker": parsed["has_marker"],
                "num_tool_calls": parsed["num_tool_calls"],
                "num_tokens": len(generated_tokens),
                "truncated": len(generated_tokens) >= max_completion_tokens,
                "response": generated_text,
            })
        # A bit bloated because I wanted to do more complex logging at one point.
        record = {
            "idx": idx,
            "ref": reference_answer(conversation),
            "outcomes": outcomes,
        }
        yield record

# -----------------------------------------------------------------------------
# Training loop

# Init the optimizer
optimizer = model.setup_optimizer(
    unembedding_lr=args.unembedding_lr,
    embedding_lr=args.embedding_lr,
    matrix_lr=args.matrix_lr,
    weight_decay=args.weight_decay,
)

# Set the initial learning rate as a fraction of the base learning rate
for group in optimizer.param_groups:
    group["lr"] = group["lr"] * args.init_lr_frac
    group["initial_lr"] = group["lr"]

# Learning rate scheduler: simple rampdown to zero over num_steps
def get_lr_multiplier(it):
    lrm = 1.0 - it / num_steps
    return lrm

# Calculate the number of examples each rank handles to achieve the desired examples_per_step
print0(f"Total sequences per step: {args.examples_per_step * args.num_samples}") # total batch size in sequences/step
assert args.examples_per_step % ddp_world_size == 0, "Desired examples per step must be divisible by the number of ranks"
examples_per_rank = args.examples_per_step // ddp_world_size # per GPU
print0(f"Calculated examples per rank: {examples_per_rank}")

# Kick off the training loop
rollout_stats = [] # per-example rollout rows from get_batch, consumed for logging each step
batch_iterator = get_batch()
for step in range(num_steps):

    # Evaluate the model once in a while and log to wandb
    if step % args.eval_every == 0:
        model.eval()
        passk = torch.zeros(args.device_batch_size, device=device) # pass@k for k=1..device_batch_size
        records_iter = run_gsm8k_eval(val_task, tokenizer, engine, num_samples=args.device_batch_size, max_examples=args.eval_examples, temperature=1.0)
        records = list(records_iter) # collect all records
        write_rows(eval_log, [
            {"step": step, "rank": ddp_rank, "example_idx": r["idx"], "sample_idx": i, "ref": r["ref"], **o}
            for r in records for i, o in enumerate(r["outcomes"])
        ])
        for k in range(1, args.device_batch_size + 1):
            passk[k - 1] = sum(any(o["is_correct"] for o in r["outcomes"][:k]) for r in records)
        num_records = torch.tensor(len(records), dtype=torch.long, device=device)
        if ddp:
            dist.all_reduce(num_records, op=dist.ReduceOp.SUM)
            dist.all_reduce(passk, op=dist.ReduceOp.SUM)
        passk = passk / num_records.item() # normalize by the total number of records
        print_passk = [f"Pass@{k}: {passk[k - 1].item():.4f}" for k in range(1, args.device_batch_size + 1)]
        print0(f"Step {step} | {', '.join(print_passk)}")
        log_passk = {f"pass@{k}": passk[k - 1].item() for k in range(1, args.device_batch_size + 1)}
        wandb_run.log({
            "step": step,
            **log_passk,
        })

    # Forward/Backward on rollouts over multiple examples in the dataset
    rewards_list = []
    sequence_lengths = []
    # A4 H3.1: probability the model assigned to the stop token where it stopped, split by answer line / abort
    # [sum p_stop with answer line, count, sum p_stop without answer line (abort), count]
    stop_stats = torch.zeros(4, dtype=torch.float, device=device)
    for example_step in range(examples_per_rank):
        # Get one batch corresponding to one example in the training dataset
        sequences_all, inputs_all, targets_all, rewards_all, advantages_all, (stop_pos_all, marker_all) = next(batch_iterator)
        # Evaluate the loss and gradients
        model.train() # ensure the model is in train mode
        # We need one more loop because we can never exceed the device_batch_size
        assert inputs_all.size(0) % args.device_batch_size == 0
        num_passes = inputs_all.size(0) // args.device_batch_size
        for pass_idx in range(num_passes):
            # Pluck out the batch for this pass
            b0, b1 = pass_idx * args.device_batch_size, (pass_idx + 1) * args.device_batch_size
            inputs = inputs_all[b0:b1]
            targets = targets_all[b0:b1]
            rewards = rewards_all[b0:b1]
            advantages = advantages_all[b0:b1]
            # Calculate log probabilities. Note that the loss calculates NLL = -logp, so we negate
            logp = -model(inputs, targets, loss_reduction='none').view_as(inputs) # (B, T)
            if args.train_stop_token:
                sp, mk = stop_pos_all[b0:b1], marker_all[b0:b1]
                has = sp >= 0
                if has.any():
                    p_stop = logp.detach().float()[has.nonzero(as_tuple=True)[0], sp[has]].exp()
                    m = mk[has]
                    stop_stats += torch.stack([p_stop[m].sum(), m.sum().float(), p_stop[~m].sum(), (~m).sum().float()])
            # Calculate the PG objective. Note that ignore_index=-1 ensures that invalid tokens have loss 0.
            pg_obj = (logp * advantages.unsqueeze(-1)).sum()
            # normalize by the number of valid tokens, number of passes, and examples_per_rank
            num_valid = (targets >= 0).sum().clamp(min=1)
            pg_obj = pg_obj / (num_valid * num_passes * examples_per_rank)
            # Note, there is no need to add PPO ratio+clip because we are on policy
            # Finally, formulate the loss that we want to minimize (instead of objective we wish to maximize)
            loss = -pg_obj
            loss.backward()
            print0(f"Step {step}/{num_steps} | Example step {example_step} | Pass {pass_idx} | loss: {loss.item():.6f} | Average reward: {rewards.mean().item()}")
        # For logging
        rewards_list.append(rewards_all.mean().item())
        sequence_lengths.extend(len(seq) for seq in sequences_all)

    # Extra rollout stats (A4): accuracy (separate from reward once Part 4 changes it),
    # how many groups gave no signal (all samples got the same reward), formatting/truncation.
    step_rows = [row for group in rollout_stats for row in group]
    n = max(len(step_rows), 1)
    # Mean of each reward component (same keys on every rank for a given --reward)
    component_names = sorted(step_rows[0]["components"]) if step_rows else []
    extra = torch.tensor([
        sum(r["correct"] for r in step_rows) / n,
        sum(len({r["reward"] for r in g}) == 1 for g in rollout_stats) / max(len(rollout_stats), 1),
        sum(r["truncated"] for r in step_rows) / n,
        sum(not r["has_marker"] for r in step_rows) / n,
        sum(r["num_tool_calls"] for r in step_rows) / n,
        *[sum(r["components"][c] for r in step_rows) / n for c in component_names],
    ], dtype=torch.float, device=device)
    rollout_stats.clear()
    if ddp:
        dist.all_reduce(extra, op=dist.ReduceOp.AVG)
    extra_log = dict(zip(["train_accuracy", "frac_zero_signal_groups", "frac_truncated", "frac_no_answer", "tool_calls_per_sample",
                          *[f"reward_{c}" for c in component_names]], extra.tolist()))
    if args.train_stop_token:
        if ddp:
            dist.all_reduce(stop_stats, op=dist.ReduceOp.SUM)
        a, na, b, nb = stop_stats.tolist()
        extra_log["p_stop_after_answer"] = a / na if na else float("nan")  # P(stop) where it stopped after an answer line
        extra_log["p_stop_at_abort"] = b / nb if nb else float("nan")      # P(stop) where it stopped without one

    # A bunch of logging for how the rollouts went this step
    mean_reward = sum(rewards_list) / len(rewards_list)
    mean_sequence_length = sum(sequence_lengths) / len(sequence_lengths)
    if ddp: # aggregate across ranks
        mean_reward_tensor = torch.tensor(mean_reward, dtype=torch.float, device=device)
        mean_sequence_length_tensor = torch.tensor(mean_sequence_length, dtype=torch.float, device=device)
        dist.all_reduce(mean_reward_tensor, op=dist.ReduceOp.AVG)
        dist.all_reduce(mean_sequence_length_tensor, op=dist.ReduceOp.AVG)
        mean_reward = mean_reward_tensor.item()
        mean_sequence_length = mean_sequence_length_tensor.item()
    print0(f"Step {step}/{num_steps} | Average reward: {mean_reward} | Average sequence length: {mean_sequence_length:.2f}")
    wandb_run.log({
        "step": step,
        "reward": mean_reward,
        "sequence_length": mean_sequence_length,
        **extra_log,
    })

    # Update the model parameters
    lrm = get_lr_multiplier(step)
    for group in optimizer.param_groups:
        group["lr"] = group["initial_lr"] * lrm
    optimizer.step()
    model.zero_grad(set_to_none=True)
    wandb_run.log({
        "step": step,
        "lrm": lrm,
    })

    # Master process saves the model once in a while. Skip first step. Save last step.
    stopping = step == args.stop_step
    if master_process and ((step > 0 and step % args.save_every == 0) or step == num_steps - 1 or stopping):
        base_dir = get_base_dir()
        depth = model.config.n_layer
        output_dirname = args.output_tag or args.model_tag or f"d{depth}" # base the model tag on the depth of the base model
        checkpoint_dir = os.path.join(base_dir, "chatrl_checkpoints", output_dirname)
        model_config_kwargs = model.config.__dict__ # slightly naughty, abusing the simplicity of GPTConfig, TODO nicer
        save_checkpoint(
            checkpoint_dir,
            step,
            model.state_dict(),
            None, # note: we don't bother to save the optimizer state
            {
                "model_config": model_config_kwargs,
            }
        )
        print(f"✅ Saved model checkpoint to {checkpoint_dir}")
    if stopping: # every rank sees the same step, so all ranks leave the loop together
        print0(f"Stopping at --stop-step={step} (LR schedule of the full {num_steps}-step run)")
        break

for fh in (rollout_log, eval_log):
    if fh is not None:
        fh.close()
wandb_run.finish() # wandb run finish
compute_cleanup()
