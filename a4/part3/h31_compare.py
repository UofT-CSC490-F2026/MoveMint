"""H3.1 verdict: a4-rl-stoptoken vs a4-rl-baseline-r2 (and the 8-GPU a4-rl-baseline), per HYPOTHESES.md.

Primary: eval abort share (no answer line, not truncated), paired by problem, at steps 180, 240, 300.
Rule (amendment 2026-11-18): supported if >= 14 points below r2 at all three steps AND below the 8-GPU baseline at
180 and 240 with CI excluding 0; falsified if not lower than r2 (diff >= 0 or CI includes 0) at >= 2 of the steps;
otherwise inconclusive. Secondary: 8-sample accuracy, truncation, length, text after the answer line, abort types.

Run from a4/part3:
  python h31_compare.py --new outputs/a4-rl-stoptoken --out figures/h31_compare.md \
      --fig ../report/figures/part3/stoptoken.png --format outputs/a4-rl-format
"""
import argparse
import os

import numpy as np
import pandas as pd

from analyze_rl import ending, read_jsonl

T = 0.14
STEPS = [180, 240, 300]


def paired(a, b, n=10000, seed=0):
    a, b = a.align(b, join="inner")
    d = (b - a).to_numpy()
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return d.mean(), np.percentile(boots, 2.5), np.percentile(boots, 97.5)


def ci(m, lo, hi):
    return f"{100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}]"


def per_problem(ev, step, col):
    return ev[ev.step == step].groupby("example_idx")[col].mean()


