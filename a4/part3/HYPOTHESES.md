# HYPOTHESES.md — pre-registered predictions

Write each entry **before** the runs it predicts, then commit and push. For Part 5 this is graded:
the commit timestamp must predate the launch time recorded in `RUNS.md`. Never edit an entry after its
run starts. Add a dated "Outcome" line instead.

Template:
```
## H<part>.<n> — <short name>   (written YYYY-MM-DD, by <name>)
Claim:
Mechanism (with citation):
Prediction (metric, direction, magnitude, at which step, vs which baseline):
Falsified if:
Runs: <run names>
Outcome (filled after): <result, CI, supported / not supported>
```

## H3.1 — RL sharpens rather than expands (example, edit before committing)
Claim: GSM8K RL mainly raises pass@1 toward the SFT model's pass@8 ceiling.
Mechanism: with 0/1 rewards and mean-only advantage, only groups with ≥1 correct sample give gradient,
so RL reinforces answers the model can already produce (DAPO; Dr. GRPO; Karpathy's "pass@8 >> pass@1").
Prediction: in-training pass@1 rises by ≥2 points by step 467 while pass@8 rises by less in relative terms;
% zero-variance groups stays above 50%.
Falsified if: pass@8 rises as much as pass@1 in relative terms, or zero-variance groups < 30% throughout.
Runs: rl-baseline

## H5.1 — (Part 5, to write before launch)
