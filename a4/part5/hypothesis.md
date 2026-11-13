# Part Five: successful-peer SDPO hypothesis

We predict that successful-peer SDPO will improve GSM8K greedy accuracy by
**1–5 percentage points over the starting SFT checkpoint**, but finish within
**2 percentage points of the separate RL baseline**, potentially below it.
Because nanochat is relatively weak, successful peers may be scarce and its
ability to learn from them limited. A stronger external model supplying feedback
or corrected solutions may therefore produce larger gains in a future experiment.
These ranges are predictions to test, not measured results or confidence intervals.

We will train with SDPO directly from an SFT checkpoint, without prior RL or an
additional RL reward loss, then compare its results against the separate RL run.
We will measure GSM8K accuracy, successful-peer availability, generated tokens,
and training time. We predict that replacing peer solutions with outcome-only
feedback will reduce accuracy by **0–2 percentage points relative to full SDPO**.
We will also compare 8 versus 16 attempts per question, expecting 16 to increase
successful-peer availability at greater generation cost. Each comparison will
use the same SFT initialization and evaluation settings; compute costs will be
reported alongside accuracy.
