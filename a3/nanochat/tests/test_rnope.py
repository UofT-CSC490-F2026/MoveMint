"""
Test the RNoPE-SWA options in the GPT model (rope_pattern, qk_norm). Example run:

python -m pytest tests/test_rnope.py -v
"""

import pytest
import torch

import nanochat.gpt as gpt
from nanochat.common import compute_init, COMPUTE_DTYPE
from nanochat.engine import KVCache
from nanochat.gpt import GPT, GPTConfig, uses_rope

SEQ_LEN = 512 # short window is 128, so the T below really is cropped by the short layers
T = 200
VARIANTS = [
    dict(rope_pattern="R", qk_norm=True), # baseline
    dict(rope_pattern="RRRN", qk_norm=True),
    dict(rope_pattern="R", qk_norm=False),
    dict(rope_pattern="RRRN", qk_norm=False), # RNoPE-SWA
]


def build(n_layer=4, **kwargs):
    config = GPTConfig(sequence_len=SEQ_LEN, vocab_size=128, n_layer=n_layer, n_head=4, n_kv_head=4, n_embd=64, **kwargs)
    torch.manual_seed(0)
    model = GPT(config)
    model.init_weights()
    # Output projections init to zero, which would hide attention from the logits
    for block in model.transformer.h:
        torch.nn.init.normal_(block.attn.c_proj.weight, std=0.1)
        torch.nn.init.normal_(block.mlp.c_proj.weight, std=0.1)
    torch.nn.init.normal_(model.lm_head.weight, std=0.1)
    return model


def tokens():
    return torch.randint(0, 128, (2, T), generator=torch.Generator().manual_seed(1))


@pytest.mark.parametrize("n_layer", [4, 6, 8, 10, 12, 20])
def test_nope_layers_are_exactly_the_long_layers(n_layer):
    config = GPTConfig(sequence_len=SEQ_LEN, n_layer=n_layer, window_pattern="SSSL", rope_pattern="RRRN")
    with torch.device("meta"):
        model = GPT(config)
    long_layers = [i for i, (window, _) in enumerate(model.window_sizes) if window == SEQ_LEN]
    nope_layers = [i for i in range(n_layer) if not uses_rope(i, config)]
    assert nope_layers == long_layers


def test_default_config_is_all_rope_with_qk_norm():
    config = GPTConfig(n_layer=8)
    assert all(uses_rope(i, config) for i in range(8))
    assert config.qk_norm


@pytest.mark.parametrize("pattern", ["", "RX"])
def test_invalid_rope_pattern_is_rejected(pattern):
    with pytest.raises(ValueError):
        GPTConfig(rope_pattern=pattern)


def test_rotation_is_skipped_on_nope_layers(monkeypatch):
    calls = []
    original = gpt.apply_rotary_emb
    monkeypatch.setattr(gpt, "apply_rotary_emb", lambda *a: calls.append(1) or original(*a))
    build(n_layer=8, rope_pattern="RRRN")(tokens())
    assert len(calls) == 6 * 2 # q and k on each of the 6 RoPE layers


@pytest.mark.parametrize("qk_norm", [True, False])
def test_qk_norm_flag_controls_normalization(monkeypatch, qk_norm):
    rms = []
    original = gpt.flash_attn.flash_attn_func
    def spy(q, k, v, **kwargs):
        rms.append((q.pow(2).mean(-1).sqrt(), k.pow(2).mean(-1).sqrt()))
        return original(q, k, v, **kwargs)
    monkeypatch.setattr(gpt.flash_attn, "flash_attn_func", spy)
    build(qk_norm=qk_norm)(tokens())
    for q_rms, k_rms in rms:
        target = torch.full_like(q_rms, 1.2)
        close = torch.isclose(q_rms, target, atol=1e-3).all() and torch.isclose(k_rms, target, atol=1e-3).all()
        assert close == qk_norm


@pytest.mark.parametrize("variant", VARIANTS)
def test_training_step_is_finite(variant):
    model = build(**variant)
    ids = tokens()
    loss = model(ids[:, :-1], ids[:, 1:].contiguous()) # column slice is non-contiguous; the real dataloader yields contiguous targets
    loss.backward()
    assert torch.isfinite(loss)
    assert all(torch.isfinite(p.grad).all() for p in model.parameters() if p.grad is not None)


def test_variants_produce_different_outputs():
    ids = tokens()
    with torch.no_grad():
        outputs = [build(**variant)(ids) for variant in VARIANTS]
    for i in range(len(outputs)):
        for j in range(i + 1, len(outputs)):
            assert not torch.allclose(outputs[i], outputs[j])


@pytest.mark.parametrize("variant", VARIANTS)
def test_kv_cache_matches_full_forward(variant):
    model = build(**variant).eval()
    config = model.config
    ids = tokens()[:1]
    with torch.no_grad():
        full = model(ids)[:, -1]
        cache = KVCache(1, config.n_kv_head, SEQ_LEN, config.n_embd // config.n_head, config.n_layer, "cpu", COMPUTE_DTYPE)
        model(ids[:, :-1], kv_cache=cache)
        cached = model(ids[:, -1:], kv_cache=cache)[:, -1]
    assert torch.allclose(full, cached, atol=1e-3)


def test_seed_is_configurable():
    compute_init("cpu", seed=7)
    assert torch.initial_seed() == 7
    compute_init("cpu")
    assert torch.initial_seed() == 42
