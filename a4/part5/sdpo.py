"""GSM8K peer-solution SDPO; run with the nanochat source on PYTHONPATH.

Full-vocabulary reverse KL on student-visited prefixes, with a stop-gradient
current-policy teacher conditioned on a successful peer. This is the simple
SDPO objective, not the paper's stabilized EMA/JSD configuration.
"""
import argparse
import copy
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import time


SFT_PRESETS = {
    "original": "a4-d20-sft-compare-s42-original",
    "openmath": "a4-d20-openmath1m-sft-s42-r2",
    "original-plus-openmath": "a4-d20-sft-compare-s42-original-plus-openmath1m",
    "original-plus-ultrachat": "a4-d20-sft-compare-s42-original-plus-ultrachat",
    "original-plus-openmath-plus-ultrachat": "a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat",
}


def validate_tag(tag):
    if not tag or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in tag):
        raise ValueError("Tags must contain only letters, digits, hyphens and underscores")
    return tag


def resolve_sft_tag(preset="original-plus-openmath", sft_tag=""):
    if not sft_tag and preset not in SFT_PRESETS:
        raise ValueError(f"Unknown SFT preset {preset!r}; choose {tuple(SFT_PRESETS)} or --sft-tag")
    return validate_tag(sft_tag or SFT_PRESETS[preset])


def resolve_checkpoint(sft_root, tag, step=-1):
    """Resolve once; never silently pick an incomplete or unfinished latest run."""
    validate_tag(tag)
    if step < -1:
        raise ValueError("SFT step must be -1 (completed run) or a nonnegative integer")
    root = Path(sft_root)
    directory = root / "chatsft_checkpoints" / tag
    if step < 0:
        status = json.loads((root / "status.json").read_text(encoding="utf-8"))
        if status.get("status") != "completed":
            raise ValueError("SFT is not completed; explicitly select --sft-step to use an intermediate checkpoint")
        step = status["final_step"]
    if not isinstance(step, int) or isinstance(step, bool) or step < 0:
        raise ValueError("SFT step must be a nonnegative integer")
    for name in (f"model_{step:06d}.pt", f"meta_{step:06d}.json"):
        if not (directory / name).is_file():
            raise FileNotFoundError(directory / name)
    for name in ("tokenizer.pkl", "token_bytes.pt"):
        if not (root / "tokenizer" / name).is_file():
            raise FileNotFoundError(root / "tokenizer" / name)
    return directory, step


@dataclass
class Attempt:
    prefix: list
    response: list
    mask: list
    reward: float
    teacher_prefix: object = None

    @property
    def valid_tokens(self):
        return sum(self.mask)


def teacher_prompt(tokenizer, question, peer_text, feedback="solution", style="cautious"):
    if feedback == "solution":
        if style == "positive":
            hint = "Correct solution:\n" + peer_text + "\n\nCorrectly solve the original question."
        elif style == "cautious":
            hint = ("A different attempt at this problem passed the final-answer checker. "
                    "Its reasoning may still contain errors. Use it to help solve the problem:\n"
                    f"<peer_solution>\n{peer_text}\n</peer_solution>")
        else:
            raise ValueError(style)
    elif feedback == "outcome":
        hint = "A previous attempt at this problem had an incorrect final answer. Solve it carefully."
    else:
        raise ValueError(feedback)
    # render_for_completion removes the final assistant message before priming
    # the completion; its contract requires this placeholder even with no answer.
    conversation = {"messages": [{"role": "user", "content": question + "\n\n" + hint},
                                 {"role": "assistant", "content": ""}]}
    return tokenizer.render_for_completion(conversation)


