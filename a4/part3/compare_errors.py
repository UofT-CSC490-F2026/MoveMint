"""Part 4: compare mistake types across reward runs, audit reward hacking, and build the summary table.

Complements compare_runs.py (accuracy, paired tests). Uses the same rule-based categories as analyze_rl.py
(`error_category`), grouped into a few coarse classes so the runs can be compared side by side.

  python compare_errors.py --baseline outputs/a4-rl-baseline-r2 --run outputs/a4-rl-format \
      --run outputs/a4-rl-process --run outputs/a4-rl-combined --rerun outputs/a4-rl-baseline --out figures/part4

Outputs (in --out):
  curves_by_run.png            eval set by step: accuracy, answer-line rate, accuracy given an answer line (95% bands,
                               bootstrap over problems)
  errors_by_run.png            eval set (400 problems x 8 samples): share of all samples per outcome class, steps 240 and 420
  mistakes_forest.png          change in each outcome class vs the baseline (95% CI), with the gap between two identical
                               baseline runs shaded (needs --rerun)
  error_transitions.png        per problem: dominant outcome in the baseline vs in each run (step 420)
  solve_transitions.png        per problem: solved k/8 in the baseline vs in each run (step 420)
  nonint_by_run.png            training rollouts: answer-line rate after integer vs non-integer calculator results
  hacking_audit.png            training rollouts per step: accuracy, shaped bonus earned by wrong samples, length, tool calls
  compare_errors.md            tables behind every figure, hacking flags and examples, the Part 4 summary table
"""
import argparse
import json
import os
import re

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analyze_rl import error_category, has_nonint_output, load_gsm8k, problem_features, read_jsonl, smooth
from compare_original import paired_bootstrap

# Fine categories (analyze_rl.error_category) -> coarse outcome classes, in display order.
COARSE_ORDER = ["correct", "no answer line (abort)", "truncated", "stopped at an intermediate step", "wrong setup",
                "other wrong reasoning", "small slips (arithmetic, sign, scale, format)"]
SHORT = {"correct": "correct", "no answer line (abort)": "no answer line", "truncated": "truncated",
         "stopped at an intermediate step": "stopped at an\nintermediate", "wrong setup": "wrong setup",
         "other wrong reasoning": "other wrong\nreasoning", "small slips (arithmetic, sign, scale, format)": "small slips"}
TICK = {"correct": "correct", "no answer line (abort)": "abort", "truncated": "trunc.",
        "stopped at an intermediate step": "interm.", "wrong setup": "setup",
        "other wrong reasoning": "other", "small slips (arithmetic, sign, scale, format)": "slips"}
COLORS = ["#2a9d8f", "#e76f51", "#f4a261", "#e9c46a", "#264653", "#8d99ae", "#b5838d"]
RUN_COLORS = {"baseline": "#6c757d", "format": "#e07a5f", "process": "#3d85c6", "combined": "#2a9d8f"}

plt.rcParams.update({"font.size": 8.5, "axes.titlesize": 9, "axes.labelsize": 8.5, "legend.fontsize": 8, "axes.spines.top": False, "axes.spines.right": False,
                     "legend.frameon": False})


def coarse(fine):
    if fine == "correct":
        return "correct"
    if fine.startswith("no ####"):
        return "no answer line (abort)"
    if fine.startswith("truncated"):
        return "truncated"
    if fine.startswith("wrong setup"):
        return "wrong setup"
    if fine == "stopped at an intermediate step":
        return "stopped at an intermediate step"
    if fine in ("wrong reasoning (other)", "no calculator use (wrong reasoning)", "copied a number from the question",
                "close (within 10%)"):
        return "other wrong reasoning"
    return "small slips (arithmetic, sign, scale, format)"


def categorise(df, pmap, correct_col):
    fine = [("correct" if r[correct_col] == 1 else error_category(r, pmap[r["example_idx"]]))
            for r in df.to_dict("records")]
    return df.assign(fine=fine, outcome=[coarse(f) for f in fine])


