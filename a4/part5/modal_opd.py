"""Download official D32, smoke test, then optionally run the anchored OPD pair."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

import modal

HERE = Path(__file__).resolve().parent if modal.is_local() else Path('/root/a4/part5')
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from sdpo import resolve_checkpoint, training_command, validate_tag
from opd import parser, validate
from external_teacher import TEACHER_REPO, TEACHER_REVISION, LEGACY_URL, sha256
from opd_results import summarize, latex

CACHE = Path('/vol/nanochat_cache/a4')
SFT = 'a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat'
TEACHER = CACHE/'teachers'/('nanochat-d32-'+TEACHER_REVISION)
FILES = ('opd.py', 'external_teacher.py', 'sdpo.py', 'modal_opd.py', 'external_plan.md',
         'modal_gsm8k.py', 'opd_results.py')
app = modal.App('movemint-a4-d32-opd')
volume = modal.Volume.from_name('nanochat-vol')
secret = modal.Secret.from_name('nanochat-secrets')
image = None
if modal.is_local():
    sys.path.insert(0, str(ROOT/'a3'))
    import nanochat_modal as a3
    image = a3.image.run_commands('cd /root/nanochat && uv pip install modal huggingface_hub')
    for name in FILES:
        image = image.add_local_file(HERE/name, '/root/a4/part5/'+name, copy=True)


def options(anchor_weight, steps=20):
    return ['--teacher-root', str(TEACHER), '--teacher-weight', '.1', '--anchor-weight', str(anchor_weight),
            '--max-steps', str(steps), '--schedule-steps', '467', '--examples-per-step', '16',
            '--num-samples', '16', '--device-batch-size', '8', '--max-new-tokens', '256',
            '--init-lr-frac', '.005', '--auxiliary-lr-multiplier', '.1', '--max-grad-norm', '1',
            '--eval-split', 'train-holdout', '--train-holdout', '256', '--eval-examples', '256',
            '--eval-every', '5', '--save-every', '5', '--early-stop-drop', '.015625',
            '--early-stop-patience', '2', '--minimum-alignment', '.5', '--rl-weight', '0']


def restore(destination):
    target = Path('/tmp/a4-opd-source')/destination.name
    with zipfile.ZipFile(destination/'pretrain_source.zip') as archive:
        for member in archive.infolist():
            if not (target/member.filename).resolve().is_relative_to(target.resolve()):
                raise ValueError('Unsafe source archive')
        archive.extractall(target)
    return target/'nanochat'


@app.function(image=image, volumes={'/vol': volume}, cpu=4, memory=32768, timeout=3600)
def prepare_teacher():
    volume.reload()
    if (TEACHER/'manifest.json').exists():
        return str(TEACHER)
    TEACHER.mkdir(parents=True, exist_ok=True)
    script = ('from huggingface_hub import snapshot_download; '
              f'snapshot_download(repo_id={TEACHER_REPO!r}, revision={TEACHER_REVISION!r}, '
              f'local_dir={str(TEACHER)!r}, '
              'allow_patterns=["model_000650.pt","meta_000650.json","tokenizer.pkl","token_bytes.pt"])')
    subprocess.run(['/root/nanochat/.venv/bin/python', '-c', script], check=True)
    with urllib.request.urlopen(LEGACY_URL, timeout=60) as response:
        (TEACHER/'legacy_gpt.py').write_bytes(response.read())
    config = json.loads((TEACHER/'meta_000650.json').read_text())['model_config']
    if config['n_layer'] != 32 or config['vocab_size'] != 65536:
        raise ValueError('Official D32 checkpoint not found; refusing substitution')
    names = ('model_000650.pt', 'meta_000650.json', 'tokenizer.pkl', 'token_bytes.pt', 'legacy_gpt.py')
    manifest = {'repo': TEACHER_REPO, 'revision': TEACHER_REVISION, 'step': 650, 'stage': 'sft',
                'legacy_source_url': LEGACY_URL, 'sha256': {n: sha256(TEACHER/n) for n in names}}
    (TEACHER/'manifest.json').write_text(json.dumps(manifest, indent=2))
    volume.commit()
    return str(TEACHER)


@app.function(image=image, volumes={'/vol': volume}, cpu=4, memory=8192, timeout=1800)
def prepare(tag, opts, gpus):
    volume.reload()
    validate_tag(tag)
    _, step = resolve_checkpoint(CACHE/SFT, SFT, 1123)
    destination = CACHE/tag
    args = ['--sft-root', str(CACHE/SFT), '--sft-tag', SFT, '--sft-step', str(step),
            '--output', str(destination), '--run', tag, *opts]
    validate(parser().parse_args(args))
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copytree(CACHE/SFT/'tokenizer', destination/'tokenizer')
    shutil.copy(CACHE/SFT/'pretrain_source.zip', destination/'pretrain_source.zip')
    (destination/'task_data').symlink_to((CACHE/SFT/'task_data').resolve(), target_is_directory=True)
    for name in FILES:
        shutil.copy(HERE/name, destination/name)
    manifest = {'tag': tag, 'sft_tag': SFT, 'sft_step': step, 'gpus': gpus,
                'command': training_command('/root/nanochat/.venv/bin/python', str(HERE/'opd.py'), args, gpus),
                'implementation_sha256': {name: sha256(HERE/name) for name in FILES},
                'sft_source_sha256': sha256(destination/'pretrain_source.zip'),
                'sft_tokenizer_sha256': sha256(destination/'tokenizer'/'tokenizer.pkl')}
    (destination/'manifest.json').write_text(json.dumps(manifest, indent=2))
    (destination/'status.json').write_text(json.dumps({'status': 'prepared'}))
    volume.commit()


@app.function(image=image, secrets=[secret], volumes={'/vol': volume},
              gpu='H100:2', cpu=12, memory=65536, timeout=21600, retries=0, scaledown_window=2)
def train(tag):
    volume.reload()
    destination = CACHE/tag
    status = json.loads((destination/'status.json').read_text())
    if status['status'] != 'prepared':
        raise ValueError('Run is not prepared')
    status.update(status='running', started_unix=time.time())
    (destination/'status.json').write_text(json.dumps(status))
    volume.commit()
    manifest = json.loads((destination/'manifest.json').read_text())
    try:
        source = restore(destination)
        with (destination/'opd.log').open('w') as stream:
            with subprocess.Popen(manifest['command'], cwd=source,
                env=dict(os.environ, NANOCHAT_BASE_DIR=str(CACHE/SFT), PYTHONPATH=str(source),
                         PYTHONUNBUFFERED='1', A4_MODAL_COMMIT='1', WANDB_DIR=str(destination)),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
                for line in process.stdout:
                    print(line, end='', flush=True)
                    stream.write(line)
                    stream.flush()
                code = process.wait()
            if code:
                raise subprocess.CalledProcessError(code, manifest['command'])
        result = json.loads((destination/'result.json').read_text())
        directory = destination/'chatrl_checkpoints'/tag
        for step in {0, result['best_step'], result['final_step']}:
            names = [f'model_{step:06d}.pt', f'meta_{step:06d}.json']
            names += [f'optim_{step:06d}_rank{r}.pt' for r in range(manifest['gpus'])]
            for name in names:
                if not (directory/name).exists():
                    raise FileNotFoundError(directory/name)
        status.update(status='completed', **result)
    except BaseException as error:
        status.update(status='failed', error=str(error))
        raise
    finally:
        status['ended_unix'] = time.time()
        (destination/'status.json').write_text(json.dumps(status, indent=2))
        volume.commit()
    return status


@app.function(image=image, volumes={'/vol': volume}, gpu='H100:1', cpu=8,
              memory=32768, timeout=21600, retries=0, scaledown_window=2)
def evaluate_selected(tag, step):
    volume.reload()
    validate_tag(tag)
    result = json.loads((CACHE/tag/'result.json').read_text())
    if result['best_step'] != step:
        raise ValueError('Only the validation-selected checkpoint may be evaluated')
    destination = CACHE/'sdpo-eval'/(tag+'-selected')
    destination.mkdir(parents=True, exist_ok=False)
    status = {'status': 'running', 'tag': tag, 'step': step, 'started_unix': time.time()}
    (destination/'status.json').write_text(json.dumps(status))
    volume.commit()
    try:
        selected = json.dumps([['selected', tag, 'chatrl_checkpoints', step]])
        with (destination/'evaluation.log').open('w') as stream:
            with subprocess.Popen(['/root/nanochat/.venv/bin/python', str(HERE/'modal_gsm8k.py'),
                                   '--worker', str(destination), 'selected', selected],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, bufsize=1, env=dict(os.environ, PYTHONUNBUFFERED='1')) as process:
                for line in process.stdout:
                    print(line, end='', flush=True)
                    stream.write(line)
                    stream.flush()
                code = process.wait()
            if code:
                raise subprocess.CalledProcessError(code, 'selected GSM8K evaluation')
        evaluation = json.loads((destination/'results.json').read_text())
        if evaluation['questions'] != 1319 or len(evaluation['models']) != 1:
            raise ValueError('Incomplete selected-checkpoint evaluation')
        shutil.copy(destination/'results.json', CACHE/tag/'selected_test_results.json')
        status['status'] = 'completed'
    except BaseException as error:
        status.update(status='failed', error=str(error))
        raise
    finally:
        status['ended_unix'] = time.time()
        (destination/'status.json').write_text(json.dumps(status, indent=2))
        volume.commit()
    return evaluation


@app.function(image=image, volumes={'/vol': volume}, cpu=.25, memory=1024, timeout=57600)
def pipeline(prefix, smoke_only):
    volume.reload()
    destination = CACHE/'opd-suites'/prefix
    destination.mkdir(parents=True, exist_ok=False)
    def stage(name, **extra):
        volume.reload()
        (destination/'status.json').write_text(json.dumps({'status': name, **extra}, indent=2))
        volume.commit()
    volume.commit()
    stage('smoke')
    try:
        prepare_teacher.remote()
        smoke = prefix+'-smoke'
        smoke_options = options(1, 2)+['--examples-per-step', '16', '--eval-examples', '4',
            '--eval-every', '1', '--save-every', '2', '--no-wandb', '--early-stop-drop', '-1', '--require-update']
        prepare.remote(smoke, smoke_options, 2)
        train.remote(smoke)
    except Exception as error:
        stage('failed', error=str(error))
        raise
    if smoke_only:
        stage('smoke_completed')
        return {'status': 'smoke_completed', 'tag': smoke}
    stage('training')
    runs = [(prefix+'-'+name, weight) for name,weight in [('guidance',0),('anchored',1)]]
    try:
        for tag, weight in runs:
            prepare.remote(tag, options(weight), 2)
    except Exception as error:
        stage('failed', error=str(error))
        raise
    calls = [(tag, train.spawn(tag)) for tag,_ in runs]
    results = {}
    for tag, call in calls:
        try:
            results[tag] = call.get()
        except Exception as error:
            results[tag] = {'status': 'failed', 'error': str(error)}
    stage('evaluating')
    evaluations = [(tag, evaluate_selected.spawn(tag, result['best_step']))
                   for tag, result in results.items() if result.get('status') == 'completed']
    for tag, call in evaluations:
        try:
            results[tag]['evaluation'] = call.get()
        except Exception as error:
            results[tag]['evaluation'] = {'status': 'failed', 'error': str(error)}
    volume.reload()
    (destination/'results.json').write_text(json.dumps(results, indent=2))
    rows = summarize(prefix, CACHE)
    (destination/'summary.json').write_text(json.dumps(rows, indent=2))
    (destination/'opd_results.tex').write_text(latex(rows))
    volume.commit()
    stage('completed' if all(row['test'] for row in rows) else 'failed',
          message='Training, selected-checkpoint test evaluation, and report artifact generation finished')
    return results


@app.local_entrypoint()
def main(prefix: str = 'a4-d20-d32-opd-v1', smoke_only: bool = True):
    validate_tag(prefix)
    call = pipeline.spawn(prefix, smoke_only)
    print(f'Submitted D32 OPD: {call.object_id}; smoke_only={smoke_only}; combined SFT=1123')
