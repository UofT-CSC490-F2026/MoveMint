"""
Needle-in-a-haystack recall eval for pretrained base checkpoints.

Each trial plants a fact ("The secret code for Alice is 4821."), follows it with
`distance` tokens of validation text, then asks the model to complete the fact.
Base models cannot follow instructions, so this is a completion test.

Every model sees identical trials, so scores can be compared pair by pair. Each
trial also has a control prompt with a different code in the fact: the code being
scored appears nowhere in it, so its score shows how much the model is guessing.

--distractors adds that many facts about other people between the needle and the
question, in the same format. A single needle is an easy copy task, so distractors
make the model find the right fact and leave room for variants to differ. Distances
too short to hold the distractors are skipped with a message.

Reported per distance:
    exact          whole code predicted correctly (greedy)
    first_token    first token of the code predicted correctly
    control_exact  exact score on the control prompts
    lift           mean log-probability of the code, needle minus control. Above
                   zero means the needle helped, even when exact recall is near zero

Short-window layers reach 512 tokens and long layers 2,048 at sequence_len=2048,
so distances past 512 are direct attention for the long layers only. Distances
stay under sequence_len because no layer attends further than that.

Example:
    python -m scripts.needle_eval --model-tag rnope-d12-s42
"""
import argparse
import csv
import math
import os
import random

import torch
import wandb

from nanochat.checkpoint_manager import load_model
from nanochat.common import compute_init, compute_cleanup, print0, get_base_dir, autodetect_device_type, DummyWandb
from nanochat.dataset import parquets_iter_batched

NAMES = [
    "Alice", "Bruno", "Carla", "Dmitri", "Elena", "Farid", "Grace", "Hiro", "Ingrid", "Jamal",
    "Keiko", "Lars", "Maya", "Nikhil", "Olga", "Pablo", "Quinn", "Rosa", "Samir", "Tara",
]
DEFAULT_DISTANCES = "20,100,400,800,1200,1900"
FILLER_TOKENS = 200_000


def fact_text(name, code):
    return f"The secret code for {name} is {code}."


def build_haystack(tokenizer, filler, distance, others, rng):
    """`distance` tokens of filler with a fact about each of the other people at random positions."""
    facts = [tokenizer.encode(f"\n\n{fact_text(name, code)}\n\n") for name, code in others]
    plain = distance - sum(map(len, facts))
    if plain < 0:
        raise ValueError(f"distance {distance} is too short for {len(others)} distractors")
    start = rng.randrange(len(filler) - plain + 1)
    text = filler[start:start + plain]
    cuts = sorted(rng.randrange(plain + 1) for _ in facts)
    haystack, previous = [], 0
    for cut, fact in zip(cuts, facts):
        haystack += text[previous:cut] + fact
        previous = cut
    return haystack + text[previous:]


def build_trial(tokenizer, filler, bos, distance, rng, distractors=0):
    """One needle prompt, its control prompt and the code tokens to score. The haystack is shared."""
    name, *other_names = rng.sample(NAMES, distractors + 1)
    code, decoy, *other_codes = rng.sample(range(1000, 10000), distractors + 2)
    haystack = build_haystack(tokenizer, filler, distance, list(zip(other_names, other_codes)), rng)
    query = tokenizer.encode(f"\n\nThe secret code for {name} is")
    return {
        "needle": [bos] + tokenizer.encode(fact_text(name, code) + "\n\n") + haystack + query,
        "control": [bos] + tokenizer.encode(fact_text(name, decoy) + "\n\n") + haystack + query,
        "gold": tokenizer.encode(f" {code}"),
    }


@torch.inference_mode()
def score_prompts(model, prompts, golds, pad_id=0):
    """
    Score code tokens by teacher forcing. Every token matching the argmax is the same as
    greedy generation producing the code. Attention is causal, so right padding cannot
    change the logits of the positions read here.
    """
    device = model.get_device()
    seqs = [prompt + gold for prompt, gold in zip(prompts, golds)]
    idx = torch.full((len(seqs), max(map(len, seqs))), pad_id, dtype=torch.long, device=device)
    for i, seq in enumerate(seqs):
        idx[i, :len(seq)] = torch.tensor(seq, dtype=torch.long, device=device)
    logits = model(idx)
    scores = []
    for i, (prompt, gold) in enumerate(zip(prompts, golds)):
        start = len(prompt) - 1  # logits at t predict the token at t + 1
        log_probs = torch.log_softmax(logits[i, start:start + len(gold)], dim=-1)
        targets = torch.tensor(gold, dtype=torch.long, device=device)
        correct = log_probs.argmax(dim=-1) == targets
        scores.append({
            "exact": bool(correct.all()),
            "first_token": bool(correct[0]),
            "log_prob": log_probs.gather(1, targets[:, None]).sum().item(),
        })
    return scores


def wilson_interval(successes, trials, z=1.96):
    """95% interval for a proportion, which stays sensible near 0 and 1."""
    p = successes / trials
    denom = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denom
    margin = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / denom
    return max(0.0, centre - margin), min(1.0, centre + margin)


