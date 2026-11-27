"""
Test the needle-in-a-haystack eval. Example run:

python -m pytest tests/test_needle_eval.py -v
"""

import random

import pytest
import torch

from nanochat.gpt import GPT, GPTConfig
from scripts.needle_eval import build_haystack, build_trial, evaluate, fact_text, score_prompts, summarize, wilson_interval

BOS = 1
FILLER = [2 + i % 100 for i in range(400)]  # stays inside the test model's 128-token vocab


class FakeTokenizer:
    def encode(self, text):
        return [2 + ord(c) % 100 for c in text]

    def get_bos_token_id(self):
        return BOS


def build_model():
    config = GPTConfig(sequence_len=256, vocab_size=128, n_layer=2, n_head=2, n_kv_head=2, n_embd=32)
    torch.manual_seed(0)
    model = GPT(config)
    model.init_weights()
    torch.nn.init.normal_(model.lm_head.weight, std=0.1)
    return model.eval()


def trial(distance=50, seed=0):
    return build_trial(FakeTokenizer(), FILLER, BOS, distance, random.Random(seed))


def test_trial_structure():
    t = trial(distance=50)
    assert t["needle"][0] == BOS
    assert len(t["gold"]) == 5  # a space and four digits
    assert t["needle"] != t["control"]
    assert t["needle"][-80:] == t["control"][-80:]  # shared haystack and query


def test_control_does_not_contain_the_code():
    t = trial()
    gold = t["gold"][1:]
    windows = [t["control"][i:i + len(gold)] for i in range(len(t["control"]))]
    assert gold not in windows


def test_trials_are_identical_for_every_model():
    assert trial(seed=3) == trial(seed=3)
    assert trial(seed=3) != trial(seed=4)


def test_distractors_keep_the_distance_and_the_shared_haystack():
    plain = trial(distance=200, seed=1)
    t = build_trial(FakeTokenizer(), FILLER, BOS, 200, random.Random(1), distractors=3)
    assert abs(len(t["needle"]) - len(plain["needle"])) <= 8  # only name lengths differ
    assert t["needle"][-200:] == t["control"][-200:]


def test_distractors_are_other_people_with_other_codes():
    tokenizer = FakeTokenizer()
    rng = random.Random(2)
    others = [("Alice", 1111), ("Bruno", 2222)]
    haystack = build_haystack(tokenizer, FILLER, 200, others, rng)
    assert len(haystack) == 200
    for name, code in others:
        fact = tokenizer.encode(fact_text(name, code))
        assert fact in [haystack[i:i + len(fact)] for i in range(len(haystack))]


def test_short_distance_with_distractors_is_rejected():
    with pytest.raises(ValueError, match="too short"):
        build_trial(FakeTokenizer(), FILLER, BOS, 20, random.Random(0), distractors=3)


def test_evaluate_skips_distances_too_short_for_distractors():
    rows = evaluate(build_model(), FakeTokenizer(), FILLER, [20, 100], 2, 2, 0, distractors=1)
    assert [r["distance"] for r in rows] == [100]


def test_padding_does_not_change_scores():
    model = build_model()
    short, long = trial(distance=20), trial(distance=60)
    alone = score_prompts(model, [short["needle"]], [short["gold"]])[0]
    padded = score_prompts(model, [short["needle"], long["needle"]], [short["gold"], long["gold"]])[0]
    assert alone["log_prob"] == pytest.approx(padded["log_prob"], abs=1e-3)
    assert alone["exact"] == padded["exact"]


def test_scoring_matches_greedy_generation():
    model = build_model()
    prompt = [BOS, 5, 9, 7, 3]
    greedy = list(model.generate(prompt, max_tokens=4, temperature=0))
    assert score_prompts(model, [prompt], [greedy])[0]["exact"]
    wrong = [(greedy[0] + 1) % 128] + greedy[1:]
    score = score_prompts(model, [prompt], [wrong])[0]
    assert not score["exact"] and not score["first_token"]


def test_summary_counts():
    needle = [dict(exact=True, first_token=True, log_prob=-1.0), dict(exact=False, first_token=True, log_prob=-3.0)]
    control = [dict(exact=False, first_token=False, log_prob=-4.0), dict(exact=False, first_token=False, log_prob=-5.0)]
    row = summarize(100, needle, control)
    assert (row["exact"], row["first_token"], row["control_exact"]) == (0.5, 1.0, 0.0)
    assert row["lift"] == pytest.approx(2.5)


def test_wilson_interval_stays_in_range():
    low, high = wilson_interval(0, 200)
    assert low == 0.0 and 0.0 < high < 0.03
    low, high = wilson_interval(200, 200)
    assert 0.97 < low < 1.0 and high == pytest.approx(1.0)


def test_distance_past_sequence_len_is_rejected():
    with pytest.raises(AssertionError, match="past sequence_len"):
        evaluate(build_model(), FakeTokenizer(), FILLER, [300], 2, 2, 0)


def test_evaluate_runs_end_to_end():
    rows = evaluate(build_model(), FakeTokenizer(), FILLER, [10, 40], 4, 2, 0)
    assert [r["distance"] for r in rows] == [10, 40]