def dominant(labels):
    """Most frequent outcome of one problem's samples; ties go to the class listed first in COARSE_ORDER."""
    c = labels.value_counts()
    top = c[c == c.max()].index
    return min(top, key=COARSE_ORDER.index)


def fmt_ci(m, lo, hi):
    return f"{100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}]"


def short(name):
    return name.replace("a4-rl-", "").replace("-r2", "")


def color(name):
    return RUN_COLORS.get(short(name))


def legend_below(fig, ax, ncol):
    h, l = ax.get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=ncol, bbox_to_anchor=(0.5, 0.0))


def heatmap(ax, m, cmap, xlabels, ylabels):
    """Counts in each cell, coloured by the share of the row, so off-diagonal moves stay visible next to a large
    diagonal (rows are baseline classes of very different sizes)."""
    a = m.to_numpy()
    share = a / np.maximum(a.sum(axis=1, keepdims=True), 1)
    ax.imshow(share, cmap=cmap, vmin=0, vmax=1)
    for (i, j), v in np.ndenumerate(a):
        ax.text(j, i, v, ha="center", va="center", fontsize=7, color="white" if share[i, j] > 0.5 else "black")
    ax.set_xticks(range(a.shape[1]), xlabels, fontsize=7)
    ax.set_yticks(range(a.shape[0]), ylabels, fontsize=7)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)


def bootstrap_band(ev, col, given=None, n=1000, seed=0):
    """Per step: mean of `col` (over samples where `given` is true, if set) and a 95% interval from resampling
    problems, since the 8 samples of one problem are not independent."""
    rng = np.random.default_rng(seed)
    out = {}
    for s, e in ev.groupby("step"):
        mask = e[given].astype(float) if given else pd.Series(1.0, index=e.index)
        num = (e[col].astype(float) * mask).groupby(e.example_idx).sum().to_numpy()
        den = mask.groupby(e.example_idx).sum().to_numpy()
        idx = rng.integers(0, len(num), (n, len(num)))
        boots = num[idx].sum(axis=1) / np.maximum(den[idx].sum(axis=1), 1)
        out[s] = (num.sum() / den.sum(), *np.percentile(boots, [2.5, 97.5]))
    return pd.DataFrame(out, index=["mean", "lo", "hi"]).T


def run_gap(base_ev, rerun_ev, steps, classes):
    """Largest |paired difference| between two runs with identical settings, per outcome class, over `steps`:
    the run-to-run variation that a bootstrap over problems does not capture."""
    gaps = {}
    for c in classes:
        d = []
        for s in steps:
            b = base_ev[base_ev.step == s].assign(x=lambda e: e.outcome == c).groupby("example_idx").x.mean()
            r = rerun_ev[rerun_ev.step == s].assign(x=lambda e: e.outcome == c).groupby("example_idx").x.mean()
            b, r = b.align(r, join="inner")
            d.append(abs((r - b).mean()))
        gaps[c] = max(d)
    return gaps


def load_rollouts(path):
    ro = read_jsonl(os.path.join(path, "rollouts_rank*.jsonl"))
    if "correct" not in ro:  # baseline logs predate the components field
        ro["correct"] = ro["reward"]
    if "components" not in ro:
        ro["components"] = [{"correct": c} for c in ro.correct]
    ro["components"] = ro.components.map(lambda c: c if isinstance(c, dict) else {})
    ro["bonus"] = ro.reward - ro.correct
    ro["process_credit"] = ro.components.map(lambda c: c.get("process", 0.0))
    ro["format_credit"] = ro.components.map(lambda c: c.get("format", 0.0))
    return ro