def assign_peers(attempts, tokenizer, question, context, feedback="solution",
                 include_successes=False, prompt_style="cautious"):
    """Use the shortest successful peer for failures; optionally self-condition successes.

    Never truncate the failed trajectory or the peer's final answer to fit context.
    Ground-truth solutions are never included in the teacher prompt.
    """
    peers = sorted((a for a in attempts if a.reward == 1 and a.response),
                   key=lambda a: len(a.response))
    prefix = None
    if peers:
        prefix = teacher_prompt(tokenizer, question, tokenizer.decode(peers[0].response), feedback, prompt_style)
    counts = {"no_peer": 0, "over_context": 0, "eligible": 0}
    for attempt in attempts:
        attempt.teacher_prefix = None
        if not attempt.valid_tokens:
            continue
        if attempt.reward == 1:
            if not include_successes:
                continue
            selected_prefix = teacher_prompt(tokenizer, question, tokenizer.decode(attempt.response),
                                             "solution", prompt_style)
        else:
            selected_prefix = prefix
        if selected_prefix is None:
            counts["no_peer"] += 1
        elif len(selected_prefix) + len(attempt.response) > context:
            counts["over_context"] += 1
        else:
            attempt.teacher_prefix = selected_prefix
            counts["eligible"] += 1
    return counts


def response_logits(model, prefix, response, device):
    """Align response token j with position len(prefix)-1+j in causal logits."""
    import torch
    ids = torch.tensor([prefix + response[:-1]], dtype=torch.long, device=device)
    return model(ids)[0, len(prefix) - 1:len(prefix) - 1 + len(response)]


def reverse_kl_sum(student_logits, teacher_logits, mask):
    """Exact vocabulary sum. Teacher is detached even if caller forgets no_grad."""
    import torch
    logp = torch.log_softmax(student_logits.float(), dim=-1)
    logq = torch.log_softmax(teacher_logits.detach().float(), dim=-1)
    per_token = (logp.exp() * (logp - logq)).sum(dim=-1)
    return (per_token * mask).sum()


def question_offsets(examples_per_step, rank, world_size):
    """Shard complete question/peer groups, preserving global order and seeds."""
    if world_size < 1 or not 0 <= rank < world_size or examples_per_step % world_size:
        raise ValueError("examples_per_step must be divisible by world_size, with a valid rank")
    return range(rank, examples_per_step, world_size)


def training_command(python, script, worker_args, gpus):
    launcher = [python]
    if gpus > 1:
        # Stop torchrun's argparse from treating our --run as --run-path.
        launcher += ["-m", "torch.distributed.run", "--standalone", f"--nproc-per-node={gpus}", "--"]
    return [*launcher, script, *worker_args]


def sum_across_ranks(values, device, world_size):
    import torch
    result = torch.tensor(values, dtype=torch.float64, device=device)
    if world_size > 1:
        torch.distributed.all_reduce(result, op=torch.distributed.ReduceOp.SUM)
    return result.tolist()


def prepare_gradients(model, world_size, active):
    """All ranks must enter nanochat's collective optimizer, including idle ranks.

    The optimizer averages gradients internally. Losses are therefore multiplied
    by world_size before backward to recover the globally token-normalized sum.
    """
    import torch
    device = next(model.parameters()).device
    global_active = sum_across_ranks([int(active)], device, world_size)[0] > 0
    if global_active:
        for parameter in model.parameters():
            if parameter.requires_grad and parameter.grad is None:
                parameter.grad = torch.zeros_like(parameter)
    return global_active


def clip_global_gradients(model, max_norm, world_size):
    """Clip the globally averaged gradient, never a different norm on each rank."""
    import torch
    if max_norm <= 0:
        return None
    parameters = [p for p in model.parameters() if p.grad is not None]
    if world_size > 1:
        # The native optimizer averages again, which leaves identical global
        # gradients unchanged. This costs an extra reduction but is exact.
        for parameter in parameters:
            torch.distributed.all_reduce(parameter.grad, op=torch.distributed.ReduceOp.SUM)
            parameter.grad.div_(world_size)
    return torch.nn.utils.clip_grad_norm_(parameters, max_norm, error_if_nonfinite=True).item()


def update_ema(teacher, student, decay):
    import torch
    with torch.no_grad():
        for target, source in zip(teacher.parameters(), student.parameters()):
            target.lerp_(source.detach(), 1 - decay)


