"""
Test the Peri-LN option in the GPT model (peri_ln). Example run:

python -m pytest tests/test_peri_ln.py -v
"""

import pytest
import torch

import nanochat.gpt as gpt
from nanochat.common import compute_init, COMPUTE_DTYPE
from nanochat.engine import KVCache
from nanochat.gpt import GPT, GPTConfig

SEQ_LEN = 512
T = 200
N_EMBD = 64
VARIANTS = [
    dict(peri_ln=True),
    dict(peri_ln=True, window_pattern="L"), # full attention on every layer
    dict(peri_ln=True, rope_pattern="RRRN", qk_norm=False),
]


def build(n_layer=4, **kwargs):
    config = GPTConfig(sequence_len=SEQ_LEN, vocab_size=128, n_layer=n_layer, n_head=4, n_kv_head=4, n_embd=N_EMBD, **kwargs)
    torch.manual_seed(0)
    model = GPT(config)
    model.init_weights()
    torch.nn.init.normal_(model.lm_head.weight, std=0.1) # std 0.001 would make every output nearly equal
    return model


def tokens():
    return torch.randint(0, 128, (2, T), generator=torch.Generator().manual_seed(1))


def test_default_is_off_and_matches_stock_model():
    assert not GPTConfig().peri_ln
    model = build()
    assert model.peri_ln_gains is None
    assert not any("peri_ln" in name for name in model.state_dict())
    # Stock init: output projections start at zero
    for block in model.transformer.h:
        assert (block.attn.c_proj.weight == 0).all() and (block.mlp.c_proj.weight == 0).all()


def test_gains_shape_init_and_param_count():
    model = build(n_layer=6, peri_ln=True)
    assert model.peri_ln_gains.shape == (6 * 2 * N_EMBD,)
    assert (model.peri_ln_gains == 1).all()
    counts = model.num_scaling_params() # asserts every parameter is counted
    stock = build(n_layer=6).num_scaling_params()
    assert counts["scalars"] - stock["scalars"] == 6 * 2 * N_EMBD
    assert counts["transformer_matrices"] == stock["transformer_matrices"]


def test_output_projections_are_not_zero():
    # norm() of a zero output has a huge gradient, so Peri-LN must start from nonzero projections
    for block in build(peri_ln=True).transformer.h:
        assert block.attn.c_proj.weight.abs().sum() > 0
        assert block.mlp.c_proj.weight.abs().sum() > 0


def test_optimizer_puts_gains_in_adamw():
    model = build(peri_ln=True)
    optimizer = model.setup_optimizer() # asserts every parameter is in a group
    groups = [g for g in optimizer.param_groups if any(p is model.peri_ln_gains for p in g["params"])]
    assert len(groups) == 1 and groups[0]["kind"] == "adamw" and groups[0]["weight_decay"] == 0.0
    muon_params = [p for g in optimizer.param_groups if g["kind"] == "muon" for p in g["params"]]
    assert all(p.ndim == 2 for p in muon_params)


def test_sublayer_outputs_have_rms_of_their_gain(monkeypatch):
    # With all gains at 2.0, every sublayer adds a vector of RMS 2.0 to the residual stream
    model = build(peri_ln=True)
    with torch.no_grad():
        model.peri_ln_gains.fill_(2.0)
    added = []
    original = gpt.Block.forward
    def spy(self, x, *args, **kwargs):
        out = original(self, x, *args, **kwargs)
        added.append(out - x)
        return out
    monkeypatch.setattr(gpt.Block, "forward", spy)
    with torch.no_grad():
        model(tokens())
    assert len(added) == 4
    # Each block adds attn + mlp, two RMS-2 vectors, so the sum has RMS between 0 and 4
    for delta in added:
        rms = delta.float().pow(2).mean(-1).sqrt()
        assert (rms > 0).all() and (rms <= 4.0 + 1e-3).all()


def test_gains_scale_sublayer_output():
    # Zeroing a layer's gains removes that layer's contribution entirely
    model = build(peri_ln=True)
    ids = tokens()
    with torch.no_grad():
        before = model(ids)
        model.peri_ln_gains.view(4, 2, N_EMBD)[1].zero_()
        after = model(ids)
    assert not torch.allclose(before, after)


@pytest.mark.parametrize("variant", VARIANTS)
def test_training_step_is_finite_and_gains_learn(variant):
    model = build(**variant)
    ids = tokens()
    loss = model(ids[:, :-1], ids[:, 1:].contiguous())
    loss.backward()
    assert torch.isfinite(loss)
    assert all(torch.isfinite(p.grad).all() for p in model.parameters() if p.grad is not None)
    assert model.peri_ln_gains.grad is not None and model.peri_ln_gains.grad.abs().sum() > 0


def test_peri_ln_changes_outputs():
    ids = tokens()
    with torch.no_grad():
        assert not torch.allclose(build()(ids), build(peri_ln=True)(ids))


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


def test_state_dict_round_trip():
    model = build(peri_ln=True)
    with torch.no_grad():
        model.peri_ln_gains.uniform_(0.5, 1.5)
    clone = GPT(model.config)
    clone.load_state_dict(model.state_dict(), strict=True)
    ids = tokens()
    with torch.no_grad():
        assert torch.equal(model(ids), clone(ids))
