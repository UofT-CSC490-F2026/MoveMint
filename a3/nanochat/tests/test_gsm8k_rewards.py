"""A4: the pluggable GSM8K reward must match upstream's GSM8K.reward exactly for --reward=correct."""
from tasks.gsm8k_rewards import compute_reward, parse_response


def conv(answer="#### 1,234"):
    return {"messages": [{"role": "user", "content": "q"},
                         {"role": "assistant", "content": [{"type": "text", "text": f"work\n{answer}"}]}]}


def test_correct_matches_reference_with_commas():
    reward, components, parsed, correct = compute_reward("correct", conv(), "so #### 1234")
    assert reward == 1.0 and correct == 1.0 and components == {"correct": 1.0}


def test_wrong_and_missing_answers_get_zero():
    assert compute_reward("correct", conv(), "#### 1235")[0] == 0.0
    assert compute_reward("correct", conv(), "no marker 1234")[0] == 0.0


def test_parse_response_counts_tool_calls():
    p = parse_response("a <|python_start|>1+1<|python_end|><|output_start|>2<|output_end|> #### 2")
    assert p == {"pred": "2", "has_marker": True, "num_tool_calls": 1, "num_tool_outputs": 1}


def test_unknown_reward_raises():
    import pytest
    with pytest.raises(ValueError):
        compute_reward("nope", conv(), "#### 1")


# ---- Part 4 shaped rewards -------------------------------------------------------------------
from tasks.gsm8k_rewards import FORMAT_W, PROCESS_W, process_f1

CALL = "<|python_start|>{e}<|python_end|><|output_start|>{r}<|output_end|>"


def gsm_conv(steps=(("2*12", "24"), ("24*2", "48"), ("48/3", "16")), answer="16"):
    """A conversation shaped like tasks/gsm8k.py builds it: text / python / python_output parts."""
    parts = []
    for e, r in steps:
        parts += [{"type": "text", "text": "step "}, {"type": "python", "text": e}, {"type": "python_output", "text": r}]
    parts.append({"type": "text", "text": f".\n#### {answer}"})
    return {"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": parts}]}


def resp(*steps, answer=None):
    text = " ".join(f"x = {CALL.format(e=e, r=r)}{r}" for e, r in steps)
    return text + (f"\n#### {answer}" if answer is not None else "")


def test_shaped_rewards_keep_correct_dominant():
    full = resp(("2*12", "24"), ("24*2", "48"), ("48/3", "16.0"), answer="16")
    for name in ("format", "process", "combined"):
        best_wrong = compute_reward(name, gsm_conv(), resp(("2*12", "24"), ("24*2", "48"), ("48/3", "16.0"), answer="17"))[0]
        assert compute_reward(name, gsm_conv(), full)[0] > 1.0 > best_wrong
        assert compute_reward(name, gsm_conv(), full)[3] == 1.0  # correctness still logged


def test_every_reward_is_the_sum_of_its_components():
    for name in ("correct", "format", "process", "combined"):
        reward, components, _, _ = compute_reward(name, gsm_conv(), resp(("2*12", "24"), answer="5"))
        assert abs(reward - sum(components.values())) < 1e-9


def test_format_needs_a_parseable_answer_on_the_last_line():
    assert compute_reward("format", gsm_conv(), "work\n#### 5")[1]["format"] == FORMAT_W
    assert compute_reward("format", gsm_conv(), "work stopped mid-sent")[1]["format"] == 0.0
    assert compute_reward("format", gsm_conv(), "#### five")[1]["format"] == 0.0
    # hacking: an answer followed by more rambling (or a second guess) is not well formed
    assert compute_reward("format", gsm_conv(), "#### 5\nor maybe 6 or 7")[1]["format"] == 0.0


def test_process_f1_matches_numbers_not_strings():
    assert process_f1(gsm_conv(), resp(("2*12", "24.0"), ("24*2", "48"), ("48/3", "16.0"))) == 1.0
    assert process_f1(gsm_conv(), resp(("2*12", "24"))) == 0.5  # P=1, R=1/3
    assert process_f1(gsm_conv(), "no calculator 24 48 16") == 0.0  # only executed calculator results count


def test_process_resists_calculator_spam():
    honest = resp(("2*12", "24"), ("24*2", "48"))
    spam = honest + " " + resp(*[(str(i), str(i)) for i in range(1, 30)])
    assert process_f1(gsm_conv(), spam) < process_f1(gsm_conv(), honest) / 3


def test_process_gives_full_credit_to_correct_answers_by_another_route():
    other_route = resp(("24/3*2", "16"), answer="16")
    assert compute_reward("process", gsm_conv(), other_route)[1]["process"] == PROCESS_W


def test_process_ignores_missing_reference_steps():
    no_steps = {"messages": [{"role": "user", "content": "q"},
                             {"role": "assistant", "content": [{"type": "text", "text": "#### 3"}]}]}
    assert compute_reward("process", no_steps, resp(("1+2", "3"), answer="4"))[1]["process"] == 0.0
