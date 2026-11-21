"""Combined options and compatibility with checkpoints from the separate trees."""

from dataclasses import asdict, replace
from unittest.mock import patch

import pytest
import torch

from nanochat.checkpoint_manager import build_model, save_checkpoint, validate_resume_config
from nanochat.gpt import GPT, GPTConfig


def config(**options):
    return GPTConfig(sequence_len=128, vocab_size=128, n_layer=2, n_embd=64,
                     n_head=4, n_kv_head=4, **options)


@pytest.mark.parametrize("options", [
    {}, {"peri_ln": True}, {"rope_pattern": "RRRN", "qk_norm": False},
    {"peri_ln": True, "rope_pattern": "RRRN", "qk_norm": True},
    {"peri_ln": True, "rope_pattern": "RRRN", "qk_norm": False},
])
def test_training_optimizer_step_and_checkpoint_round_trip(tmp_path, options):
    model = GPT(config(**options))
    model.init_weights()
    optimizer = model.setup_optimizer()
    ids = torch.randint(0, 128, (1, 32))
    loss = model(ids[:, :-1], ids[:, 1:].contiguous())
    loss.backward()
    optimizer.step()
    assert torch.isfinite(loss)
    assert all(torch.isfinite(p).all() for p in model.parameters())
    model.eval()
    metadata = {"model_config": asdict(model.config)}
    for key in ("peri_ln", "rope_pattern", "qk_norm"):
        if key not in options:
            metadata["model_config"].pop(key)
    save_checkpoint(tmp_path, 1, model.state_dict(), optimizer.state_dict(), metadata)
    with patch("nanochat.checkpoint_manager.get_tokenizer") as tokenizer:
        tokenizer.return_value.get_vocab_size.return_value = 128
        clone, _, _ = build_model(tmp_path, 1, torch.device("cpu"), "eval")
    assert clone.config == model.config
    with torch.no_grad():
        assert torch.equal(model(ids), clone(ids))


def test_resume_accepts_legacy_defaults_but_rejects_architecture_changes():
    current = asdict(replace(config(), sequence_len=256))
    previous = asdict(config())
    for key in ("peri_ln", "rope_pattern", "qk_norm"):
        previous.pop(key)
    metadata = {"model_config": previous, "total_batch_size": 256}
    validate_resume_config(current, metadata, 256, 1, -1)
    for key, value in (("peri_ln", True), ("rope_pattern", "RRRN"), ("qk_norm", False)):
        with pytest.raises(ValueError, match=f"architecture mismatch for {key}"):
            validate_resume_config(dict(current, **{key: value}), metadata, 256, 1, -1)


@pytest.mark.parametrize("change,match", [
    ({"sequence_len": 64}, "cannot shorten"),
    ({"batch": 512}, "total-batch-size"),
    ({"world": 2}, "world size"),
    ({"schedule": 10}, "schedule-iterations"),
])
def test_resume_rejects_incompatible_continuation(change, match):
    current = asdict(config())
    metadata = {"model_config": current, "total_batch_size": 256}
    with pytest.raises(ValueError, match=match):
        validate_resume_config(dict(current, sequence_len=change.get("sequence_len", 256)), metadata,
                               change.get("batch", 256), change.get("world", 1), change.get("schedule", -1))
