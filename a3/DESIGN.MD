# Intro
- Reference a3.pdf (in this directory) for project specifications
- We are using Modal for GPUs

# Code Structure
- Maintain one configurable source tree at `a3/nanochat`, based on upstream commit `92d63d4`.
- Architecture options are flags with baseline defaults: `peri_ln=False`, `rope_pattern="R"`, `qk_norm=True`.
- `a3/run.py` selects a workflow (`--experiment baseline|part4`), optional variant, and local or Modal execution.
- Run a temporary source copy and save the executed source archive, digest, arguments, logs, and timestamped output.
- `--patch` remains a legacy CLI alias for `--experiment`; runtime Git patch application is removed.
- `a3/nanochat_modal.py` provides the shared Part 2 staged pipeline and retains its existing volume/checkpoint names.
- Keep experiment rationale in `experiments/`; executable model, training, and eval code belongs in `nanochat/`.
- Checkpoint metadata must retain every architecture option through training, resume, SFT, and inference.
