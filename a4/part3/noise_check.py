"""Run-to-run noise in the abort rate, from two runs with identical settings (H3.1 pre-launch check).

a4-rl-baseline (8xH100, preempted after step 240's eval) and a4-rl-baseline-r2 (4xH100) used the same SFT
checkpoint, problem order and sampling seeds; they differ only in floating-point reduction order. Any gap between
them in the abort rate is therefore noise that the paired bootstrap over problems does not capture.

Eval: abort share (no answer line, not truncated) of the 400 x 8 eval samples at each common step, paired by problem.
Training: no-answer share of training rollouts per 20-step window (same problems and seeds at each step).
Added for the report (Parts 3-4), after the H3.1 amendment; the two tables above are unchanged:
  - eval: 8-sample accuracy, P(####) and every Part 4 outcome class (compare_errors.COARSE_ORDER), paired by problem;
  - training: abort, small-slip and text/calculator-mismatch shares of wrong rollouts by phase;
  - with --step0-runs: how many step-0 eval samples each run shares with --b (same SFT checkpoint and seeds).

Run from a4/part3:
  python noise_check.py --a outputs/a4-rl-baseline --b outputs/a4-rl-baseline-r2 --out figures/noise_check.md \
      --step0-runs outputs/a4-rl-format outputs/a4-rl-process outputs/a4-rl-combined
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


def report_extras(args, na, nb, ea, eb, ra, rb, steps, last):
    """Run-to-run gaps for every metric the report compares across runs (Parts 3-4)."""
    from analyze_rl import load_gsm8k, problem_features
    from compare_errors import COARSE_ORDER, categorise, load_rollouts

    def pmap(split):
        return problem_features(load_gsm8k(split)).set_index("example_idx").to_dict("index")

    def per_problem(df, s, f):
        return df[df.step == s].assign(x=f).groupby("example_idx").x.mean()

    later = [s for s in steps if s > 0]
    test = pmap("test")
    ca = categorise(ea[ea.step.isin(later)], test, "is_correct")
    cb = categorise(eb[eb.step.isin(later)], test, "is_correct")
    metrics = [("8-sample accuracy", lambda d: d.is_correct.astype(float)),
               ("P(####)", lambda d: d.has_marker.astype(float))]
    metrics += [(f"share: {c}", (lambda c: lambda d: (d.outcome == c).astype(float))(c)) for c in COARSE_ORDER if c != "correct"]
    L = [f"\n## Eval: every compared metric, {nb} - {na} (points, paired bootstrap over problems, 95% CI)\n",
         "Outcome shares are of all 400 x 8 samples, as in Part 4's mistake table.\n",
         "| metric | " + " | ".join(f"step {s}" for s in later) + " | largest gap |",
         "|:--|" + "--:|" * (len(later) + 1)]
    for name, f in metrics:
        cells, big = [], 0.0
        for s in later:
            a, b = per_problem(ca, s, f), per_problem(cb, s, f)
            a, b = a.align(b, join="inner")
            m, lo, hi = paired(a, b)
            big = max(big, abs(m))
            cells.append(f"{100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}]")
        L.append(f"| {name} | " + " | ".join(cells) + f" | {100 * big:.1f} |")
    L.append(f"\nLevels at step {later[-1]} ({na} / {nb}): " + "; ".join(
        f"{n} {per_problem(ca, later[-1], f).mean():.3f} / {per_problem(cb, later[-1], f).mean():.3f}" for n, f in metrics))

    train = pmap("train")
    L += [f"\n## Training rollouts: shares of wrong rollouts by phase (steps <= {last}, same problems and seeds)\n",
          f"| phase | abort ({na}) | abort ({nb}) | small slips ({na}) | small slips ({nb}) | text/calculator mismatch ({na}) | text/calculator mismatch ({nb}) |",
          "|:--|--:|--:|--:|--:|--:|--:|"]
    wrong = {}
    for n, path in [(na, args.a), (nb, args.b)]:
        r = load_rollouts(path)
        r = r[(r.step <= last) & (r.correct != 1)]
        wrong[n] = categorise(r, train, "correct")
    for lo, hi in [(0, 59), (60, 179), (180, last)]:
        row = []
        for key in ["abort", "slips", "mismatch"]:
            for n in (na, nb):
                w = wrong[n][(wrong[n].step >= lo) & (wrong[n].step <= hi)]
                x = {"abort": w.outcome == "no answer line (abort)",
                     "slips": w.outcome.str.startswith("small slips"),
                     "mismatch": w.fine == "arithmetic error (wrong sum in text, not calculator)"}[key]
                row.append(f"{x.mean():.3f}")
        L.append(f"| {lo}-{hi} | " + " | ".join(row) + " |")

    if args.step0_runs:
        def step0(path):
            e = read_jsonl(os.path.join(path, "eval_rank*.jsonl"))
            e = e[e.step == 0]
            return dict(zip(zip(e.example_idx, e.sample_idx), e.response))
        ref = step0(args.b)
        L += [f"\n## Step-0 eval samples identical to {nb} (same SFT checkpoint, problem order and sampling seeds)\n",
              "| run | identical samples | step-0 accuracy |", "|:--|--:|--:|",
              f"| {na} | {sum(ref.get(k) == v for k, v in step0(args.a).items())}/{len(ref)} | "
              f"{ea[ea.step == 0].is_correct.mean():.3f} |"]
        for path in args.step0_runs:
            o = step0(path)
            acc = read_jsonl(os.path.join(path, "eval_rank*.jsonl")).query("step == 0").is_correct.mean()
            L.append(f"| {os.path.basename(path.rstrip('/'))} | {sum(ref.get(k) == v for k, v in o.items())}/{len(ref)} | {acc:.3f} |")
        L.append(f"\n{nb} step-0 accuracy: {eb[eb.step == 0].is_correct.mean():.3f}.")
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True, help="log dir of the first run (e.g. the preempted 8-GPU baseline)")
    ap.add_argument("--b", required=True, help="log dir of the second run (e.g. a4-rl-baseline-r2)")
    ap.add_argument("--out", default="figures/noise_check.md")
    ap.add_argument("--step0-runs", nargs="*", default=[], help="other runs to compare with --b on step-0 eval samples")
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

    L += report_extras(args, na, nb, ea, eb, ra, rb, steps, last)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    open(args.out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
