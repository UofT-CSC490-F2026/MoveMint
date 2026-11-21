"""
Reward functions for GSM8K RL (A4 Parts 3 and 4).

Every reward function takes (conversation, response_text) and returns a dict of
named components. The scalar reward used for the advantage is the sum of the
components. chat_rl.py logs every component for every rollout, so new rewards
show up in the per-sample logs and in wandb without touching the training loop.

The "correct" reward is upstream nanochat's: 1 if the number after "####"
matches the reference, else 0. Part 4 rewards go in REWARDS below.

Part 4 shaped rewards (motivation and hypotheses in a4/part3/HYPOTHESES.md, H4.x):
  format    correct + FORMAT_W if the response ends in a parseable "#### <number>".
            Targets the "stopped without an answer" failure (aborts), which grew from 20% to 37%
            of wrong training rollouts (first vs last third) during the baseline run.
  process   correct + PROCESS_W * F1 between the model's calculator outputs and the
            reference's <<expr=result>> intermediate values (full PROCESS_W when correct).
            Partial credit gives gradient in groups where all 16 samples are wrong.
  combined  correct + format + process.
Correctness always dominates: the best wrong answer gets at most FORMAT_W + PROCESS_W < 1.
"""

import math
import re

from tasks.gsm8k import extract_answer

# Special tokens as they appear in decoded text (see nanochat/tokenizer.py).
PYTHON_START = "<|python_start|>"
OUTPUT_START = "<|output_start|>"
ANSWER_RE = re.compile(r"####")
TOOL_OUTPUT_RE = re.compile(r"<\|output_start\|>(.*?)<\|output_end\|>", re.S)

FORMAT_W = 0.1   # bonus for a parseable "#### <number>" answer
PROCESS_W = 0.2  # max bonus for matching the reference's intermediate values


def reference_answer(conversation):
    """The reference number after #### in the dataset's solution."""
    return extract_answer(conversation["messages"][-1]["content"][-1]["text"])


def parse_response(text):
    """Cheap features of one sampled response, used for logging and rewards."""
    pred = extract_answer(text)
    return {
        "pred": pred,
        "has_marker": bool(ANSWER_RE.search(text)),
        "num_tool_calls": text.count(PYTHON_START),
        "num_tool_outputs": text.count(OUTPUT_START),
    }


def reference_intermediates(conversation):
    """Results of the reference solution's <<expr=result>> calculator steps (python_output parts)."""
    parts = conversation["messages"][-1]["content"]
    return [p["text"] for p in parts if isinstance(p, dict) and p.get("type") == "python_output"]


def _canon(value):
    """'16.0', '16', '1,600' -> canonical number strings, so 16.0 matches 16. None if not a number."""
    try:
        v = float(str(value).replace(",", "").replace("$", "").strip())
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    v = round(v, 4)
    # Not f"{v:g}": that keeps 6 significant digits, so 2500000 and 2500000.5 would match.
    return str(int(v)) if v == int(v) else repr(v)


def reward_correct(conversation, text, parsed=None):
    """Upstream nanochat reward: exact match of the final number."""
    parsed = parsed or parse_response(text)
    ref = reference_answer(conversation)
    return {"correct": float(parsed["pred"] is not None and parsed["pred"] == ref)}


def reward_format(conversation, text, parsed=None):
    """correct + FORMAT_W for a parseable final answer. The marker must be in the last line,
    so text after the answer (rambling, a second answer) does not earn the bonus."""
    parsed = parsed or parse_response(text)
    out = reward_correct(conversation, text, parsed)
    last_line = text.strip().rsplit("\n", 1)[-1]
    out["format"] = FORMAT_W * float(parsed["pred"] is not None and "####" in last_line)
    return out


def process_f1(conversation, text):
    """F1 between the sets of (canonical) calculator outputs in the response and the reference's
    intermediate results. Precision penalises spamming the calculator with extra numbers."""
    ref = {c for c in map(_canon, reference_intermediates(conversation)) if c is not None}
    got = {c for c in map(_canon, TOOL_OUTPUT_RE.findall(text)) if c is not None}
    if not ref or not got:
        return 0.0
    hit = len(ref & got)
    if hit == 0:
        return 0.0
    precision, recall = hit / len(got), hit / len(ref)
    return 2 * precision * recall / (precision + recall)


def reward_process(conversation, text, parsed=None):
    """correct + PROCESS_W * F1 of intermediate values; full PROCESS_W when correct, so a correct
    answer by a different route than the reference is never paid less."""
    parsed = parsed or parse_response(text)
    out = reward_correct(conversation, text, parsed)
    out["process"] = PROCESS_W * (1.0 if out["correct"] else process_f1(conversation, text))
    return out


def reward_combined(conversation, text, parsed=None):
    parsed = parsed or parse_response(text)
    out = reward_format(conversation, text, parsed)
    out["process"] = reward_process(conversation, text, parsed)["process"]
    return out


# name -> function(conversation, text, parsed) -> {component: float}
REWARDS = {
    "correct": reward_correct,
    "format": reward_format,
    "process": reward_process,
    "combined": reward_combined,
}


def compute_reward(name, conversation, text):
    """Returns (scalar reward, components dict, parsed features)."""
    if name not in REWARDS:
        raise ValueError(f"Unknown reward {name!r}; choose from {sorted(REWARDS)}")
    parsed = parse_response(text)
    components = REWARDS[name](conversation, text, parsed)
    # Always record correctness, whatever the training reward is, so runs are comparable.
    if "correct" not in components:
        correct = reward_correct(conversation, text, parsed)["correct"]
    else:
        correct = components["correct"]
    return float(sum(components.values())), components, parsed, correct
