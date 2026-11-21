"""Download a completed matching-limit evaluation, including per-question evidence."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time

import modal


def collect(tag, output):
    if not tag or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in tag):
        raise ValueError('Invalid suite tag')
    volume = modal.Volume.from_name('nanochat-vol')
    prefix = f'nanochat_cache/a4/matched-eval/{tag}'

    def read(name):
        return b''.join(volume.read_file(f'{prefix}/{name}'))

    status_bytes = read('status.json')
    status = json.loads(status_bytes)
    if status['status'] != 'completed' or status['smoke']:
        raise ValueError(f'Full suite is not completed: {status}')
    results_bytes = read('results.json')
    results = json.loads(results_bytes)
    evidence = {'status.json': status_bytes, 'results.json': results_bytes}
    for evaluation in results['evaluations']:
        model = evaluation['models'][0]
        label = model['label']
        for name in ['status.json', 'results.json', 'provenance.json', f'{label}.json']:
            evidence[f'{label}/{name}'] = read(f'{label}/{name}')
        rows = json.loads(evidence[f'{label}/{label}.json'])
        if [row['index'] for row in rows] != list(range(1319)):
            raise ValueError(f'Incomplete coverage: {label}')
        if sum(row['correct'] for row in rows) != model['correct']:
            raise ValueError(f'Incorrect aggregate: {label}')
    for name, data in evidence.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(json.dumps(results, indent=2))
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--build-report', action='store_true')
    parser.add_argument('--timeout-hours', type=float, default=2)
    args = parser.parse_args()
    output = args.out or Path(__file__).resolve().parents[1] / 'outputs' / 'matched-eval' / args.tag
    output.mkdir(parents=True, exist_ok=True)
    collector_status = {'status': 'running', 'tag': args.tag, 'started_unix': time.time()}
    status_path = output / 'collector_status.json'
    status_path.write_text(json.dumps(collector_status, indent=2))
    try:
        if args.watch:
            volume = modal.Volume.from_name('nanochat-vol')
            deadline = time.monotonic() + args.timeout_hours * 3600
            while True:
                status = json.loads(b''.join(volume.read_file(
                    f'nanochat_cache/a4/matched-eval/{args.tag}/status.json')))
                print(json.dumps(status), flush=True)
                if status['status'] == 'completed':
                    break
                if status['status'] == 'failed':
                    raise RuntimeError(f'Evaluation failed: {status}')
                if time.monotonic() >= deadline:
                    raise TimeoutError('Evaluation did not complete before the collection deadline')
                time.sleep(30)
        results = collect(args.tag, output)
        if args.build_report:
            from matched_eval_report import render
            report = Path(__file__).resolve().parents[1] / 'report'
            fragment = report / 'matched_comparison.tex'
            temporary = fragment.with_suffix('.tex.tmp')
            temporary.write_text(render(results), encoding='utf-8')
            temporary.replace(fragment)
            with (output / 'latexmk.log').open('w', encoding='utf-8') as log:
                subprocess.run(['latexmk', '-g', '-pdf', '-interaction=nonstopmode',
                                '-halt-on-error', '-outdir=build', 'a4.tex'],
                               cwd=report, stdout=log, stderr=subprocess.STDOUT, check=True)
            shutil.copy2(report / 'build' / 'a4.pdf', report.parent / 'A4.pdf')
        collector_status['status'] = 'completed'
    except BaseException as error:
        collector_status.update(status='failed', error=str(error))
        raise
    finally:
        collector_status['ended_unix'] = time.time()
        status_path.write_text(json.dumps(collector_status, indent=2))
