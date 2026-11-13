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