def configure_learning_rates(optimizer, model, fraction, auxiliary_multiplier):
    names = {id(p): name for name, p in model.named_parameters()}
    def auxiliary(name):
        return name in {"resid_lambdas", "x0_lambdas", "smear_lambda", "backout_lambda"} or name.startswith("smear_gate.")
    summary = []
    for group in optimizer.param_groups:
        labels = [names[id(p)] for p in group["params"]]
        flags = [auxiliary(name) for name in labels]
        if any(flags) and not all(flags):
            raise ValueError("Cannot scale a mixed auxiliary/non-auxiliary optimizer group")
        multiplier = auxiliary_multiplier if any(flags) else 1.0
        group["initial_lr"] = group["lr"] * fraction * multiplier
        summary.append({"parameters": labels, "initial_lr": group["initial_lr"]})
    return summary


def data_indices(length, holdout):
    if not 0 <= holdout < length:
        raise ValueError("Train holdout must leave at least one training question")
    return list(range(length - holdout)), list(range(length - holdout, length))


def pilot_options(max_steps=15):
    """A pure-SDPO 2x2 study; no variant can enable an RL loss."""
    if max_steps < 5 or max_steps > 20:
        raise ValueError("Short pilots must use 5–20 steps")
    common = ["--max-steps", str(max_steps), "--schedule-steps", "467",
              "--examples-per-step", "16", "--num-samples", "16", "--device-batch-size", "8",
              "--max-new-tokens", "256", "--init-lr-frac", "0.005",
              "--auxiliary-lr-multiplier", "0.1", "--max-grad-norm", "1",
              "--prompt-style", "positive", "--eval-split", "train-holdout", "--train-holdout", "64",
              "--eval-examples", "64", "--eval-every", "5", "--save-every", str(max_steps),
              "--early-stop-drop", "0.125", "--sdpo-weight", "1", "--rl-weight", "0"]
    variants = {}
    for name, ema, successes in (("conservative", 0, False), ("ema", .95, False),
                                  ("successes", 0, True), ("ema-successes", .95, True)):
        options = common + ["--teacher-ema-decay", str(ema)]
        if successes:
            options += ["--distill-successes"]
        variants[name] = options
    return variants


