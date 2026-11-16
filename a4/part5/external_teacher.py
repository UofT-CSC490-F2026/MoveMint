"""Frozen historical D32 loader and byte-aligned, coarsened reverse KL.

This is an explicitly approximate cross-tokenizer OPD objective, not GOLD's
span-merging/sorted-ULD loss. Only identical byte-prefix boundaries are scored.
Shared token byte strings form categories; all unmatched mass forms OTHER.
"""
import ast
import hashlib
import json
from pathlib import Path
import sys
import types

TEACHER_REPO = 'karpathy/nanochat-d32'
TEACHER_REVISION = '016dba034c9c0ca9033ad1bc721bceff54680600'
LEGACY_URL = 'https://raw.githubusercontent.com/karpathy/nanochat/5fd0b13/nanochat/gpt.py'


def sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def legacy_module(source):
    """Keep historical inference code; remove only obsolete optimizer dependencies.

    The current GPT class has different attention, RoPE and extra parameters;
    loading this checkpoint with non-strict current-model loading is incorrect.
    """
    tree = ast.parse(source)
    tree.body = [node for node in tree.body if not (
        isinstance(node, ast.ImportFrom) and node.module in {'nanochat.muon', 'nanochat.adamw'})]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == 'GPT':
            node.body = [item for item in node.body if not (
                isinstance(item, ast.FunctionDef) and item.name == 'setup_optimizers')]
    module = types.ModuleType('a4_d32_legacy_gpt')
    sys.modules[module.__name__] = module  # dataclass resolves its defining module
    exec(compile(tree, 'pinned-d32-gpt.py', 'exec'), module.__dict__)
    return module


def load_teacher(root, device):
    import torch
    from nanochat.tokenizer import RustBPETokenizer
    root = Path(root)
    manifest = json.loads((root / 'manifest.json').read_text())
    if manifest['repo'] != TEACHER_REPO or manifest['revision'] != TEACHER_REVISION:
        raise ValueError('Unexpected teacher identity')
    for name, digest in manifest['sha256'].items():
        if sha256(root / name) != digest:
            raise ValueError(f'Teacher artifact changed: {name}')
    legacy = legacy_module((root / 'legacy_gpt.py').read_text())
    config = legacy.GPTConfig(**json.loads((root / 'meta_000650.json').read_text())['model_config'])
    if config.n_layer != 32 or config.vocab_size != 65536:
        raise ValueError('Expected official D32 architecture')
    with torch.device('meta'):
        model = legacy.GPT(config)
    model.to_empty(device=device)
    state = torch.load(root / 'model_000650.pt', map_location=device, weights_only=True)
    state = {key.removeprefix('_orig_mod.'): value for key, value in state.items()}
    model.load_state_dict(state, strict=True, assign=True)
    del state
    model.to(dtype=torch.bfloat16)
    model.cos, model.sin = model._precompute_rotary_embeddings(model.rotary_seq_len, config.n_embd // config.n_head)
    model.eval().requires_grad_(False)
    tokenizer = RustBPETokenizer.from_directory(str(root))
    if tokenizer.get_vocab_size() != config.vocab_size:
        raise ValueError('Teacher/tokenizer mismatch')
    return TeacherAdapter(model), tokenizer, manifest


class LegacyCache:
    """Bridge historical BHTD attention to the current engine's BTHD KV cache."""
    def __init__(self, cache):
        self.cache = cache

    def get_pos(self):
        return self.cache.get_pos()

    def insert_kv(self, layer, k, v):
        start = self.get_pos()
        end = start + k.shape[2]
        kc, vc = self.cache.get_layer_cache(layer)
        kc[:, start:end].copy_(k.transpose(1, 2))
        vc[:, start:end].copy_(v.transpose(1, 2))
        return kc[:, :end].transpose(1, 2), vc[:, :end].transpose(1, 2)


class TeacherAdapter:
    def __init__(self, model):
        self.model = model
        self.config = model.config

    def get_device(self):
        return self.model.get_device()

    def parameters(self):
        return self.model.parameters()

    def forward(self, ids, kv_cache=None):
        result = self.model(ids, kv_cache=LegacyCache(kv_cache) if kv_cache is not None else None)
        if kv_cache is not None:
            kv_cache.advance(ids.shape[1])
        return result

    __call__ = forward


def vocabulary_mapping(student, teacher):
    """Match bytes, never numeric IDs or lossy per-token Unicode decoding."""
    def entries(tokenizer):
        specials = {tokenizer.encode_special(name): name for name in tokenizer.get_special_tokens()}
        return {('special', specials[i]) if i in specials else
                ('bytes', tokenizer.decode_single_token_bytes(i)): i
                for i in range(tokenizer.get_vocab_size())}
    s, t = entries(student), entries(teacher)
    common = sorted(s.keys() & t.keys(), key=repr)
    return [s[key] for key in common], [t[key] for key in common]


def align_response(student, teacher, response, mask):
    """Retokenize the exact response; align prediction positions before tokens.

    Tool markers remain special tokens. Invalid UTF-8 is rejected, not silently
    replaced. Masked calculator output is context only, never a loss target.
    """
    raw = b''.join(student.decode_single_token_bytes(token) for token in response)
    text = raw.decode('utf-8', errors='strict')
    teacher_ids = teacher.enc.encode(text, allowed_special=teacher.get_special_tokens())
    if b''.join(teacher.decode_single_token_bytes(i) for i in teacher_ids) != raw:
        raise ValueError('Retokenization changed response bytes')
    teacher_starts = {}
    offset = 0
    for i, token in enumerate(teacher_ids):
        teacher_starts[offset] = i
        offset += len(teacher.decode_single_token_bytes(token))
    pairs = []
    offset = 0
    for i, token in enumerate(response):
        if mask[i] and offset in teacher_starts:
            pairs.append((i, teacher_starts[offset]))
        offset += len(student.decode_single_token_bytes(token))
    return teacher_ids, pairs


def coarsened_logprobs(logits, matched_ids):
    import torch
    logp = torch.log_softmax(logits.float(), dim=-1)
    matched = torch.as_tensor(matched_ids, dtype=torch.long, device=logits.device)
    other = torch.ones(logits.shape[-1], dtype=torch.bool, device=logits.device)
    other[matched] = False
    # logsumexp retains the entire unmatched mass, including very small tails.
    tail = torch.logsumexp(logp[:, other], dim=-1, keepdim=True)
    return torch.cat((logp[:, matched], tail), dim=-1)


def coarsened_reverse_kl(student_logits, teacher_logits, pairs, mapping):
    """Sum KL on matched next-token categories + OTHER at shared byte starts.

    This is not exact full-text KL: OTHER has different contents in the two
    vocabularies, and nonshared prefix boundaries are skipped and reported.
    """
    import torch
    if not pairs:
        return student_logits.sum() * 0
    si, ti = zip(*pairs)
    p = coarsened_logprobs(student_logits[list(si)], mapping[0])
    q = coarsened_logprobs(teacher_logits.detach()[list(ti)], mapping[1])
    # If a vocabulary has no unmatched entries its tail is exactly zero.
    valid = torch.isfinite(p)
    safe_p = torch.where(valid, p, torch.zeros_like(p))
    safe_q = torch.where(valid, q, torch.zeros_like(q))
    term = p.exp() * (safe_p - safe_q)
    return term.sum()
