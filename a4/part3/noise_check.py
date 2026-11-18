"""Run-to-run noise in the abort rate, from two runs with identical settings (H3.1 pre-launch check).

a4-rl-baseline (8xH100, preempted after step 240's eval) and a4-rl-baseline-r2 (4xH100) used the same SFT
checkpoint, problem order and sampling seeds; they differ only in floating-point reduction order. Any gap between
them in the abort rate is therefore noise that the paired bootstrap over problems does not capture.

Eval: abort share (no answer line, not truncated) of the 400 x 8 eval samples at each common step, paired by problem.
Training: no-answer share of training rollouts per 20-step window (same problems and seeds at each step).

Run from a4/part3:
  python noise_check.py --a outputs/a4-rl-baseline --b outputs/a4-rl-baseline-r2 --out figures/noise_check.md
"""
import argparse
import os

import numpy as np
import pandas as pd

from analyze_rl import read_jsonl


def paired(a, b, n=10000, seed=0):
    d = (b - a).to_numpy()
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return d.mean(), np.percentile(boots, 2.5), np.percentile(boots, 97.5)


def aborts(df):
    return (~df.has_marker.astype(bool)) & (~df.truncated.astype(bool))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True, help="log dir of the first run (e.g. the preempted 8-GPU baseline)")
    ap.add_argument("--b", required=True, help="log dir of the second run (e.g. a4-rl-baseline-r2)")
    ap.add_argument("--out", default="figures/noise_check.md")
    args = ap.parse_args()
    na, nb = os.path.basename(args.a.rstrip("/")), os.path.basename(args.b.rstrip("/"))

    ea = read_jsonl(os.path.join(args.a, "eval_rank*.jsonl"))
    eb = read_jsonl(os.path.join(args.b, "eval_rank*.jsonl"))
    steps = sorted(set(ea.step) & set(eb.step))
    L = [f"# Run-to-run noise: {na} vs {nb}\n", "## Eval abort share (no answer line, not truncated), paired by problem\n",
         f"| step | {na} | {nb} | {nb} - {na} (points, 95% CI) | identical samples? |", "|--:|--:|--:|--:|:--|"]
    gaps = []
    for s in steps:
        a = ea[ea.step == s].assign(x=lambda d: aborts(d)).groupby("example_idx").x.mean()
        b = eb[eb.step == s].assign(x=lambda d: aborts(d)).groupby("example_idx").x.mean()
        a, b = a.align(b, join="inner")
        m, lo, hi = paired(a, b)
        same = (ea[ea.step == s].sort_values(["example_idx", "sample_idx"]).response.tolist()
                == eb[eb.step == s].sort_values(["example_idx", "sample_idx"]).response.tolist())
        if s > 0:
            gaps.append(abs(m))
        L.append(f"| {s} | {a.mean():.3f} | {b.mean():.3f} | {100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}] | {'yes' if same else 'no'} |")
    L.append(f"\nLargest gap after step 0: {100 * max(gaps):.1f} points." if gaps else "")

    ra = read_jsonl(os.path.join(args.a, "rollouts_rank*.jsonl"))
    rb = read_jsonl(os.path.join(args.b, "rollouts_rank*.jsonl"))
    last = min(ra.step.max(), rb.step.max())
    L += ["\n## Training rollouts: no-answer share per 20-step window (same problems and seeds)\n",
          f"| steps | {na} | {nb} | gap (points) |", "|:--|--:|--:|--:|"]
    for w in range(0, last + 1, 20):
        sa = ra[(ra.step >= w) & (ra.step < w + 20)]
        sb = rb[(rb.step >= w) & (rb.step < w + 20) & (rb.step <= last)]
        if len(sa) and len(sb):
            pa, pb = (~sa.has_marker.astype(bool)).mean(), (~sb.has_marker.astype(bool)).mean()
            L.append(f"| {w}-{min(w + 19, last)} | {pa:.3f} | {pb:.3f} | {100 * (pb - pa):+.1f} |")

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    open(args.out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
