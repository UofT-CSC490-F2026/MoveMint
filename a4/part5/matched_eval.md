# Matching the RL and SDPO evaluation protocol

The earlier RL scores used 512 new tokens, while the SDPO scores used 256.
Those scores cannot resolve a matched-decoding comparison by themselves.

`modal_matched_eval.py` evaluates four saved checkpoints using the existing
`modal_gsm8k.worker` implementation and the original SFT run's archived source:

| Label | Checkpoint |
| --- | --- |
| sft | original SFT, step 467 |
| rl | a4-rl-baseline-r2, step 466 (final checkpoint after 467 batches) |
| sdpo20 | original-SFT SDPO, batch 20 |
| sdpo40 | original-SFT SDPO, stopped batch 40 |

All use the same 1,319 GSM8K test questions, original tokenizer, prompt template,
verifier, greedy decoding, one sample, 256 new tokens, no feedback, and H100
inference. No training is performed. Four independent one-GPU functions run in
parallel. The four-question smoke suite must pass before the full suite.
The runner saves source, tokenizer, evaluator and checkpoint hashes alongside
individual responses, correctness, and paired outcome counts. The suite checks
complete question coverage and matching source/tokenizer hashes before marking
the results complete.

From the repository root:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_matched_eval.py --tag original-matched-256-smoke-v1 --smoke
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_matched_eval.py --tag original-matched-256-v1
```

Results are written under
`nanochat-vol:nanochat_cache/a4/matched-eval/<tag>/`.
Use a new tag for a rerun; existing results are never overwritten.
The full suite's Modal app is `ap-YX37dJD5X1Qz5GB0wFaSzF`.

To collect the full per-question evidence and rebuild the report when all four
evaluations finish:

```powershell
a4/.venv/Scripts/python.exe -X utf8 a4/part5/collect_matched_eval.py --tag original-matched-256-v1 --watch --build-report
```

The collector refuses incomplete or smoke results, checks the aggregate counts
against all per-question records, and writes the report comparison only from
matching 256-token scores. It forces a LaTeX rebuild so the newly generated
comparison is included, then copies the PDF to `a4/report/a4.pdf`.

The shaped-reward RL checkpoints are in teammates' Modal workspaces and are
not available in the current workspace. Their historical 512-token scores
must not be inserted into the matched 256-token comparison table.
