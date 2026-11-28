"""Named training presets shared by the local runner and Modal pipeline.

Architecture flags remain available directly after run.py's -- separator.
"""

VARIANTS = {
    "baseline": [],
    "final": ["--peri-ln", "--rope-pattern=RRRN"],
    "peri-ln": ["--peri-ln"],
    "baseline-lr04": ["--matrix-lr=0.04"],
    "peri-ln-lr04": ["--peri-ln", "--matrix-lr=0.04"],
    "no-qknorm": ["--no-qk-norm"],
    "rnope": ["--rope-pattern=RRRN"],
    "rnope-swa": ["--rope-pattern=RRRN", "--no-qk-norm"],
    "peri-ln-rnope-swa": ["--peri-ln", "--rope-pattern=RRRN", "--no-qk-norm"],
}
