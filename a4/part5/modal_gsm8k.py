"""Paired full-test GSM8K evaluation of SFT, validation-best SDPO, and final SDPO."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

import modal

HERE = Path(__file__).resolve().parent if modal.is_local() else Path('/root/a4/part5')
ROOT = HERE.parents[1]
CACHE = Path('/vol/nanochat_cache/a4')
SFT = 'a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat'
SDPO = 'a4-d20-sdpo-successes-full-v1'
app = modal.App('movemint-a4-sdpo-gsm8k')
volume = modal.Volume.from_name('nanochat-vol')
image = None
if modal.is_local() and '--worker' not in sys.argv:
    sys.path.insert(0, str(ROOT / 'a3'))
    import nanochat_modal as a3
    image = a3.image.run_commands('cd /root/nanochat && uv pip install modal')
    image = image.add_local_file(__file__, '/root/a4/part5/modal_gsm8k.py', copy=True)


@app.function(image=image, gpu='H100:1', cpu=8, memory=32768,
              volumes={'/vol': volume}, timeout=21600, retries=0, scaledown_window=2)
def evaluate(tag: str, original: bool = False):
    volume.reload()
    destination = CACHE / 'sdpo-eval' / tag
    destination.mkdir(parents=True, exist_ok=False)
    status = {'status': 'running', 'original_sft': original, 'started_unix': time.time()}
    (destination / 'status.json').write_text(json.dumps(status))
    volume.commit()
    try:
        subprocess.run(['/root/nanochat/.venv/bin/python', '/root/a4/part5/modal_gsm8k.py',
                        '--worker', str(destination), 'original' if original else 'combined'], check=True,
                       env=dict(os.environ, PYTHONUNBUFFERED='1'))
        status['status'] = 'completed'
    except BaseException as error:
        status.update(status='failed', error=str(error))
        raise
    finally:
        status['ended_unix'] = time.time()
        (destination / 'status.json').write_text(json.dumps(status, indent=2))
        volume.commit()


def worker(destination, original=False, selected_checkpoints=None, max_questions=0):
    sft_tag = 'a4-d20-sft-compare-s42-original' if original else SFT
    sdpo_tag = 'a4-d20-sdpo-original-successes-full-v1' if original else SDPO
    checkpoints = [('sft', sft_tag, 'chatsft_checkpoints', 467 if original else 1123),
                   ('sdpo20' if original else 'sdpo_best', sdpo_tag, 'chatrl_checkpoints', 20),
                   ('sdpo_final', sdpo_tag, 'chatrl_checkpoints', 40 if original else 200)]
    if selected_checkpoints is not None:
        checkpoints = selected_checkpoints
    source = Path('/tmp/a4-gsm8k-source')
    with zipfile.ZipFile(CACHE / sft_tag / 'pretrain_source.zip') as archive:
        for member in archive.infolist():
            if not (source / member.filename).resolve().is_relative_to(source.resolve()):
                raise ValueError('Unsafe archived source path')
        archive.extractall(source)
    sys.path.insert(0, str(source / 'nanochat'))
    os.environ['NANOCHAT_BASE_DIR'] = str(CACHE / sft_tag)
    import torch
    from nanochat.common import compute_init, compute_cleanup
    from nanochat.checkpoint_manager import build_model
    from nanochat.engine import Engine
    from tasks.gsm8k import GSM8K
    _, _, _, _, device = compute_init('cuda', seed=42)
    task = GSM8K(subset='main', split='test')
    num_questions = min(max_questions, len(task)) if max_questions else len(task)
    summary = {'split': 'test', 'questions': num_questions, 'temperature': 0,
               'max_new_tokens': 256, 'num_samples': 1, 'feedback': False, 'models': []}
    try:
        with torch.no_grad():
            for checkpoint in checkpoints:
                label, tag, folder, step = checkpoint[:4]
                model_tag = checkpoint[4] if len(checkpoint) == 5 else tag
                model, tokenizer, _ = build_model(str(CACHE / tag / folder / model_tag), step, device, phase='eval')
                engine = Engine(model, tokenizer)
                rows = []
                started = time.time()
                for index in range(num_questions):
                    conversation = task[index]
                    prefix = tokenizer.render_for_completion(conversation)
                    sequences, _ = engine.generate_batch(prefix, num_samples=1, max_tokens=256,
                                                          temperature=0., top_k=None, seed=42+index)
                    response = tokenizer.decode(sequences[0][len(prefix):])
                    rows.append({'index': index, 'correct': bool(task.evaluate(conversation, response)),
                                 'response': response})
                    if (index+1) % 100 == 0 or index+1 == num_questions:
                        (destination / f'{label}.json').write_text(json.dumps(rows))
                        print(json.dumps({'model': label, 'questions': len(rows),
                                          'correct': sum(r['correct'] for r in rows)}), flush=True)
                        modal.Volume.from_name('nanochat-vol').commit()
                correct = sum(r['correct'] for r in rows)
                summary['models'].append({'label': label, 'tag': tag, 'step': step, 'correct': correct,
                                          'accuracy': correct/len(rows), 'seconds': time.time()-started})
                (destination / 'results.json').write_text(json.dumps(summary, indent=2))
                modal.Volume.from_name('nanochat-vol').commit()
                del engine, model
                torch.cuda.empty_cache()
    finally:
        compute_cleanup()


@app.local_entrypoint()
def main(tag: str = 'combined-sdpo-full-test-v1', original: bool = False):
    if not tag or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in tag):
        raise ValueError('Invalid output tag')
    call = evaluate.spawn(tag, original)
    print(f'Submitted full GSM8K evaluation: {call.object_id}')


if __name__ == '__main__' and '--worker' in sys.argv:
    selected = json.loads(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[3] == 'selected' else None
    worker(Path(sys.argv[2]), len(sys.argv) > 3 and sys.argv[3] == 'original', selected)