def summarize(distance, needle, control):
    trials = len(needle)
    hits = sum(s["exact"] for s in needle)
    low, high = wilson_interval(hits, trials)
    gaps = [n["log_prob"] - c["log_prob"] for n, c in zip(needle, control)]
    lift = sum(gaps) / trials
    variance = sum((g - lift) ** 2 for g in gaps) / max(trials - 1, 1)
    return {
        "distance": distance,
        "trials": trials,
        "exact": hits / trials,
        "exact_low": low,
        "exact_high": high,
        "first_token": sum(s["first_token"] for s in needle) / trials,
        "control_exact": sum(s["exact"] for s in control) / trials,
        "lift": lift,
        "lift_se": math.sqrt(variance / trials),
    }


def evaluate(model, tokenizer, filler, distances, num_trials, batch_size, seed, distractors=0):
    bos = tokenizer.get_bos_token_id()
    results = []
    for distance in distances:
        rng = random.Random(f"{seed}-{distance}-{distractors}")  # the trials never depend on the model
        try:
            trials = [build_trial(tokenizer, filler, bos, distance, rng, distractors) for _ in range(num_trials)]
        except ValueError as e:
            print0(f"d={distance:>5} | skipped: {e}")
            continue
        longest = max(max(len(t["needle"]), len(t["control"])) + len(t["gold"]) for t in trials)
        limit = model.config.sequence_len
        assert longest <= limit, f"distance {distance} gives {longest} tokens, past sequence_len {limit}"
        scored = {"needle": [], "control": []}
        for arm, arm_scores in scored.items():
            for i in range(0, num_trials, batch_size):
                batch = trials[i:i + batch_size]
                arm_scores += score_prompts(model, [t[arm] for t in batch], [t["gold"] for t in batch])
        results.append(summarize(distance, scored["needle"], scored["control"]))
        row = results[-1]
        print0(f"d={distance:>5} | exact {row['exact']:.3f} [{row['exact_low']:.3f}, {row['exact_high']:.3f}] | "
               f"first {row['first_token']:.3f} | control {row['control_exact']:.3f} | lift {row['lift']:+.2f} ± {row['lift_se']:.2f}")
    return results


def load_filler(tokenizer):
    """Validation tokens to cut haystacks from, without any text that could look like a needle."""
    separator = tokenizer.encode("\n\n")
    filler = []
    for texts in parquets_iter_batched("val"):
        kept = [text for text in texts if "secret code" not in text.lower()]
        for ids in tokenizer.encode(kept):
            filler += ids + separator
        if len(filler) >= FILLER_TOKENS:
            return filler[:FILLER_TOKENS]
    return filler


def main():
    parser = argparse.ArgumentParser(description="Needle-in-a-haystack recall eval for a base checkpoint")
    parser.add_argument("--model-tag", type=str, required=True, help="checkpoint directory name")
    parser.add_argument("--step", type=int, default=None, help="model step to load (default = last)")
    parser.add_argument("--distances", type=str, default=DEFAULT_DISTANCES, help="comma-separated tokens between needle and question")
    parser.add_argument("--num-trials", type=int, default=200, help="trials per distance")
    parser.add_argument("--distractors", type=int, default=0, help=f"facts about other people in the haystack (max {len(NAMES) - 1})")
    parser.add_argument("--batch-size", type=int, default=16, help="prompts per forward pass (reduce if you OOM)")
    parser.add_argument("--seed", type=int, default=0, help="trial seed; keep it fixed so every model gets the same trials")
    parser.add_argument("--device-type", type=str, default="", help="cuda|cpu|mps (empty = autodetect)")
    parser.add_argument("--run", type=str, default="dummy", help="wandb run name ('dummy' disables wandb logging)")
    parser.add_argument("--wandb-group", type=str, default=None, help="wandb group, e.g. the variant name")
    args = parser.parse_args()

    device_type = autodetect_device_type() if args.device_type == "" else args.device_type
    compute_init(device_type)
    device = torch.device(device_type)
    model, tokenizer, meta = load_model("base", device, phase="eval", model_tag=args.model_tag, step=args.step)
    print0(f"Needle eval: {args.model_tag} at step {meta['step']}, {args.num_trials} trials per distance, {args.distractors} distractors")

    distances = [int(d) for d in args.distances.split(",")]
    filler = load_filler(tokenizer)
    results = evaluate(model, tokenizer, filler, distances, args.num_trials, args.batch_size, args.seed, args.distractors)
    if not results:
        raise SystemExit(f"every distance in {args.distances} is too short for {args.distractors} distractors")

    output_path = os.path.join(get_base_dir(), "needle_eval", f"{args.model_tag}_{meta['step']:06d}_k{args.distractors}.csv")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print0(f"Results written to: {output_path}")

    wandb_run = DummyWandb() if args.run == "dummy" else wandb.init(project="nanochat", name=args.run, group=args.wandb_group, job_type="eval", config=vars(args))
    log_data = {"step": meta["step"]}
    for row in results:
        log_data[f"needle/exact_d{row['distance']}"] = row["exact"]
        log_data[f"needle/lift_d{row['distance']}"] = row["lift"]
    wandb_run.log(log_data)
    wandb_run.finish()
    compute_cleanup()


if __name__ == "__main__":
    main()
