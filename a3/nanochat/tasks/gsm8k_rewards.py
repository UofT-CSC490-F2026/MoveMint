"""
Reward functions for GSM8K RL (A4 Parts 3 and 4).

Every reward function takes (conversation, response_text) and returns a dict of
named components. The scalar reward used for the advantage is the sum of the
components. chat_rl.py logs every component for every rollout, so new rewards
show up in the per-sample logs and in wandb without touching the training loop.

The "correct" reward is upstream nanochat's: 1 if the number after "####"
matches the reference, else 0. Part 4 rewards go in REWARDS below.
"""

import re

from tasks.gsm8k import extract_answer

# Special tokens as they appear in decoded text (see nanochat/tokenizer.py).
PYTHON_START = "<|python_start|>"
OUTPUT_START = "<|output_start|>"
ANSWER_RE = re.compile(r"####")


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


def reward_correct(conversation, text, parsed=None):
    """Upstream nanochat reward: exact match of the final number."""
    parsed = parsed or parse_response(text)
    ref = reference_answer(conversation)
    return {"correct": float(parsed["pred"] is not None and parsed["pred"] == ref)}


# name -> function(conversation, text, parsed) -> {component: float}
REWARDS = {
    "correct": reward_correct,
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