def prep(ev):
    ev = ev.copy()
    ev["has_marker"] = ev.has_marker.astype(bool)
    ev["truncated"] = ev.truncated.astype(bool)
    ev["abort"] = ~ev.has_marker & ~ev.truncated
    tail = ev.response.map(lambda r: r.split("####", 1)[1].split("\n", 1)[1].strip() if "####" in r and "\n" in r.split("####", 1)[1] else "")
    ev["text_after_answer"] = ev.has_marker & (tail.str.len() > 0)
    ev["end"] = [ending(r, m, t) for r, m, t in zip(ev.response, ev.has_marker, ev.truncated)]
    return ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", default="outputs/a4-rl-stoptoken")
    ap.add_argument("--r2", default="outputs/a4-rl-baseline-r2")
    ap.add_argument("--b8", default="outputs/a4-rl-baseline")
    ap.add_argument("--out", default="figures/h31_compare.md")
    ap.add_argument("--fig", default="", help="optional report figure, e.g. ../report/figures/part3/stoptoken.png")
    ap.add_argument("--format", default="", help="optional Part 4 format run to overlay on the figure")
    ap.add_argument("--pstop", default="figures/h31_pstop_history.csv", help="W&B history of p_stop_* (stop-token run)")
    args = ap.parse_args()
    new, r2, b8 = (prep(read_jsonl(os.path.join(d, "eval_rank*.jsonl"))) for d in (args.new, args.r2, args.b8))
    steps = sorted(set(new.step) & set(r2.step))
    L = ["# H3.1: a4-rl-stoptoken vs baselines (eval: 400 problems x 8 samples)\n",
         "| step | abort new | abort r2 | new - r2 | abort 8-GPU | new - 8-GPU | acc new | acc r2 | acc new - r2 | trunc new | tokens new / r2 | text after answer new / r2 |",
         "|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|"]
    res = {}
    for s in steps:
        an, ar = per_problem(new, s, "abort"), per_problem(r2, s, "abort")
        d = paired(ar, an)
        if s in set(b8.step):
            ab = per_problem(b8, s, "abort"); d8 = paired(ab, an); b8s, d8s = f"{ab.mean():.3f}", ci(*d8)
        else:
            d8, b8s, d8s = None, "--", "--"
        res[s] = (d, d8)
        acn, acr = per_problem(new, s, "is_correct"), per_problem(r2, s, "is_correct")
        n_, r_ = new[new.step == s], r2[r2.step == s]
        L.append(f"| {s} | {an.mean():.3f} | {ar.mean():.3f} | {ci(*d)} | {b8s} | {d8s} | {acn.mean():.3f} | {acr.mean():.3f} | "
                 f"{ci(*paired(acr, acn))} | {n_.truncated.mean():.3f} | {n_.num_tokens.mean():.0f} / {r_.num_tokens.mean():.0f} | "
                 f"{n_.text_after_answer.mean():.3f} / {r_.text_after_answer.mean():.3f} |")

    # Verdict
    have = [s for s in STEPS if s in res]
    L.append("")
    if len(have) < len(STEPS):
        L.append(f"Verdict pending: steps {sorted(set(STEPS) - set(have))} not yet evaluated.")
    else:
        big = all(res[s][0][0] <= -T for s in STEPS)
        b8_ok = all(res[s][1] is not None and res[s][1][2] < 0 for s in (180, 240))
        not_lower = sum(1 for s in STEPS if res[s][0][0] >= 0 or res[s][0][2] >= 0)
        if big and b8_ok:
            v = "SUPPORTED"
        elif not_lower >= 2:
            v = "FALSIFIED"
        else:
            why = [f"step {s}: {100 * res[s][0][0]:+.1f} vs r2" for s in STEPS if res[s][0][0] > -T]
            v = "INCONCLUSIVE (not >= 14 points below r2 at every step: " + "; ".join(why) + ")"
        L.append(f"**Verdict (pre-registered rule, T = 14 points): {v}.**")

    # Abort types at the last common step
    s = steps[-1]
    L += [f"\n## How samples end at step {s} (share of all eval samples)\n", "| ending | new | r2 |", "|:--|--:|--:|"]
    for e in sorted(set(new.end) | set(r2.end)):
        L.append(f"| {e} | {(new[new.step == s].end == e).mean():.3f} | {(r2[r2.step == s].end == e).mean():.3f} |")

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    open(args.out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    if args.fig:
        plot(args, new, r2, b8)


def abort_share(ev):
    """Eval abort share per step with a 95% interval from the spread of per-problem means (problems are the unit)."""
    pp = ev.groupby(["step", "example_idx"]).abort.mean().groupby("step")
    return pp.mean(), 1.96 * pp.std() / np.sqrt(pp.size())


def train_abort(ro, width=20):
    """Training-rollout abort share (no answer line, not truncated) per `width`-step window."""
    a = ~ro.has_marker.astype(bool) & ~ro.truncated.astype(bool)
    return a.groupby((ro.step // width) * width).mean()


def plot(args, new, r2, b8):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 8.5, "axes.titlesize": 9, "axes.labelsize": 8.5, "legend.fontsize": 8,
                         "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False})
    runs = [("baseline (4 GPUs)", r2, args.r2, "#6c757d", "-"), ("baseline rerun (8 GPUs)", b8, args.b8, "#adb5bd", "--"),
            ("stop token trained", new, args.new, "#d62828", "-")]
    if args.format:
        runs.append(("format reward (Part 4)", prep(read_jsonl(os.path.join(args.format, "eval_rank*.jsonl"))),
                     args.format, "#e07a5f", ":"))
    fig, axes = plt.subplots(1, 3, figsize=(8, 2.8))
    last = max(new.step)
    for label, ev, path, c, ls in runs:
        m, half = abort_share(ev[ev.step <= last])
        axes[0].errorbar(m.index, m.values, yerr=half.values, color=c, ls=ls, marker="o", ms=3.5, capsize=2, lw=1.5,
                         label=label)
        ta = train_abort(read_jsonl(os.path.join(path, "rollouts_rank*.jsonl")))
        ta = ta[ta.index < last]  # windows that end by the last eval step
        axes[1].plot(ta.index + 10, ta.values, color=c, ls=ls, lw=1.5)
    axes[0].set(title="Eval: abort share", xlabel="RL step", ylabel="share of eval samples", xticks=range(0, last + 1, 60))
    axes[1].set(title="Training rollouts: abort share", xlabel="RL step (20-step windows)", xticks=range(0, last + 1, 60))
    ps = pd.read_csv(args.pstop).sort_values("step")
    for col, lab, c in [("p_stop_at_abort", "where the model aborts", "#d62828"),
                        ("p_stop_after_answer", "after an answer line", "#264653")]:
        y = ps.set_index("step")[col].rolling(20, min_periods=1).mean()
        axes[2].plot(y.index, y.values, color=c, lw=1.5, label=lab)
    axes[2].set(title="Stop-token run: P(end token)", xlabel="RL step", yscale="log", xticks=range(0, last + 1, 60))
    axes[2].legend(loc="lower left", fontsize=7)
    for ax in axes:
        ax.grid(alpha=0.3)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=len(l), bbox_to_anchor=(0.5, 0.0), fontsize=7.5)
    fig.tight_layout(rect=(0, 0.09, 1, 1))
    os.makedirs(os.path.dirname(args.fig) or ".", exist_ok=True)
    fig.savefig(args.fig, dpi=250); plt.close(fig)
    print(f"wrote {args.fig}")


if __name__ == "__main__":
    main()
