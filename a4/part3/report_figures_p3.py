"""Part 3 report figures, styled to match Part 4 (compare_errors.py): print-width sizes, legends outside the data,
horizontal tick labels, answer-line notation. Numbers are computed exactly as in compare_original.py / analyze_rl.py;
those scripts still write the full per-run diagnostic set.

  python report_figures_p3.py --log-dir outputs/a4-rl-baseline-r2 --out ../report/figures/part3

Outputs: compare_original.png, format_vs_reasoning.png (eval-set factorisation + non-integer aborts), solve_rate.png
(accuracy by number of reference steps and by topic, with problems per bin), error_mix.png (outcome classes of
training rollouts over training, as in Part 4, and eval problems by samples correct at the first and last eval).
"""
import argparse
import os

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analyze_rl import ending, has_nonint_output, load_gsm8k, problem_features, read_jsonl, smooth
from compare_errors import COARSE_ORDER, COLORS as COARSE_COLORS, SHORT, categorise
from compare_original import pass_at_k

HERE = os.path.dirname(os.path.abspath(__file__))
OURS, KARPATHY = "#3d85c6", "#8e6bbf"
PHASES = {"early": "#c6dbef", "middle": "#6baed6", "late": "#08519c"}
plt.rcParams.update({"font.size": 8.5, "axes.titlesize": 9, "axes.labelsize": 8.5, "legend.fontsize": 8,
                     "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False})


def legend_below(fig, handles, labels, ncol):
    fig.legend(handles, labels, loc="lower center", ncol=ncol, bbox_to_anchor=(0.5, 0.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--reference", default=os.path.join(HERE, "reference", "karpathy_d20speed_digitized.csv"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "report", "figures", "part3"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    ev = read_jsonl(os.path.join(args.log_dir, "eval_rank*.jsonl"))
    ro = read_jsonl(os.path.join(args.log_dir, "rollouts_rank*.jsonl"))
    ref = pd.read_csv(args.reference)
    kref = {m: g.set_index("step").value for m, g in ref.groupby("metric")}

    # 1. Ours vs Karpathy's d20speed
    fig, axes = plt.subplots(1, 3, figsize=(8, 2.9))
    reward = ro.groupby("step").reward.mean()
    axes[0].plot(reward.index, reward.values, color=OURS, alpha=0.18, lw=0.8)
    axes[0].plot(reward.index, reward.rolling(20, min_periods=1).mean(), color=OURS, lw=1.6, label="ours")
    axes[0].plot(kref["reward_smoothed"].index, kref["reward_smoothed"].values, "o--", ms=3.5, color=KARPATHY,
                 label="Karpathy d20 walkthrough run (read off chart)")
    axes[0].set(title="Training reward", ylabel="mean reward (training rollouts)")
    for ax, k in zip(axes[1:], (1, 8)):
        o = pass_at_k(ev, k)
        ax.errorbar(o.index, o.value, yerr=1.96 * o.se, marker="o", ms=3.5, capsize=2, color=OURS, lw=1.6)
        ax.plot(kref[f"pass@{k}"].index, kref[f"pass@{k}"].values, "o--", ms=3.5, color=KARPATHY)
        ax.set(title=f"Eval pass@{k}", ylabel=f"pass@{k} (400 test problems)")
    for ax in axes:
        ax.set(xlabel="RL step", xticks=range(0, 421, 120)); ax.grid(alpha=0.3)
    h, l = axes[0].get_legend_handles_labels()
    legend_below(fig, h, l, 2)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(os.path.join(args.out, "compare_original.png"), dpi=250); plt.close(fig)

    # 2. Answer line vs correctness on the eval set, and aborts after non-integer calculator results
    ev = ev.copy()
    ev["ending"] = [ending(r, m, t) for r, m, t in zip(ev.response, ev.has_marker, ev.truncated)]
    g = ev.groupby("step")
    stopped = ev.ending.str.startswith("stopped").groupby(ev.step).mean()
    curves = [("accuracy", g.is_correct.mean(), "-", "o"),
              (r"$P(\mathrm{ans})$: answer line written", g.has_marker.mean(), "-", "o"),
              (r"$P(\mathrm{correct}\mid\mathrm{ans})$", ev[ev.has_marker].groupby("step").is_correct.mean(), "-", "o"),
              ("stopped early, no answer line", stopped, "--", "x")]
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.1), gridspec_kw={"width_ratios": [1.35, 1]})
    for (lab, y, ls, mk), c in zip(curves, ["#264653", "#e76f51", "#2a9d8f", "#9c6644"]):
        axes[0].plot(y.index, y.values, ls=ls, marker=mk, ms=4, lw=1.6, color=c, label=lab)
    axes[0].set(title="Eval set: answer line vs correctness", xlabel="RL step", ylabel="share of eval samples",
                xticks=range(0, 421, 60))
    axes[0].grid(alpha=0.3)
    axes[0].legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2)

    third = (ro.step.max() + 1) / 3
    r = ro.assign(phase=pd.cut(ro.step, [-1, third, 2 * third, 10**6], labels=list(PHASES)),
                  nonint=ro.response.map(has_nonint_output))
    t = r.groupby(["nonint", "phase"], observed=True).has_marker.mean()
    for flag, lab, c in [(False, "all calculator results integer", "#264653"),
                         (True, "some result non-integer", "#e76f51")]:
        axes[1].plot(t.loc[flag].index.astype(str), t.loc[flag].values, marker="o", ms=4, lw=1.6, color=c, label=lab)
    axes[1].set(title="Training rollouts: answer line written", xlabel="training phase (thirds)",
                ylabel=r"$P(\mathrm{ans})$", ylim=(0.45, 1.0))
    axes[1].grid(alpha=0.3)
    axes[1].legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=1)
    fig.tight_layout()
    fig.savefig(os.path.join(args.out, "format_vs_reasoning.png"), dpi=250); plt.close(fig)

    # 3. Rollout accuracy by number of reference steps and by keyword topic, per phase
    problems = problem_features(load_gsm8k("train"))
    r = r.merge(problems[["example_idx", "ref_steps", "topic"]], on="example_idx")
    r["steps"] = r.ref_steps.clip(upper=6).map(lambda s: "6+" if s >= 6 else str(s))
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.0), gridspec_kw={"width_ratios": [1, 1.25]})
    for ax, col, title, order in [
            (axes[0], "steps", "By reference calculator steps", ["1", "2", "3", "4", "5", "6+"]),
            (axes[1], "topic", "By keyword topic", ["counting/other", "money", "time/rate", "geometry/units",
                                                     "fraction/ratio", "age", "percent"])]:
        acc = r.groupby([col, "phase"], observed=True).correct.mean().unstack().reindex(order)
        # 95% intervals over problems: a problem's 16 samples are dependent, so the unit is the problem
        per_problem = r.groupby([col, "phase", "example_idx"], observed=True).correct.mean()
        se = per_problem.groupby(level=[0, 1], observed=True).agg(lambda v: v.std(ddof=1) / np.sqrt(len(v)))
        ci = (1.96 * se).unstack().reindex(order)
        x = np.arange(len(order)); w = 0.27
        for i, ph in enumerate(PHASES):
            ax.bar(x + (i - 1) * w, acc[ph].values, w, color=PHASES[ph], label=ph, yerr=ci[ph].values,
                   error_kw={"lw": 0.6, "capsize": 1.5, "ecolor": "0.35"})
        # Problems per bin (each training problem is seen once, so each third holds different problems)
        n = r.groupby(col).example_idx.nunique().reindex(order)
        ax.set_xticks(x, [o.replace("geometry/units", "geom./units").replace("/", "/\n") + f"\nn={n[o]}"
                          for o in order], fontsize=6.5)
        ax.set(title=title, ylabel="rollout accuracy" if col == "steps" else "")
        ax.grid(axis="y", alpha=0.3)
    axes[0].set_xlabel("steps in the reference solution")
    h, l = axes[0].get_legend_handles_labels()
    legend_below(fig, h, [f"{x} third of training" for x in l], 3)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(os.path.join(args.out, "solve_rate.png"), dpi=250); plt.close(fig)
    print("by reference steps:\n", r.groupby(["steps", "phase"], observed=True).correct.mean().unstack().round(3))
    print("by topic:\n", r.groupby(["topic", "phase"], observed=True).correct.mean().unstack().round(3))

    # 4. Outcome mix of training rollouts over training (Part 4's coarse classes), and per-problem solve counts on the
    #    eval set at the first and last eval (sharpening vs expansion)
    pmap = problems.set_index("example_idx").to_dict("index")
    cat = categorise(ro.drop(columns=[c for c in ("components",) if c in ro]).assign(
        correct=ro["correct"] if "correct" in ro else ro["reward"]), pmap, "correct")
    window = (cat.step // 20) * 20
    mix = pd.crosstab(window, cat.outcome, normalize="index").reindex(columns=COARSE_ORDER).fillna(0)
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.1), gridspec_kw={"width_ratios": [1.35, 1]})
    axes[0].stackplot(mix.index + 10, mix.T.to_numpy(), colors=COARSE_COLORS,
                      labels=[SHORT[c].replace("\n", " ") for c in COARSE_ORDER], alpha=0.95)
    axes[0].set(title="Training rollouts: outcome of every sample", xlabel="RL step (20-step windows)",
                ylabel="share of all samples", xlim=(0, mix.index.max() + 20), ylim=(0, 1), xticks=range(0, 421, 120))
    first, last = ev.step.min(), ev[ev.step > 0].step.max()
    k = ev[ev.step.isin([first, last])].groupby(["step", "example_idx"]).is_correct.sum().unstack(0)
    counts = pd.DataFrame({s: k[s].value_counts().reindex(range(9), fill_value=0) for s in (first, last)})
    x = np.arange(9)
    for i, (s, c) in enumerate([(first, "#c6dbef"), (last, "#08519c")]):
        axes[1].bar(x + (i - 0.5) * 0.4, counts[s].values, 0.4, color=c, label=f"step {s}")
        for xi, v in zip(x, counts[s].values):
            axes[1].text(xi + (i - 0.5) * 0.4, v + 4, str(v), ha="center", fontsize=6)
    axes[1].set(title="Eval set: problems by samples correct", xlabel="correct samples out of 8",
                ylabel="problems (of 400)", xticks=x)
    axes[1].grid(axis="y", alpha=0.3)
    axes[1].legend(loc="upper right")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=4, bbox_to_anchor=(0.32, 0.0), fontsize=7, handlelength=1.0)
    fig.tight_layout(rect=(0, 0.13, 1, 1))
    fig.savefig(os.path.join(args.out, "error_mix.png"), dpi=250); plt.close(fig)
    print("outcome mix, first and last windows:\n", mix.iloc[[0, -1]].round(3).T)
    print("eval problems by correct-of-8:\n", counts.T)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
