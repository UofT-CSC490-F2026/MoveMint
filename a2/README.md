# A2

[`a2.pdf`](a2.pdf) is the A2 report. The code it describes is at tag
[`a2-final`](https://github.com/UofT-CSC490-F2026/MoveMint/tree/a2-final/a2) (2026-10-24):

```sh
git checkout a2-final
```

That tag includes the A2 model ladder (`a2/models/`) and its build guide (`a2/CLAUDE.md`), which
are not on `main`. The code that is still in use has moved:

| A2 | Now |
|---|---|
| `a2/infra/` | [`infra/`](../infra/) |
| `a2/pipelines/`, `a2/envs/`, `a2/diagrams/`, `a2/demo/` | [`data_pipeline/`](../data_pipeline/) |
| `a2/data/` | [`data/`](../data/) |
| `a2/models/augment.py` | [`data_pipeline/synthetic.py`](../data_pipeline/synthetic.py) |
| `a2/models/` (other files) | Tag `a2-final` only; training is in [`form-analysis-model/`](../form-analysis-model/) |
