"""
A4 Part 3: our RL run vs Karpathy's original d20speed run, plus a paired before/after test.

Usage:
    python compare_original.py --log-dir outputs/a4-rl-baseline-r2 --out figures

Karpathy's curves (nanochat discussion #1 publishes only the chart, no values) are digitised from figures/karpathy_rl.png into reference/karpathy_d20speed_digitized.csv
(values read off a screenshot, about +-0.001 for pass@k and +-0.005 for reward; say so in the report).
His pass@8 panel is plotted against wall-clock minutes; its 8 vertices are the 8 evals (every 60 steps), so
they are mapped to steps in order.

Outputs: compare_original.png (absolute curves), compare_original_gain.png (gain over step 0),
compare_original.md (tables + paired bootstrap on the fixed 400-problem eval set).
"""

import argparse
import glob
import json
import os

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))


def read_jsonl(pattern):
    return pd.DataFrame([json.loads(l) for p in sorted(glob.glob(pattern)) for l in open(p, encoding="utf-8") if l.strip()])


def pass_at_k(ev, k):
    """Same definition as chat_rl.py's logged pass@k: any of the first k samples correct."""
    per = ev[ev.sample_idx < k].groupby(["step", "example_idx"]).is_correct.max()
    g = per.groupby("step")
    return pd.DataFrame({"value": g.mean(), "se": g.std(ddof=1) / np.sqrt(g.size())})


def paired_bootstrap(a, b, n=10000, seed=0):
    """Mean of b - a over problems, with a 95% bootstrap CI (resampling problems)."""
    d = (b - a).to_numpy()
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return d.mean(), np.percentile(boots, 2.5), np.percentile(boots, 97.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--name", default="ours")
    ap.add_argument("--reference", default=os.path.join(HERE, "reference", "karpathy_d20speed_digitized.csv"))
    ap.add_argument("--out", default="figures")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    ev = read_jsonl(os.path.join(args.log_dir, "eval_rank*.jsonl"))
    ro = read_jsonl(os.path.join(args.log_dir, "rollouts_rank*.jsonl"))
    ref = pd.read_csv(args.reference)
    kref = {m: g.set_index("step").value for m, g in ref.groupby("metric")}
    ours = {1: pass_at_k(ev, 1), 8: pass_at_k(ev, 8)}
    reward = ro.groupby("step").reward.mean()

    # Absolute curves
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    axes[0].plot(reward.index, reward.values, color="C0", alpha=0.2)
    axes[0].plot(reward.index, reward.rolling(20, min_periods=1).mean(), color="C0", label=f"{args.name} (20-step mean)")
    axes[0].plot(kref["reward_smoothed"].index, kref["reward_smoothed"].values, "o--", color="C4", label="Karpathy d20speed (W&B-smoothed, digitised)")
    axes[0].set(title="training reward (= rollout accuracy)", xlabel="step")
    for ax, k in zip(axes[1:], (1, 8)):
        o = ours[k]
        ax.errorbar(o.index, o.value, yerr=1.96 * o.se, marker="o", capsize=3, color="C0", label=f"{args.name} (95% CI)")
        ax.plot(kref[f"pass@{k}"].index, kref[f"pass@{k}"].values, "o--", color="C4", label="Karpathy d20speed (digitised)")
        ax.set(title=f"eval pass@{k} (400 test problems, temp 1.0)", xlabel="step")
    for ax in axes:
        ax.legend(fontsize=8); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(os.path.join(args.out, "compare_original.png"), dpi=150); plt.close(fig)

    # Gain over step 0 (our SFT start is weaker, so compare improvements, not levels)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    for ax, k in zip(axes, (1, 8)):
        o, kr = ours[k].value, kref[f"pass@{k}"]
        ax.plot(o.index, o - o.iloc[0], "o-", color="C0", label=args.name)
        ax.plot(kr.index, kr - kr.iloc[0], "o--", color="C4", label="Karpathy d20speed")
        ax.set(title=f"pass@{k} gain over step 0", xlabel="step"); ax.legend(fontsize=8); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(os.path.join(args.out, "compare_original_gain.png"), dpi=150); plt.close(fig)

    # Tables
    t = pd.DataFrame({
        "ours pass@1": ours[1].value, "ours pass@1 SE": ours[1].se, "Karpathy pass@1": kref["pass@1"],
        "ours pass@8": ours[8].value, "ours pass@8 SE": ours[8].se, "Karpathy pass@8": kref["pass@8"],
    })
    lines = ["# Our run vs Karpathy's d20speed", "",
             "In-training eval: 400 test problems, temp 1.0. Karpathy's values are digitised from a screenshot.", "",
             t.to_markdown(floatfmt=".3f"), "",
             f"Mean training reward, steps 0-19 vs 447-466: ours {reward.iloc[:20].mean():.3f} -> {reward.iloc[-20:].mean():.3f}; "
             f"Karpathy (smoothed) {kref['reward_smoothed'].iloc[0]:.3f} -> {kref['reward_smoothed'].iloc[-1]:.3f}.", ""]

    # Paired before/after on the same 400 problems: per-problem accuracy over its 8 samples
    per = ev.groupby(["example_idx", "step"]).is_correct.mean().unstack()
    lines += ["## Paired test on the fixed eval set (per-problem accuracy over 8 samples, bootstrap over problems)", "",
              "| comparison | mean difference | 95% CI | problems better / worse / same |", "|---|---|---|---|"]
    first = per.columns.min()
    for later in [s for s in (240, per.columns.max()) if s in per.columns]:
        d, lo, hi = paired_bootstrap(per[first], per[later])
        diff = per[later] - per[first]
        lines.append(f"| step {first} -> {later} | {d:+.3f} | [{lo:+.3f}, {hi:+.3f}] | "
                     f"{(diff > 0).sum()} / {(diff < 0).sum()} / {(diff == 0).sum()} |")
    lines += ["", "The greedy full-test eval (chat_eval) only prints totals, so it cannot be paired without re-running it "
              "with per-problem output."]
    with open(os.path.join(args.out, "compare_original.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
