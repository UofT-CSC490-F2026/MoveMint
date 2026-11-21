"""A4 (H3.1): optionally train on the token that ends a sampled response.

Upstream nanochat's Engine.generate_batch drops the terminal token (<|assistant_end|> or <|bos|>) from each sampled
sequence, and chat_rl pads with masked tokens, so the decision to stop never enters the RL loss. With
chat_rl --train-stop-token, the sampled terminal is appended back with mask 1, so its log-probability is weighted by
the sample's advantage like every other sampled token. Truncated samples (no terminal sampled) are unchanged.

Pure Python (no torch) so it can be unit-tested anywhere.
"""


def append_stop_tokens(sequences, masks, terminals):
    """Append each sample's sampled terminal token, with mask 1.

    sequences, masks: lists of token / mask lists (prompt + generated), as returned by Engine.generate_batch.
    terminals: per sample, the terminal token id that ended generation, or None if it hit the token limit.
    Returns (new_sequences, new_masks, stop_positions): stop_positions[i] is the index of the appended token in
    new_sequences[i], or -1 if nothing was appended. Inputs are not modified.
    """
    assert len(sequences) == len(masks) == len(terminals)
    new_seqs, new_masks, positions = [], [], []
    for seq, mask, term in zip(sequences, masks, terminals):
        assert len(seq) == len(mask)
        if term is None:
            new_seqs.append(list(seq)); new_masks.append(list(mask)); positions.append(-1)
        else:
            new_seqs.append(list(seq) + [term]); new_masks.append(list(mask) + [1]); positions.append(len(seq))
    return new_seqs, new_masks, positions
