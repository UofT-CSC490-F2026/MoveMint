"""Part 4: compare reward-variant runs with the baseline on the fixed 400-problem eval set.

Implements the pre-registered analysis plan in HYPOTHESES.md: per-problem accuracy over 8 samples, paired bootstrap
over problems against the baseline at a matched step (420, with 240 as a mid-run check), P(####), P(correct | ####),
accuracy on problems with >= 3 reference steps, and a paired greedy comparison where per-problem files exist.

  python compare_runs.py --baseline outputs/a4-rl-baseline-r2 --run outputs/a4-rl-format --run outputs/a4-rl-process \
      --out figures/part4
"""
import argparse
import glob
import os

import numpy as np
import pandas as pd

from analyze_rl import load_gsm8k, problem_features, read_jsonl
from compare_original import paired_bootstrap


def load_eval(log_dir):
    return read_jsonl(os.path.join(log_dir, "eval_rank*.jsonl"))


def load_greedy(log_dir, sub="greedy_rl"):
    files = glob.glob(os.path.join(log_dir, sub, "GSM8K_rank*.jsonl"))
    if not files:
        return None
    return read_jsonl(os.path.join(log_dir, sub, "GSM8K_rank*.jsonl")).set_index("index").passed.sort_index()


def per_problem(ev, step, col="is_correct"):
    return ev[ev.step == step].groupby("example_idx")[col].mean()


def step_table(ev, hard):
    g = ev.groupby("step")
    t = pd.DataFrame({
        "acc (8 samples)": g.is_correct.mean(),
        "P(####)": g.has_marker.mean(),
        "P(correct | ####)": ev[ev.has_marker].groupby("step").is_correct.mean(),
        "acc, >=3 ref steps": ev[ev.example_idx.isin(hard)].groupby("step").is_correct.mean(),
        "pass@8": ev.groupby(["step", "example_idx"]).is_correct.max().groupby("step").mean(),
        "mean tokens": g.num_tokens.mean(),
        "tool calls": g.num_tool_calls.mean(),
        "truncated": g.truncated.mean(),
    })
    return t


def rollout_table(ro):
    grp = ro.groupby(["step", "rank", "example_idx"])
    zero = (grp.reward.nunique() == 1).groupby("step").mean()
    g = ro.groupby("step")
    t = pd.DataFrame({"reward": g.reward.mean(), "train acc": g.correct.mean(), "P(####)": g.has_marker.mean(),
                      "zero-signal groups": zero, "mean tokens": g.num_tokens.mean(),
                      "tool calls": g.num_tool_calls.mean()})
    bins = pd.cut(t.index, [-1, 59, 239, 419, 10**6], labels=["0-59", "60-239", "240-419", "420-466"])
    return t.groupby(bins, observed=True).mean()


def fmt_ci(m, lo, hi):
    return f"{100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}]"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--run", action="append", required=True)
    ap.add_argument("--steps", type=int, nargs="+", default=[240, 420])
    ap.add_argument("--out", default="figures/part4")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    problems = problem_features(load_gsm8k("test"))
    hard = set(problems[problems.ref_steps >= 3].example_idx)

    names = [os.path.basename(p.rstrip("/")) for p in [args.baseline] + args.run]
    evals = {n: load_eval(p) for n, p in zip(names, [args.baseline] + args.run)}
    base = names[0]
    hard_eval = hard & set(evals[base].example_idx)
    lines = [f"# Part 4 comparison (baseline: {base})", "",
             f"Eval set: {evals[base].example_idx.nunique()} problems x 8 samples, temp 1.0; "
             f"{len(hard_eval)} have >= 3 reference steps. Differences are run - baseline in points, "
             "paired bootstrap over problems, 95% CI.", ""]

    for n in names:
        lines += [f"## {n}: eval set by step", "", step_table(evals[n], hard).to_markdown(floatfmt=".3f"), ""]

    rows = []
    for step in args.steps:
        b = per_problem(evals[base], step)
        bm = per_problem(evals[base], step, "has_marker")
        for n in names[1:]:
            r = per_problem(evals[n], step).reindex(b.index)
            rm = per_problem(evals[n], step, "has_marker").reindex(b.index)
            assert r.notna().all(), f"{n}: eval problems differ from the baseline's at step {step}"
            h = [i for i in b.index if i in hard]
            rows.append({"step": step, "run": n,
                         "baseline acc": b.mean(), "run acc": r.mean(),
                         "d acc": fmt_ci(*paired_bootstrap(b, r)),
                         "d P(####)": fmt_ci(*paired_bootstrap(bm, rm)),
                         "d acc, >=3 ref steps": fmt_ci(*paired_bootstrap(b.loc[h], r.loc[h]))})
    lines += ["## Paired differences vs baseline", "", pd.DataFrame(rows).to_markdown(index=False, floatfmt=".3f"), ""]

    if len(names) > 2:
        rows = []
        for step in args.steps:
            for i in range(1, len(names)):
                for j in range(i + 1, len(names)):
                    a, c = per_problem(evals[names[i]], step), per_problem(evals[names[j]], step)
                    rows.append({"step": step, "pair": f"{names[j]} - {names[i]}", "d acc": fmt_ci(*paired_bootstrap(a, c))})
        lines += ["## Paired differences between runs", "", pd.DataFrame(rows).to_markdown(index=False), ""]

    greedy = {n: load_greedy(p) for n, p in zip(names, [args.baseline] + args.run)}
    have = [n for n in names if greedy[n] is not None]
    lines += ["## Greedy full-test accuracy (step-466 checkpoint)", ""]
    for n in have:
        lines.append(f"- {n}: {int(greedy[n].sum())}/{len(greedy[n])} = {100 * greedy[n].mean():.2f}%")
    missing = [n for n in names if greedy[n] is None]
    if missing:
        lines.append(f"- no per-problem greedy file for: {', '.join(missing)} (pairing with these is not possible yet)")
    lines.append("")
    rows = []
    for i in range(len(have)):
        for j in range(i + 1, len(have)):
            a, c = greedy[have[i]], greedy[have[j]].reindex(greedy[have[i]].index)
            only_a, only_c = int(((a == 1) & (c == 0)).sum()), int(((a == 0) & (c == 1)).sum())
            from scipy.stats import binomtest
            p = binomtest(only_c, only_a + only_c, 0.5).pvalue if only_a + only_c else 1.0
            rows.append({"pair": f"{have[j]} - {have[i]}", "d greedy": fmt_ci(*paired_bootstrap(a, c)),
                         f"only first right": only_a, "only second right": only_c, "McNemar exact p": round(p, 4)})
    if rows:
        lines += [pd.DataFrame(rows).to_markdown(index=False), ""]

    lines += ["## Training rollouts by phase (mean over steps)", ""]
    for n, p in zip(names, [args.baseline] + args.run):
        ro = read_jsonl(os.path.join(p, "rollouts_rank*.jsonl"))
        if "correct" not in ro:
            ro["correct"] = ro["reward"]  # baseline logs predate the components field
        lines += [f"### {n}", "", rollout_table(ro).to_markdown(floatfmt=".3f"), ""]

    path = os.path.join(args.out, "compare_runs.md")
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    print("\n".join(lines))
    print(f"\nwrote {path}")


if __name__ == "__main__":
    main()
