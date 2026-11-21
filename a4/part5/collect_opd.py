"""Fetch the OPD pair, then update/rebuild the local report when it finishes."""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prefix', required=True)
    p.add_argument('--watch', action='store_true')
    p.add_argument('--build-report', action='store_true')
    p.add_argument('--timeout-hours', type=float, default=12)
    args = p.parse_args()
    import modal
    from a4.part5.sdpo import validate_tag
    validate_tag(args.prefix)
    workspace = Path(__file__).resolve().parents[2]
    root = workspace/'a4'/'outputs'/'opd-suites'/args.prefix
    root.mkdir(parents=True, exist_ok=True)
    volume = modal.Volume.from_name('nanochat-vol')
    remote = 'nanochat_cache/a4/opd-suites/'+args.prefix+'/'
    started = time.monotonic()
    def fetch(path):
        return b''.join(volume.read_file(path))
    def write(path, data):
        temp = path.with_suffix(path.suffix+'.tmp')
        temp.write_bytes(data)
        temp.replace(path)
    while True:
        try:
            status = json.loads(fetch(remote+'status.json'))
            write(root/'status.json', json.dumps(status, indent=2).encode())
            print(time.strftime('%Y-%m-%d %H:%M:%S'), status, flush=True)
            if status['status'] in {'completed','failed'}:
                for name in ('results.json','summary.json','opd_results.tex'):
                    try:
                        write(root/name, fetch(remote+name))
                    except (FileNotFoundError, modal.exception.NotFoundError):
                        if status['status'] != 'failed':
                            raise
                for variant in ('guidance','anchored'):
                    tag = args.prefix+'-'+variant
                    local = root/tag
                    local.mkdir(exist_ok=True)
                    for name in ('config.json','status.json','result.json','metrics.jsonl','wandb.json','selected_test_results.json'):
                        try:
                            write(local/name, fetch('nanochat_cache/a4/'+tag+'/'+name))
                        except (FileNotFoundError, modal.exception.NotFoundError):
                            pass
                report = workspace/'a4'/'report'
                if (root/'opd_results.tex').exists():
                    write(report/'opd_results.tex', (root/'opd_results.tex').read_bytes())
                else:
                    write(report/'opd_results.tex', b'\\paragraph{External-teacher run status.} The pilot pipeline failed before results were complete. Inspect the suite status and logs.\n')
                if args.build_report:
                    with (root/'latexmk.log').open('w', encoding='utf-8') as log:
                        subprocess.run(['latexmk','-g','-pdf','-interaction=nonstopmode','-halt-on-error',
                                        '-outdir=build','a4.tex'], cwd=report, stdout=log, stderr=subprocess.STDOUT, check=True)
                write(root/'collector_status.json', json.dumps({'status':'completed','suite_status':status['status'],
                                                               'report_built':args.build_report}, indent=2).encode())
                return
        except (FileNotFoundError, modal.exception.NotFoundError):
            print('Waiting for suite artifacts', flush=True)
        except Exception as error:
            print(type(error).__name__, str(error), flush=True)
            if not args.watch:
                raise
        if not args.watch:
            return
        if time.monotonic()-started > args.timeout_hours*3600:
            raise TimeoutError('Collector reached its monitoring time limit')
        time.sleep(60)


if __name__ == '__main__':
    # Make package imports work when invoked by path, including a hidden watcher.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    main()
