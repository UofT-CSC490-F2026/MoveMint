"""Rescore original SFT, RL and SDPO with the existing 256-token SDPO evaluator.

modal run --detach a4/part5/modal_matched_eval.py --tag original-matched-256-v1
Use --smoke first (four questions per model). No training or W&B writes.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import modal

HERE = Path(__file__).resolve().parent
BASE = 'a4-d20-sft-compare-s42-original'
SDPO = 'a4-d20-sdpo-original-successes-full-v1'
CACHE = Path('/vol/nanochat_cache/a4')
CASES = [
    ['sft', BASE, 'chatsft_checkpoints', 467],
    ['rl', BASE, 'chatrl_checkpoints', 466, 'a4-rl-baseline-r2'],
    ['sdpo20', SDPO, 'chatrl_checkpoints', 20],
    ['sdpo40', SDPO, 'chatrl_checkpoints', 40],
]
app = modal.App('movemint-a4-matched-eval')
volume = modal.Volume.from_name('nanochat-vol')
image = None
if modal.is_local() and '--worker' not in sys.argv:
    sys.path.insert(0, str(HERE.parents[1] / 'a3'))
    import nanochat_modal as a3
    image = a3.image.run_commands('cd /root/nanochat && uv pip install modal')
    image = image.add_local_file(HERE / 'modal_gsm8k.py', '/root/a4/part5/modal_gsm8k.py', copy=True)
    image = image.add_local_file(__file__, '/root/a4/part5/modal_matched_eval.py', copy=True)


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


@app.function(image=image, gpu='H100:1', cpu=8, memory=32768,
              volumes={'/vol': volume}, timeout=7200, retries=0, scaledown_window=2)
def evaluate_case(tag: str, checkpoint: list, smoke: bool):
    volume.reload()
    destination = CACHE / 'matched-eval' / tag / checkpoint[0]
    destination.mkdir(parents=True, exist_ok=False)
    status = {'status': 'running', 'checkpoint': checkpoint, 'started_unix': time.time()}
    (destination / 'status.json').write_text(json.dumps(status, indent=2))
    volume.commit()
    try:
        subprocess.run(['/root/nanochat/.venv/bin/python', '/root/a4/part5/modal_matched_eval.py',
                        '--worker', str(destination), json.dumps(checkpoint), '4' if smoke else '0'],
                       check=True, env=dict(os.environ, PYTHONUNBUFFERED='1'))
        status['status'] = 'completed'
        return json.loads((destination / 'results.json').read_text())
    except BaseException as error:
        status.update(status='failed', error=str(error))
        raise
    finally:
        status['ended_unix'] = time.time()
        (destination / 'status.json').write_text(json.dumps(status, indent=2))
        volume.commit()


@app.function(image=image, cpu=2, memory=4096, volumes={'/vol': volume}, timeout=7500)
def suite(tag: str, smoke: bool):
    volume.reload()
    destination = CACHE / 'matched-eval' / tag
    destination.mkdir(parents=True, exist_ok=False)
    status = {'status': 'running', 'smoke': smoke, 'started_unix': time.time()}
    (destination / 'status.json').write_text(json.dumps(status, indent=2))
    volume.commit()
    calls = [evaluate_case.spawn(tag, case, smoke) for case in CASES]
    try:
        results = [call.get() for call in calls]
        volume.reload()
        rows = {}
        for case, result in zip(CASES, results):
            label = case[0]
            rows[label] = json.loads((destination / label / f'{label}.json').read_text())
            expected = 4 if smoke else 1319
            if [r['index'] for r in rows[label]] != list(range(expected)):
                raise ValueError(f'Incomplete question coverage for {label}')
            if result['max_new_tokens'] != 256 or result['temperature'] != 0:
                raise ValueError('Mismatched evaluation settings')
        hashes = [json.loads((destination / case[0] / 'provenance.json').read_text()) for case in CASES]
        for field in ['source_sha256', 'tokenizer_sha256']:
            if len({json.dumps(p[field], sort_keys=True) for p in hashes}) != 1:
                raise ValueError(f'Mismatched {field}')
        paired = {}
        for left, right in [('sft', 'rl'), ('sft', 'sdpo20'), ('sft', 'sdpo40'), ('rl', 'sdpo40')]:
            a, b = rows[left], rows[right]
            paired[f'{left}_vs_{right}'] = {
                'both_correct': sum(x['correct'] and y['correct'] for x, y in zip(a, b)),
                'left_only': sum(x['correct'] and not y['correct'] for x, y in zip(a, b)),
                'right_only': sum(not x['correct'] and y['correct'] for x, y in zip(a, b)),
                'neither': sum(not x['correct'] and not y['correct'] for x, y in zip(a, b)),
            }
        (destination / 'results.json').write_text(json.dumps({'evaluations': results, 'paired': paired}, indent=2))
        status['status'] = 'completed'
        print(json.dumps({'evaluations': results, 'paired': paired}, indent=2), flush=True)
    except BaseException as error:
        status.update(status='failed', error=str(error))
        raise
    finally:
        status['ended_unix'] = time.time()
        (destination / 'status.json').write_text(json.dumps(status, indent=2))
        volume.commit()


@app.local_entrypoint()
def main(tag: str, smoke: bool = False):
    if not tag or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in tag):
        raise ValueError('Invalid output tag')
    suite.remote(tag, smoke)


if __name__ == '__main__' and '--worker' in sys.argv:
    from modal_gsm8k import worker
    destination, checkpoint, limit = Path(sys.argv[2]), json.loads(sys.argv[3]), int(sys.argv[4])
    tag, folder, step = checkpoint[1:4]
    model_tag = checkpoint[4] if len(checkpoint) == 5 else tag
    tokenizer_dir = CACHE / BASE / 'tokenizer'
    provenance = {
        'source_sha256': digest(CACHE / BASE / 'pretrain_source.zip'),
        'tokenizer_sha256': {p.name: digest(p) for p in sorted(tokenizer_dir.iterdir()) if p.is_file()},
        'model_sha256': digest(CACHE / tag / folder / model_tag / f'model_{step:06d}.pt'),
        'evaluator_sha256': digest(Path('/root/a4/part5/modal_gsm8k.py')),
        'seed': 42, 'per_question_seed': '42 + index', 'top_k': None,
    }
    (destination / 'provenance.json').write_text(json.dumps(provenance, indent=2))
    worker(destination, original=True, selected_checkpoints=[checkpoint], max_questions=limit)
