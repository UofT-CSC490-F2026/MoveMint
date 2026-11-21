"""A4 H3.1: --train-stop-token appends the sampled terminal token with mask 1, and nothing else changes."""
from nanochat.stop_token import append_stop_tokens

END, BOS = 99, 1


def test_appends_sampled_terminal_with_mask_one():
    seqs, masks, pos = append_stop_tokens([[5, 6, 7]], [[0, 1, 1]], [END])
    assert seqs == [[5, 6, 7, END]] and masks == [[0, 1, 1, 1]] and pos == [3]


def test_truncated_sample_is_unchanged():
    seqs, masks, pos = append_stop_tokens([[5, 6, 7]], [[0, 1, 1]], [None])
    assert seqs == [[5, 6, 7]] and masks == [[0, 1, 1]] and pos == [-1]


def test_bos_terminal_is_kept_as_sampled():
    seqs, _, pos = append_stop_tokens([[5, 6]], [[0, 1]], [BOS])
    assert seqs == [[5, 6, BOS]] and pos == [2]


def test_inputs_not_modified_and_mixed_batch():
    s, m = [[5, 6], [5, 6, 7, 8]], [[0, 1], [0, 1, 0, 1]]
    seqs, masks, pos = append_stop_tokens(s, m, [END, None])
    assert s == [[5, 6], [5, 6, 7, 8]] and m == [[0, 1], [0, 1, 0, 1]]
    assert pos == [2, -1] and masks[0][-1] == 1 and masks[1] == [0, 1, 0, 1]


def test_stop_token_becomes_a_training_target():
    # chat_rl: targets = ids[1:], ignored where mask[1:] == 0. The appended token must be a target at index pos - 1.
    seqs, masks, pos = append_stop_tokens([[5, 6, 7]], [[0, 1, 1]], [END])
    targets = [t if mk else -1 for t, mk in zip(seqs[0][1:], masks[0][1:])]
    assert targets[pos[0] - 1] == END
