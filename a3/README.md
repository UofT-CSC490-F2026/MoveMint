# Running A3

Run these PowerShell commands from the repository root. Requires Python 3.11 and Git.

## Setup (once)

```powershell
python -m venv a3/.venv
a3/.venv/Scripts/python.exe -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu
a3/.venv/Scripts/python.exe -m pip install -r a3/requirements-local.txt
```

## Run locally

Quick check using synthetic data:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 -- --smoke-test
```

Run Part 4, downloading data and preparing the tokenizer on first use:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 -- --prepare-data
```

Omit `--prepare-data` on later runs. Local CPU execution is the default.

Customize the training budget:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 -- --short-steps 10000 --long-steps 2500
```

Options before `--` configure the runner; options after it configure the experiment.

Edit Part 4 scripts in `a3/experiments/part4/scripts/`; `a3/experiments/part4/part4.patch` holds changes to upstream files. The runner snapshots both into each run's output and copies them into the temporary checkout.

- `--patch baseline`: run unmodified upstream training; pass training options after `--`.
- `--dry-run`: preview the command without starting a run.
- `--patch part4 -- --preflight-only`: validate prepared data, tokenizer, model and eval sample without training; add `--prepare-data` if needed. On Modal, use `--gpu none` for CPU preparation.
- `--data-dir PATH` / `--output-dir PATH`: change local cache/output locations.
- `--help`: show runner options; `--patch part4 -- --help` shows Part 4 options.

## Run on Modal

```powershell
a3/.venv/Scripts/python.exe -m pip install modal
a3/.venv/Scripts/python.exe -m modal setup
a3/.venv/Scripts/python.exe -m modal token info
a3/.venv/Scripts/python.exe a3/run.py --patch part4 --target modal --gpu L4 --timeout 1800 -- --smoke-test
```

After the smoke test succeeds, run with real data:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 --target modal --gpu L4 --timeout 7200 -- --prepare-data --short-steps 10000 --long-steps 2500 --eval-docs 128 --eval-scan-docs 10000
```

Local logs and results go to `a3/outputs/TIMESTAMP_PATCH/`; checkpoints go to
`a3/cache/base_checkpoints/`. Modal stores artifacts in the `movemint-a3` volume
and prints a download command when finished.