def greedy_result(path):
    """(correct, total) of the final greedy GSM8K eval: per-problem files if present, else eval_rl.log."""
    if os.path.isdir(os.path.join(path, "greedy_rl")) and os.listdir(os.path.join(path, "greedy_rl")):
        g = read_jsonl(os.path.join(path, "greedy_rl", "GSM8K_rank*.jsonl"))
        return int(g.passed.sum()), len(g)
    log = os.path.join(path, "eval_rl.log")
    if os.path.exists(log):
        m = re.findall(r"GSM8K accuracy: ([\d.]+)%", open(log, encoding="utf-8").read())
        if m:
            return round(float(m[-1]) / 100 * 1319), 1319
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--run", action="append", required=True)
    ap.add_argument("--steps", type=int, nargs="+", default=[240, 420])
    ap.add_argument("--late-from", type=int, default=240, help="first step of the 'late' rollout phase")
    ap.add_argument("--usd-per-h100-hour", type=float, default=4.10,
                    help="rough estimate only; the report uses metered costs from costs/modal_costs.md")
    ap.add_argument("--rerun", default="", help="a run with the baseline's settings (e.g. outputs/a4-rl-baseline), "
                    "used for the run-to-run band in mistakes_forest.png and the rollout check")
    ap.add_argument("--out", default="figures/part4")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    paths = [args.baseline] + args.run
    names = [os.path.basename(p.rstrip("/")) for p in paths]
    base, step = names[0], max(args.steps)
    test = problem_features(load_gsm8k("test"))
    pmap_test = test.set_index("example_idx").to_dict("index")
    train = problem_features(load_gsm8k("train"))
    pmap_train = train.set_index("example_idx").to_dict("index")

    lines = [f"# Part 4: mistake types, reward-hacking audit and summary (baseline: {base})", "",
             "Outcome classes group the rule-based categories of `analyze_rl.error_category`: "
             "'no answer line' = the three 'no ####' categories; 'other wrong reasoning' = wrong reasoning (other), "
             "no calculator use, copied a number, close (within 10%); 'small slips' = arithmetic error in text, sign, "
             "unit/scale, numerically-equal format mismatch, unparseable. Shares are of **all** samples, so a fall in "
             "one class is not an artefact of a smaller wrong-sample denominator.", ""]

    # ------------------------------------------------------------------ eval set: curves and outcome classes per run
    evals = {}
    fig, axes = plt.subplots(1, 3, figsize=(8, 2.9))
    panels = [("Accuracy", "mean over 8 samples"), ("Answer-line rate", r"$P(\mathrm{ans})$"),
              ("Accuracy given an answer line", r"$P(\mathrm{correct}\mid\mathrm{ans})$")]
    for n, p in zip(names, paths):
        ev = read_jsonl(os.path.join(p, "eval_rank*.jsonl"))
        ys = [bootstrap_band(ev, "is_correct"), bootstrap_band(ev, "has_marker"),
              bootstrap_band(ev, "is_correct", given="has_marker")]
        for ax, y in zip(axes, ys):
            ax.fill_between(y.index, y.lo, y.hi, color=color(n), alpha=0.12, lw=0)
            ax.plot(y.index, y["mean"], marker="o", ms=3.5, lw=1.5, color=color(n), label=short(n))
        evals[n] = categorise(ev[ev.step.isin(args.steps + [0])], pmap_test, "is_correct")
    rerun_ev = None
    if args.rerun:
        rev = read_jsonl(os.path.join(args.rerun, "eval_rank*.jsonl"))
        bev_all = read_jsonl(os.path.join(args.baseline, "eval_rank*.jsonl"))
        common = sorted((set(rev.step) & set(bev_all.step)) - {0})  # step 0 is before any update
        rerun_ev = categorise(rev[rev.step.isin(common)], pmap_test, "is_correct")
        base_common = categorise(bev_all[bev_all.step.isin(common)], pmap_test, "is_correct")
    for ax, (title, ylab) in zip(axes, panels):
        ax.set(title=title, xlabel="RL step", ylabel=ylab, xticks=range(0, 421, 120))
        ax.grid(alpha=0.3)
    legend_below(fig, axes[0], len(names))
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    fig.savefig(os.path.join(args.out, "curves_by_run.png"), dpi=250); plt.close(fig)

    fig, axes = plt.subplots(1, len(args.steps), figsize=(3.9 * len(args.steps), 3.4), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, s in zip(axes, args.steps):
        shares = pd.DataFrame({short(n): evals[n][evals[n].step == s].outcome.value_counts(normalize=True)
                               for n in names}).reindex(COARSE_ORDER).fillna(0).T
        shares.rename(columns=lambda c: SHORT[c].replace("\n", " ")).plot.bar(
            stacked=True, ax=ax, color=COLORS, rot=0, legend=False, width=0.7)
        ax.set(title=f"Step {s}", xlabel="")
        lines += [f"## Eval set, step {s}: share of all samples per outcome class", "",
                  shares.T.to_markdown(floatfmt=".3f"), ""]
    axes[0].set_ylabel("share of all eval samples")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=len(l), bbox_to_anchor=(0.5, 0.0), fontsize=7, handlelength=1.0,
               columnspacing=0.8)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(os.path.join(args.out, "errors_by_run.png"), dpi=250); plt.close(fig)

    deltas = {}  # (step, run, class) -> (mean, lo, hi)
    for s in args.steps:
        rows = []
        bev = evals[base][evals[base].step == s]
        for n in names[1:]:
            rev = evals[n][evals[n].step == s]
            for c in COARSE_ORDER:
                b = bev.assign(x=bev.outcome == c).groupby("example_idx").x.mean()
                r = rev.assign(x=rev.outcome == c).groupby("example_idx").x.mean().reindex(b.index)
                deltas[s, n, c] = paired_bootstrap(b, r)
                rows.append({"run": short(n), "class": c, "d (points)": fmt_ci(*deltas[s, n, c])})
        t = pd.DataFrame(rows).pivot(index="class", columns="run", values="d (points)").reindex(COARSE_ORDER)
        lines += [f"Paired change vs baseline at step {s} (run - baseline, points of all samples, bootstrap over "
                  "problems, 95% CI):", "", t.to_markdown(), ""]

    # Hardware-matched pair: format and process ran on the same GPUs with identical step-0 samples, so their difference
    # is free of the hardware change (report, Part 4 Setup). Abort = no answer line and not truncated.
    pair = [n for n in names if short(n) in ("format", "process")]
    if len(pair) == 2:
        fe, pe = (read_jsonl(os.path.join(paths[names.index(n)], "eval_rank*.jsonl"))
                  .assign(abort=lambda e: ~e.has_marker.astype(bool) & ~e.truncated.astype(bool)) for n in pair)
        rows = []
        for s in sorted(set(fe.step) & set(pe.step)):
            row = {"step": s}
            for col, lab in (("abort", "abort"), ("is_correct", "accuracy")):
                p_ = pe[pe.step == s].groupby("example_idx")[col].mean()
                f_ = fe[fe.step == s].groupby("example_idx")[col].mean().reindex(p_.index)
                row[f"{lab} format / process"] = f"{f_.mean():.3f} / {p_.mean():.3f}"
                row[f"{lab} format - process"] = fmt_ci(*paired_bootstrap(p_, f_))
            rows.append(row)
        lines += ["## Hardware-matched pair: format - process on the eval set (same GPUs, identical step-0 samples)", "",
                  "Points of all eval samples, paired bootstrap over problems, 95% CI.", "",
                  pd.DataFrame(rows).to_markdown(index=False), ""]

    # Forest plot: change in each outcome class vs the baseline at the last step, with the run-to-run band
    classes = [c for c in COARSE_ORDER if c != "truncated"]
    gaps = run_gap(base_common, rerun_ev, common, classes) if rerun_ev is not None else {}
    if gaps:
        lines += [f"Run-to-run gap (largest |difference| between {base} and {os.path.basename(args.rerun.rstrip('/'))}"
                  f" over steps {common}, points of all samples): "
                  + "; ".join(f"{c} {100 * g:.1f}" for c, g in gaps.items()), ""]
    fig, ax = plt.subplots(figsize=(6.5, 3.3))
    offs = np.linspace(-0.22, 0.22, len(names) - 1)
    for i, c in enumerate(classes):
        if c in gaps:
            ax.add_patch(plt.Rectangle((-100 * gaps[c], i - 0.38), 200 * gaps[c], 0.76, color="#dee2e6", lw=0,
                                       label="gap between two identical baseline runs" if i == 0 else None))
        for o, n in zip(offs, names[1:]):
            m, lo, hi = deltas[step, n, c]
            ax.errorbar(100 * m, i + o, xerr=[[100 * (m - lo)], [100 * (hi - m)]], fmt="o", ms=4, capsize=2,
                        color=color(n), label=short(n) if i == 0 else None)
    ax.axvline(0, color="black", lw=0.8)
    ax.set_yticks(range(len(classes)), [SHORT[c].replace("\n", " ") for c in classes])
    ax.invert_yaxis()
    ax.set_xlabel(f"change vs baseline at step {step} (points of all eval samples, 95% interval)")
    ax.grid(axis="x", alpha=0.3)
    ax.legend(loc="lower center", bbox_to_anchor=(0.45, -0.42), ncol=len(names), fontsize=7.5)
    fig.tight_layout()
    fig.savefig(os.path.join(args.out, "mistakes_forest.png"), dpi=250); plt.close(fig)

    fine = pd.DataFrame({short(n): evals[n][(evals[n].step == step) & (evals[n].fine != "correct")]
                        .fine.value_counts(normalize=True) for n in names}).fillna(0)
    lines += [f"Fine categories at step {step}, share of wrong samples:", "",
              fine.sort_values(short(base), ascending=False).to_markdown(floatfmt=".3f"), ""]

    # ------------------------------------------------------------------ per-problem transitions
    def per_problem(n):
        e = evals[n][evals[n].step == step]
        return e.groupby("example_idx").outcome.agg(dominant), e.groupby("example_idx").is_correct.sum()

    b_dom, b_k = per_problem(base)
    bins, labels = [-1, 0, 2, 5, 8], ["0/8", "1–2", "3–5", "6–8"]
    k_runs = len(names) - 1
    fig_e, ax_e = plt.subplots(1, k_runs, figsize=(2.65 * k_runs, 2.75), squeeze=False)
    fig_s, ax_s = plt.subplots(1, k_runs, figsize=(2.65 * k_runs, 2.3), squeeze=False)
    lines += [f"## Per-problem transitions at step {step} (rows: baseline, columns: run)", "",
              "Dominant outcome = the most frequent class among a problem's 8 samples (ties go to the class listed first).", ""]
    # Same axes for every run; drop classes that dominate fewer than 3 problems in every run (e.g. truncated).
    present = [c for c in COARSE_ORDER if max((per_problem(n)[0] == c).sum() for n in names) >= 3]
    for i, n in enumerate(names[1:]):
        r_dom, r_k = per_problem(n)
        m = pd.crosstab(b_dom, r_dom.reindex(b_dom.index)).reindex(index=present, columns=present).fillna(0).astype(int)
        ax = ax_e[0, i]
        heatmap(ax, m, "Blues", [TICK[c] for c in present], [TICK[c] for c in present] if i == 0 else [])
        ax.set_title(f"{short(n)} vs baseline")
        ax.set_xlabel(f"{short(n)}: dominant outcome")
        if i == 0:
            ax.set_ylabel("baseline: dominant outcome")
        lines += [f"### {short(n)}: dominant outcome", "", m.to_markdown(), ""]

        k = pd.crosstab(pd.cut(b_k, bins, labels=labels), pd.cut(r_k.reindex(b_k.index), bins, labels=labels)) \
            .reindex(index=labels, columns=labels).fillna(0).astype(int)
        ax = ax_s[0, i]
        heatmap(ax, k, "Greens", labels, labels if i == 0 else [])
        ax.set_xlabel(f"{short(n)}: correct of 8")
        if i == 0:
            ax.set_ylabel("baseline: correct of 8")
        up, down = int(np.triu(k.to_numpy(), 1).sum()), int(np.tril(k.to_numpy(), -1).sum())
        lines += [f"### {short(n)}: solved k of 8", "", k.to_markdown(), "",
                  f"Problems that moved up a bucket: {up}; down a bucket: {down}; same bucket: {len(b_k) - up - down}.", ""]
    for f, fname in [(fig_e, "error_transitions.png"), (fig_s, "solve_transitions.png")]:
        f.tight_layout(); f.savefig(os.path.join(args.out, fname), dpi=250, bbox_inches="tight"); plt.close(f)

    # Same problem across runs: problems the baseline never solves at step 420 but every other run solves >= 3/8
    ks = {n: per_problem(n)[1] for n in names}
    gained = [i for i in b_k.index if b_k[i] == 0 and all(ks[n].get(i, 0) >= 3 for n in names[1:])]
    lost = [i for i in b_k.index if b_k[i] >= 5 and all(ks[n].get(i, 8) <= 1 for n in names[1:])]
    lines += [f"## Same problem across runs (step {step})", "",
              f"{len(gained)} problems are 0/8 in the baseline and >= 3/8 in every other run; {len(lost)} go the other "
              "way (>= 5/8 in the baseline, <= 1/8 in every other run). One sample per run (the first by sample index):", ""]
    for i in (gained[:2] + lost[:1]):
        lines += [f"- problem {i} (ref **{pmap_test[i]['ref']}**): {pmap_test[i]['question']}".replace("\n", " ")]
        for n in names:
            e = evals[n][(evals[n].step == step) & (evals[n].example_idx == i)].sort_values("sample_idx").iloc[0]
            lines += [f"  - {short(n)} ({ks[n][i]}/8 correct; this sample: {e.fine}): `"
                      + e.response.replace("\n", " ").replace("`", "'")[:300] + "`"]
        lines.append("")

    # ------------------------------------------------------------------ training rollouts: late phase + hacking audit
    ros = {n: load_rollouts(p) for n, p in zip(names, paths)}
    late = {}
    for n in names:
        lr = ros[n][ros[n].step >= args.late_from]
        late[n] = categorise(lr.drop(columns=["components"]), pmap_train, "correct")
    t = pd.DataFrame({short(n): late[n].outcome.value_counts(normalize=True) for n in names}).reindex(COARSE_ORDER).fillna(0)
    lines += [f"## Training rollouts, steps {args.late_from}-466: share of all samples per outcome class", "",
              t.to_markdown(floatfmt=".3f"), ""]

    # Answer-line rate after integer vs non-integer calculator results (Part 3's abort pattern), all runs in one figure
    fig, axes = plt.subplots(1, 2, figsize=(6.5, 2.7), sharey=True)
    rows = []
    for n in names:
        r = ros[n]
        third = (r.step.max() + 1) / 3
        r = r.assign(phase=pd.cut(r.step, [-1, third, 2 * third, 10**6], labels=["early", "middle", "late"]),
                     nonint=r.response.map(has_nonint_output))
        t = r.groupby(["nonint", "phase"], observed=True).has_marker.mean()
        for ax, flag in zip(axes, [False, True]):
            ax.plot(t.loc[flag].index.astype(str), t.loc[flag].values, marker="o", lw=1.8, color=color(n), label=short(n))
        rows += [{"run": short(n), "calculator results": "some non-integer" if f else "all integer", "phase": ph, "P(ans)": v}
                 for (f, ph), v in t.items()]
    axes[0].set(title="All calculator results integer", ylabel=r"answer-line rate $P(\mathrm{ans})$", xlabel="training phase")
    axes[1].set(title="Some calculator result non-integer", xlabel="training phase")
    for ax in axes:
        ax.grid(alpha=0.3); ax.set_ylim(0.45, 1.0)
    legend_below(fig, axes[0], len(names))
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    fig.savefig(os.path.join(args.out, "nonint_by_run.png"), dpi=250); plt.close(fig)
    lines += ["## Answer-line rate after integer vs non-integer calculator results (training rollouts, thirds)", "",
              pd.DataFrame(rows).pivot_table(index=["calculator results", "phase"], columns="run", values="P(ans)",
                                             observed=True).to_markdown(floatfmt=".3f"), ""]

    fig, axes = plt.subplots(2, 3, figsize=(8, 4.6))
    panels = [("Train accuracy", lambda r: r.groupby("step").correct.mean()),
              ("Shaped bonus, wrong samples", lambda r: r[r.correct == 0].groupby("step").bonus.mean()),
              ("Answer-line rate, wrong samples", lambda r: r[r.correct == 0].groupby("step").has_marker.mean()),
              ("Tokens per wrong sample", lambda r: r[r.correct == 0].groupby("step").num_tokens.mean()),
              ("Calculator calls per sample", lambda r: r.groupby("step").num_tool_calls.mean()),
              ("Groups with no gradient", lambda r: (r.groupby(["step", "rank", "example_idx"]).reward.nunique() == 1)
               .groupby("step").mean())]
    for ax, (title, f) in zip(axes.flat, panels):
        for n in names:
            y = f(ros[n])
            ax.plot(y.index, smooth(y.to_numpy(), 20), label=short(n), lw=1.5, color=color(n))
        ax.set(title=title)
        ax.grid(alpha=0.3)
    for ax in axes[1]:
        ax.set_xlabel("RL step")
    legend_below(fig, axes[0, 0], len(names))
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(os.path.join(args.out, "hacking_audit.png"), dpi=250); plt.close(fig)

    rows = []
    for n in names:
        r = ros[n].merge(train[["example_idx", "ref_steps"]], on="example_idx")
        r["phase"] = pd.cut(r.step, [-1, 59, args.late_from - 1, 10**6],
                            labels=["0-59", f"60-{args.late_from - 1}", f"{args.late_from}-466"])
        w = r[r.correct == 0]
        for ph, g in r.groupby("phase", observed=True):
            wg = w[w.phase == ph]
            rows.append({"run": short(n), "phase": ph, "train acc": g.correct.mean(),
                         "bonus / wrong sample": wg.bonus.mean(),
                         "wrong with any process credit": (wg.process_credit > 0).mean(),
                         "short guess (wrong, ####, < 40 tokens)": ((wg.num_tokens < 40) & wg.has_marker).mean(),
                         "calculator spam (> ref steps + 3 calls)": (g.num_tool_calls > g.ref_steps + 3).mean(),
                         "process credit, no ####": ((wg.process_credit > 0) & ~wg.has_marker).mean(),
                         "zero-signal groups": (g.groupby(["step", "rank", "example_idx"]).reward.nunique() == 1).mean(),
                         "mean |advantage|": g.advantage.abs().mean()})
    lines += ["## Reward-hacking audit (training rollouts)", "",
              "Hacking would show as the shaped bonus rising while accuracy is flat, with short `####` guesses "
              "(format) or calculator spam / intermediates without an answer line (process). Rates are of wrong "
              "samples except accuracy, calculator spam and zero-signal groups.", "",
              pd.DataFrame(rows).to_markdown(index=False, floatfmt=".3f"), ""]
    # H4.2's original rollout prediction: accuracy on training problems with many reference steps. Runs share the
    # problem order and seeds, so each training problem is paired across runs (one group of 16 per run).
    rows = []
    stepcount = train.set_index("example_idx").ref_steps
    pairs = [(n, ros[n], None) for n in names[1:]]
    if args.rerun:
        rr = load_rollouts(args.rerun)
        pairs.append(("rerun (" + os.path.basename(args.rerun.rstrip("/")) + ")", rr, int(rr.step.max())))
    for k in (3, 4):
        for n, r, upto in pairs:
            b, x = ros[base], r
            if upto is not None:
                b, x = b[b.step <= upto], x[x.step <= upto]
            sel = lambda d: d[d.example_idx.map(stepcount) >= k].groupby("example_idx").correct.mean()
            bb, xx = sel(b).align(sel(x), join="inner")
            rows.append({"run": short(n), f"steps": f"0-{upto if upto is not None else int(r.step.max())}",
                         "min ref steps": k, "problems": len(bb), "baseline acc": bb.mean(), "run acc": xx.mean(),
                         "d (points)": fmt_ci(*paired_bootstrap(bb, xx))})
    lines += ["## Training-rollout accuracy on problems with many reference steps (paired by training problem)", "",
              "H4.2 originally predicted higher rollout accuracy for the process run on problems with >= 4 reference "
              "steps. The rerun row is a run with the baseline's settings, over the steps it covers: its gap is "
              "run-to-run variation.", "", pd.DataFrame(rows).to_markdown(index=False, floatfmt=".3f"), ""]

    lines += ["Wrong late-phase samples with the largest shaped bonus per token (the cheapest reward; "
              "check whether they look like gaming):", ""]
    for n in names[1:]:
        w = ros[n][(ros[n].step >= args.late_from) & (ros[n].correct == 0) & (ros[n].bonus > 0)]
        if w.empty:
            continue
        for r in w.assign(rate=w.bonus / w.num_tokens).nlargest(2, "rate").itertuples():
            lines += [f"- {short(n)}, step {r.step}, problem {r.example_idx} (ref {r.ref}, pred {r.pred}, "
                      f"bonus {r.bonus:.3f}, {r.num_tokens} tokens): `" + r.response.replace("\n", " ").replace("`", "'")[:300] + "`"]
    lines.append("")

    # ------------------------------------------------------------------ summary table
    rows = []
    b8 = evals[base][evals[base].step == step].groupby("example_idx").is_correct.mean()
    for n, p in zip(names, paths):
        st = json.load(open(os.path.join(p, "status.json"), encoding="utf-8"))
        e = evals[n][evals[n].step == step]
        r8 = e.groupby("example_idx").is_correct.mean().reindex(b8.index)
        g = greedy_result(p)
        h100 = st.get("elapsed_seconds", np.nan) / 3600 * st.get("gpus", np.nan)
        late_r = ros[n][ros[n].step >= args.late_from]
        rows.append({
            "run": short(n), "reward": st.get("reward", "correct"),
            "steps": int(ros[n].step.max()) + 1,
            "greedy GSM8K (1319) ± 95% CI": (f"{100 * g[0] / g[1]:.2f} ± {196 * np.sqrt(g[0] / g[1] * (1 - g[0] / g[1]) / g[1]):.2f}"
                                             if g else "?"),
            f"8-sample acc @{step}": f"{r8.mean():.3f}",
            "paired d vs baseline (pts)": "-" if n == base else fmt_ci(*paired_bootstrap(b8, r8)),
            f"pass@8 @{step}": f"{e.groupby('example_idx').is_correct.max().mean():.3f}",
            f"P(####) @{step}": f"{e.has_marker.mean():.3f}",
            "mean tokens": f"{e.num_tokens.mean():.0f}",
            "% truncated": f"{100 * e.truncated.mean():.1f}",
            f"% zero-signal groups (steps {args.late_from}+)":
                f"{100 * (late_r.groupby(['step', 'rank', 'example_idx']).reward.nunique() == 1).mean():.0f}",
            "GPU-h (wall clock x GPUs)": f"{h100:.1f}", "rough $": f"{h100 * args.usd_per_h100_hour:.0f}",
        })
    lines += ["## Part 4 summary table", "",
              f"In-training metrics are on the 400-problem eval set at step {step} (temp 1.0, 8 samples); the paired "
              "difference is a bootstrap over problems. Greedy is the step-466 checkpoint on the full test set, binomial "
              f"CI. GPU-h is wall clock x GPUs from status.json; 'rough $' is GPU-h x ${args.usd_per_h100_hour:.2f}. "
              "Both are rough: the report uses Modal's metered costs from `costs/modal_costs.md`. "
              "One seed per run.", "", pd.DataFrame(rows).to_markdown(index=False), ""]

    path = os.path.join(args.out, "compare_errors.md")
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