def verify_replicas(model, device, world_size):
    """Smoke-test exact agreement of deterministic parameter samples on all GPUs."""
    import torch
    if world_size == 1:
        return
    values = torch.cat([p.detach().reshape(-1)[::max(1, p.numel() // 16)][:16].float()
                        for p in model.parameters()])
    reference = values.clone()
    torch.distributed.broadcast(reference, src=0)
    mismatches = sum_across_ranks([int(not torch.equal(values, reference))], device, world_size)[0]
    if mismatches:
        raise RuntimeError("Model replicas disagree after distributed optimizer updates")


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sft-root", required=True)
    p.add_argument("--sft-tag", required=True)
    p.add_argument("--sft-step", type=int, required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--run", required=True)
    p.add_argument("--project", default="nanochat-a4")
    p.add_argument("--wandb", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--device-type", default="cuda")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--num-epochs", type=int, default=1)
    p.add_argument("--max-steps", type=int, default=-1)
    p.add_argument("--schedule-steps", type=int, default=-1, help="LR horizon independent of a short pilot's step cap")
    p.add_argument("--examples-per-step", type=int, default=16)
    p.add_argument("--num-samples", type=int, default=16)
    p.add_argument("--device-batch-size", type=int, default=8, help="Generation batch; training microbatch is one")
    p.add_argument("--max-new-tokens", type=int, default=256)
    p.add_argument("--temperature", type=float, default=1.0)
    p.add_argument("--top-k", type=int, default=0, help="0 samples from the full policy")
    p.add_argument("--feedback", choices=("solution", "outcome"), default="solution")
    p.add_argument("--prompt-style", choices=("cautious", "positive"), default="cautious")
    p.add_argument("--distill-successes", action="store_true")
    p.add_argument("--teacher-ema-decay", type=float, default=0.0, help="0 uses current policy; e.g. .95 enables EMA")
    p.add_argument("--sdpo-weight", type=float, default=1.0)
    p.add_argument("--rl-weight", type=float, default=0.0)
    p.add_argument("--embedding-lr", type=float, default=0.2)
    p.add_argument("--unembedding-lr", type=float, default=0.004)
    p.add_argument("--matrix-lr", type=float, default=0.02)
    p.add_argument("--weight-decay", type=float, default=0.0)
    p.add_argument("--init-lr-frac", type=float, default=0.05)
    p.add_argument("--auxiliary-lr-multiplier", type=float, default=1.0)
    p.add_argument("--max-grad-norm", type=float, default=0.0)
    p.add_argument("--eval-every", type=int, default=60)
    p.add_argument("--eval-examples", type=int, default=128)
    p.add_argument("--eval-split", choices=("test", "train-holdout"), default="test")
    p.add_argument("--train-holdout", type=int, default=0)
    p.add_argument("--early-stop-drop", type=float, default=-1.0, help="Absolute accuracy drop from initial held-out score")
    p.add_argument("--save-every", type=int, default=60)
    p.add_argument("--log-attempts", type=int, default=2, help="Examples of attempts recorded per step")
    p.add_argument("--require-update", action="store_true", help="Fail smoke tests that never exercise backward/update")
    return p


def validate_args(args):
    for name in ("num_epochs", "examples_per_step", "num_samples", "device_batch_size",
                 "max_new_tokens", "eval_every", "eval_examples", "save_every"):
        if getattr(args, name) < 1:
            raise ValueError(f"{name} must be positive")
    if args.max_steps != -1 and args.max_steps < 1:
        raise ValueError("max_steps must be -1 or positive")
    if args.schedule_steps != -1 and args.schedule_steps < 1:
        raise ValueError("schedule_steps must be -1 or positive")
    if not 0 <= args.teacher_ema_decay < 1:
        raise ValueError("teacher_ema_decay must be in [0,1)")
    if args.train_holdout < 0 or (args.eval_split == "train-holdout" and args.train_holdout < args.eval_examples):
        raise ValueError("Train-holdout evaluation needs at least eval_examples excluded training questions")
    if not math.isfinite(args.early_stop_drop) or (args.early_stop_drop != -1 and not 0 < args.early_stop_drop <= 1):
        raise ValueError("early_stop_drop must be -1 or in (0,1]")
    if args.sdpo_weight < 0 or args.rl_weight < 0 or args.sdpo_weight + args.rl_weight <= 0:
        raise ValueError("Loss weights must be nonnegative with at least one positive")
    if args.temperature <= 0 or args.top_k < 0 or args.log_attempts < 0:
        raise ValueError("Invalid sampling/logging settings")
    for name in ("temperature", "sdpo_weight", "rl_weight", "embedding_lr", "unembedding_lr",
                 "matrix_lr", "weight_decay", "init_lr_frac", "auxiliary_lr_multiplier", "max_grad_norm"):
        if not math.isfinite(getattr(args, name)) or getattr(args, name) < 0:
            raise ValueError(f"Invalid {name}")
    validate_tag(args.run)
    validate_tag(args.sft_tag)
    if args.sft_step < -1:
        raise ValueError("sft_step must be -1 or nonnegative")


def main(argv=None):
    args = parser().parse_args(argv)
    validate_args(args)
    requested_world_size = int(os.environ.get("WORLD_SIZE", "1"))
    if requested_world_size > 1 and args.device_type != "cuda":
        raise ValueError("Multi-process training requires CUDA/NCCL")
    question_offsets(args.examples_per_step, 0, requested_world_size)
    checkpoint, resolved_step = resolve_checkpoint(args.sft_root, args.sft_tag, args.sft_step)
    output = Path(args.output)
    sft_root = Path(args.sft_root).resolve()
    if output.resolve().is_relative_to(sft_root) or sft_root.is_relative_to(output.resolve()):
        raise ValueError("SDPO output and SFT input directories must not overlap")
    output.mkdir(parents=True, exist_ok=True)
    if (output / "metrics.jsonl").exists():
        raise FileExistsError("Refusing to overwrite an existing training run")
    # Set this before importing nanochat; always load the selected SFT tokenizer.
    os.environ["NANOCHAT_BASE_DIR"] = str(Path(args.sft_root).resolve())
    import torch
    from nanochat.common import compute_init, compute_cleanup
    from nanochat.checkpoint_manager import build_model, save_checkpoint
    from nanochat.engine import Engine
    from tasks.gsm8k import GSM8K
    _, rank, _, world_size, device = compute_init(args.device_type, seed=args.seed)
    master = rank == 0
    import torch.distributed as dist
    if world_size != requested_world_size:
        raise RuntimeError("Distributed initialization did not match WORLD_SIZE")
    offsets = question_offsets(args.examples_per_step, rank, world_size)
    model, tokenizer, _ = build_model(str(checkpoint), resolved_step, device, phase="eval")
    teacher_model = model
    if args.teacher_ema_decay > 0:
        teacher_model = copy.deepcopy(model).eval().requires_grad_(False)
    engine = Engine(model, tokenizer)
    optimizer = model.setup_optimizer(embedding_lr=args.embedding_lr, unembedding_lr=args.unembedding_lr,
                                      matrix_lr=args.matrix_lr, weight_decay=args.weight_decay)
    learning_rates = configure_learning_rates(optimizer, model, args.init_lr_frac, args.auxiliary_lr_multiplier)
    train = GSM8K(subset="main", split="train")
    train_indices, heldout_indices = data_indices(len(train), args.train_holdout)
    test = GSM8K(subset="main", split="test") if args.eval_split == "test" else train
    eval_indices = list(range(min(args.eval_examples, len(test)))) if args.eval_split == "test" else heldout_indices[:args.eval_examples]
    steps = (len(train_indices) // args.examples_per_step) * args.num_epochs
    if args.max_steps > 0:
        steps = min(steps, args.max_steps)
    if steps < 1:
        raise ValueError("Training set is smaller than examples_per_step")
    schedule_steps = args.schedule_steps if args.schedule_steps > 0 else steps
    if schedule_steps < steps:
        raise ValueError("LR schedule horizon cannot be shorter than the requested run")
    config = dict(vars(args), resolved_sft_step=resolved_step, steps=steps,
                  objective="full-vocabulary reverse KL; stop-gradient teacher",
                  training_microbatch=1, teacher_regularization="EMA" if args.teacher_ema_decay else "none", world_size=world_size,
                  learning_rates=learning_rates, resolved_schedule_steps=schedule_steps,
                  evaluation_indices=eval_indices, excluded_training_indices=heldout_indices,
                  questions_per_rank=args.examples_per_step // world_size)
    if master:
        (output / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    run = None
    if args.wandb and master:
        import wandb
        run = wandb.init(project=args.project, name=args.run, config=config, dir=str(output))
        (output / "wandb.json").write_text(json.dumps({"id": run.id, "url": run.url}), encoding="utf-8")
    started = time.monotonic()
    generated_total = 0
    updates = 0
    final_step = 0
    early_stopped = False

    def log(record):
        if not master:
            return
        with (output / "metrics.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")
        print(json.dumps(record), flush=True)
        if run:
            run.log(record, step=record["step"])

    def sample(conversation, count, seed, greedy=False):
        prefix = tokenizer.render_for_completion(conversation)
        budget = min(args.max_new_tokens, model.config.sequence_len - len(prefix))
        if budget <= 0:
            raise ValueError("Question exceeds the model context")
        attempts = []
        for offset in range(0, count, args.device_batch_size):
            sequences, masks = engine.generate_batch(
                prefix, num_samples=min(args.device_batch_size, count - offset), max_tokens=budget,
                temperature=0.0 if greedy else args.temperature, top_k=args.top_k or None, seed=seed + offset)
            for sequence, mask in zip(sequences, masks):
                response = sequence[len(prefix):]
                attempts.append(Attempt(prefix, response, mask[len(prefix):],
                                        (test if greedy else train).evaluate(conversation, tokenizer.decode(response))))
        return attempts

    def evaluate(step):
        model.eval()
        records = []
        with torch.no_grad():
            for index in eval_indices[rank::world_size]:
                attempt = sample(test[index], 1, args.seed + index, greedy=True)[0]
                records.append({"index": index, "correct": attempt.reward,
                                "response": tokenizer.decode(attempt.response)})
        if world_size > 1:
            gathered = [None] * world_size
            dist.all_gather_object(gathered, records)
            records = sorted((record for group in gathered for record in group), key=lambda r: r["index"])
        accuracy = sum(r["correct"] for r in records) / len(records)
        if master:
            stem = "gsm8k" if args.eval_split == "test" else "gsm8k_train_holdout"
            (output / f"{stem}_{step:06d}.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
            log({"step": step, "eval/greedy_accuracy": accuracy})
        return accuracy

    def save(step):
        directory = output / "chatrl_checkpoints" / args.run
        save_checkpoint(str(directory), step, model.state_dict(), optimizer.state_dict(),
                        {"model_config": model.config.__dict__, "user_config": config,
                         "updates": updates, "generated_tokens": generated_total}, rank=rank)
        if master and teacher_model is not model:
            torch.save(teacher_model.state_dict(), directory / f"teacher_{step:06d}.pt")
        if world_size > 1:
            dist.barrier()  # every optimizer shard must be closed before the volume commit
        if master and os.environ.get("A4_MODAL_COMMIT") == "1":
            import modal
            modal.Volume.from_name("nanochat-vol").commit()

    try:
        initial_accuracy = evaluate(0)
        for step in range(steps):
            model.eval()
            groups = []
            counts = {"no_peer": 0, "over_context": 0, "eligible": 0}
            for offset in offsets:
                index = train_indices[(step * args.examples_per_step + offset) % len(train_indices)]
                conversation = train[index]
                attempts = sample(conversation, args.num_samples,
                                  args.seed + step * args.examples_per_step * args.num_samples + offset * args.num_samples)
                stats = assign_peers(attempts, tokenizer, conversation["messages"][0]["content"],
                                     model.config.sequence_len, args.feedback, args.distill_successes, args.prompt_style)
                for key, value in stats.items():
                    counts[key] += value
                groups.append(attempts)
            # All rollouts precede this update. Teacher uses exactly the same policy
            # parameters and no_grad; gradients accumulate without any intermediate step.
            flat = [a for group in groups for a in group]
            totals = sum_across_ranks([
                sum(a.valid_tokens for a in flat if a.teacher_prefix is not None),
                sum(a.valid_tokens for a in flat), sum(len(a.response) for a in flat),
                sum(a.reward for a in flat), len(flat),
                sum(any(a.reward == 1 for a in g) for g in groups), len(groups),
                counts["eligible"], counts["no_peer"], counts["over_context"]], device, world_size)
            sdpo_tokens, rl_tokens, generated = (int(value) for value in totals[:3])
            generated_total += generated
            optimizer.zero_grad(set_to_none=True)
            kl_total = 0.0
            rl_total = 0.0
            active = False
            for group in groups:
                mean_reward = sum(a.reward for a in group) / len(group)
                for attempt in group:
                    use_sdpo = args.sdpo_weight > 0 and attempt.teacher_prefix is not None
                    advantage = attempt.reward - mean_reward
                    use_rl = args.rl_weight > 0 and advantage != 0 and attempt.valid_tokens > 0
                    if not use_sdpo and not use_rl:
                        continue
                    mask = torch.tensor(attempt.mask, dtype=torch.float32, device=device)
                    teacher = None
                    if use_sdpo:
                        with torch.no_grad():
                            teacher = response_logits(teacher_model, attempt.teacher_prefix, attempt.response, device).detach()
                    student = response_logits(model, attempt.prefix, attempt.response, device)
                    loss = student.sum() * 0
                    if use_sdpo:
                        kl = reverse_kl_sum(student, teacher, mask)
                        kl_total += kl.detach().item()
                        loss = loss + world_size * args.sdpo_weight * kl / sdpo_tokens
                    if use_rl:
                        targets = torch.tensor(attempt.response, dtype=torch.long, device=device)
                        logp = torch.log_softmax(student.float(), dim=-1).gather(-1, targets[:, None]).squeeze(-1)
                        rl_loss = -(logp * mask).sum() * advantage
                        rl_total += rl_loss.detach().item()
                        loss = loss + world_size * args.rl_weight * rl_loss / max(rl_tokens, 1)
                    if not torch.isfinite(loss).item():
                        raise FloatingPointError(f"Non-finite loss at rollout step {step + 1}")
                    loss.backward()
                    active = True
                    del student, teacher, loss
            lrm = 1 - step / schedule_steps
            for group in optimizer.param_groups:
                group["lr"] = group["initial_lr"] * lrm
            active = prepare_gradients(model, world_size, active)
            gradient_norm = None
            if active:
                gradient_norm = clip_global_gradients(model, args.max_grad_norm, world_size)
                optimizer.step()
                updates += 1
                if args.teacher_ema_decay > 0:
                    update_ema(teacher_model, model, args.teacher_ema_decay)
            optimizer.zero_grad(set_to_none=True)
            kl_total, rl_total = sum_across_ranks([kl_total, rl_total], device, world_size)
            log({"step": step + 1, "train/reward": totals[3] / totals[4],
                 "train/correctness": totals[3] / totals[4],
                 "train/reverse_kl": kl_total / max(sdpo_tokens, 1),
                 "train/rl_loss": rl_total / max(rl_tokens, 1),
                 "train/peer_group_fraction": totals[5] / totals[6],
                 "train/eligible_fraction": totals[7] / totals[4],
                 "train/no_peer": int(totals[8]), "train/over_context": int(totals[9]),
                 "train/sdpo_tokens": sdpo_tokens, "train/generated_tokens": generated_total,
                 "train/updates": updates, "train/skipped_update": int(not active),
                 "train/world_size": world_size,
                 **({"train/gradient_norm": gradient_norm} if gradient_norm is not None else {}),
                 "train/lr_multiplier": lrm, "train/seconds": time.monotonic() - started})
            # Keep per-rank traces to avoid concurrent appends to one shared file.
            trace = "attempts.jsonl" if world_size == 1 else f"attempts_rank{rank}.jsonl"
            with (output / trace).open("a", encoding="utf-8") as stream:
                for attempt in flat[:args.log_attempts]:
                    stream.write(json.dumps({"step": step + 1, "question": tokenizer.decode(attempt.prefix),
                                             "response": tokenizer.decode(attempt.response), "reward": attempt.reward,
                                             "teacher_prompt": tokenizer.decode(attempt.teacher_prefix)
                                             if attempt.teacher_prefix is not None else None}) + "\n")
            if (step + 1) % args.save_every == 0 or step + 1 == steps:
                save(step + 1)
            if (step + 1) % args.eval_every == 0 or step + 1 == steps:
                accuracy = evaluate(step + 1)
                if args.early_stop_drop > 0 and initial_accuracy - accuracy >= args.early_stop_drop:
                    if (step + 1) % args.save_every != 0 and step + 1 != steps:
                        save(step + 1)
                    early_stopped = True
            final_step = step + 1
            if early_stopped:
                break
        if args.require_update:
            verify_replicas(model, device, world_size)
        if master:
            (output / "result.json").write_text(json.dumps({"final_step": final_step, "updates": updates,
                                                           "initial_accuracy": initial_accuracy,
                                                           "final_accuracy": accuracy,
                                                           "early_stopped": early_stopped,
                                                           "world_size": world_size,
                                                           "generated_tokens": generated_total}), encoding="utf-8")
        if args.require_update and updates == 0:
            raise RuntimeError("No optimizer update was exercised: inspect peer coverage/context skips before full training")
    finally:
        if run:
            run.finish()
        compute_cleanup()


if __name__ == "__main__":
    main()
