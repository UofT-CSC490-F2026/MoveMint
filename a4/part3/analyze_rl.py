"""
A4 Part 3: analyse the per-sample logs written by scripts/chat_rl.py.

Usage:
    python analyze_rl.py --log-dir <chatrl_logs/RUN> [--log-dir <another run> ...] --out figures/part3

Each --log-dir holds rollouts_rank*.jsonl, eval_rank*.jsonl and config.json.
GSM8K questions and reference solutions are joined in by example index (the
same seed-42 shuffle chat_rl.py uses), from the nanochat task cache or the HF hub.

Outputs (in --out):
    curves_reward.png, curves_passk.png, curves_rollout_stats.png   training curves
    error_types_over_training.png                                    stacked error categories
    solve_rate_by_steps.png, solve_rate_by_topic.png, ...            EDA on problem features
    problems.csv     one row per training problem: features, cluster, solve rate early/late
    errors.csv       one row per incorrect rollout: error category
    summary.md       tables that go straight into the report
"""

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")
CALC_RE = re.compile(r"<<([^>]+)>>")
# "12 * 3 = 36" written in the response text (outside the calculator), to check the model's own arithmetic
# The whole left-hand chain is captured so a chain is never checked from its middle.
_NUM = r"\$?\d[\d,]*(?:\.\d+)?"
TEXT_ARITH_RE = re.compile(rf"(?<![\d.,$])({_NUM}(?:\s*[-+*/x×]\s*{_NUM})+)\s*=\s*({_NUM})")
TOOL_BLOCK_RE = re.compile(r"<\|python_start\|>.*?<\|output_end\|>", re.S)

# ----------------------------------------------------------------------------
# Loading

def read_jsonl(pattern):
    rows = []
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as f:
            rows.extend(json.loads(line) for line in f if line.strip())
    return pd.DataFrame(rows)


def load_run(log_dir):
    rollouts = read_jsonl(os.path.join(log_dir, "rollouts_rank*.jsonl"))
    evals = read_jsonl(os.path.join(log_dir, "eval_rank*.jsonl"))
    cfg_path = os.path.join(log_dir, "config.json")
    cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
    return rollouts, evals, cfg


DEFAULT_NANOCHAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "a3", "nanochat")


def load_gsm8k(split, nanochat_dir=DEFAULT_NANOCHAT):
    """GSM8K in the same order as tasks/gsm8k.py (shuffle(seed=42) of the HF split).
    Uses $NANOCHAT_BASE_DIR/task_data if it is cached there, else downloads it."""
    sys.path.insert(0, os.path.abspath(nanochat_dir))
    from tasks.common import load_hub_dataset  # noqa: E402
    ds = load_hub_dataset("openai/gsm8k", "main", split=split).shuffle(seed=42)
    rows = [ds[i] for i in range(len(ds))]
    return pd.DataFrame({"example_idx": range(len(rows)), "question": [r["question"] for r in rows],
                         "solution": [r["answer"] for r in rows]})

# ----------------------------------------------------------------------------
# Problem features and topic clusters

TOPICS = {  # first match wins; ordered from most to least specific
    "percent": r"\bpercent|%",
    "fraction/ratio": r"\bhalf\b|\bthird\b|\bquarter\b|\btwice\b|\bthrice\b|\bratio\b|\d+/\d+|\bfraction",
    "time/rate": r"\bhours?\b|\bminutes?\b|\bper (hour|day|week|minute)\b|\bspeed\b|\bmph\b|\bdays?\b|\bweeks?\b",
    "money": r"\$|\bdollars?\b|\bcents?\b|\bprice\b|\bcost\b|\bpay|\bearn|\bsave",
    "geometry/units": r"\bfeet\b|\binch|\bmeters?\b|\bmiles?\b|\barea\b|\bpounds?\b|\bounces?\b|\bgallons?\b|\bliters?\b",
    "age": r"\byears? old\b|\bage\b|\bolder\b|\byounger\b",
}


def topic_of(question):
    q = question.lower()
    for name, pat in TOPICS.items():
        if re.search(pat, q):
            return name
    return "counting/other"


def problem_features(df):
    out = df.copy()
    calcs = out["solution"].map(CALC_RE.findall)
    out["ref_steps"] = calcs.map(len)
    out["ops"] = calcs.map(lambda cs: "".join(sorted({c for e in cs for c in e.split("=")[0] if c in "+-*/"})))
    out["has_division"] = out["ops"].str.contains("/", regex=False)
    out["q_words"] = out["question"].str.split().map(len)
    out["q_numbers"] = out["question"].map(lambda q: len(NUM_RE.findall(q)))
    out["ref"] = out["solution"].str.extract(r"#### (\-?[0-9\.\,]+)")[0].str.replace(",", "", regex=False)
    out["ref_magnitude"] = pd.to_numeric(out["ref"], errors="coerce").abs().map(lambda v: int(np.floor(np.log10(v))) if v and v > 0 else 0)
    out["intermediates"] = calcs.map(lambda cs: {e.rsplit("=", 1)[-1].strip() for e in cs if "=" in e})
    out["topic"] = out["question"].map(topic_of)
    return out


def tfidf_clusters(questions, k=8, seed=0):
    """Unsupervised clusters of question text, with the top terms of each cluster."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.cluster import KMeans
    vec = TfidfVectorizer(stop_words="english", max_features=3000, min_df=3,
                          token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b")
    X = vec.fit_transform(questions)
    km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(X)
    terms = np.array(vec.get_feature_names_out())
    top = {c: ", ".join(terms[np.argsort(km.cluster_centers_[c])[::-1][:6]]) for c in range(k)}
    return km.labels_, top

# ----------------------------------------------------------------------------
# Error categories for one incorrect sample

def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def text_arithmetic_error(response):
    """True if the response writes 'a op b = c' outside the calculator and c is wrong."""
    text = TOOL_BLOCK_RE.sub(" ", response)
    for lhs, rhs in TEXT_ARITH_RE.findall(text):
        expr = lhs.replace("$", "").replace(",", "").replace("x", "*").replace("×", "*")
        c = _num(rhs.replace("$", ""))
        if c is None or not re.fullmatch(r"[\d.\s+\-*/]+", expr):
            continue
        try:
            val = eval(expr, {"__builtins__": {}})  # digits and + - * / only (checked above)
        except (ZeroDivisionError, SyntaxError):
            continue
        if abs(val - c) > 1e-6 * max(1, abs(val)) + 0.01:
            return True
    return False


def error_category(row, problem):
    """Rule-based categories, checked in order. Only called for incorrect samples."""
    if row["truncated"] and not row["has_marker"]:
        return "truncated (ran out of tokens)"
    if not row["has_marker"] or row["pred"] is None:
        return "no final answer (####)"
    pred, ref = _num(row["pred"]), _num(row["ref"])
    if pred is None or ref is None:
        return "unparseable answer"
    if pred == ref:  # e.g. "10.00" vs "10": the reward's string match fails though the number is right
        return "format mismatch (numerically equal)"
    if pred == -ref:
        return "sign error"
    if ref != 0 and pred != 0:
        ratio = pred / ref
        for f in (10, 100, 1000, 60, 1 / 10, 1 / 100, 1 / 1000, 1 / 60):
            if abs(ratio - f) < 1e-6:
                return "unit/scale error (x10, x100, x60...)"
    if row["pred"] in problem["intermediates"]:
        return "stopped at an intermediate step"
    if text_arithmetic_error(row["response"]):
        return "arithmetic error (wrong sum in text, not calculator)"
    if row["num_tool_calls"] == 0 and problem["ref_steps"] > 0:
        return "no calculator use (wrong reasoning)"
    q_nums = {n.replace(",", "") for n in NUM_RE.findall(problem["question"])}
    if row["pred"] in q_nums:
        return "copied a number from the question"
    if ref != 0 and abs(pred - ref) / abs(ref) <= 0.1:
        return "close (within 10%)"
    return "wrong reasoning (other)"

# ----------------------------------------------------------------------------
# Plots

def smooth(y, w):
    return pd.Series(y).rolling(w, min_periods=1).mean().values


def plot_curves(runs, out, reference=None):
    fig, ax = plt.subplots(figsize=(7, 4))
    for name, (ro, _, _) in runs.items():
        per_step = ro.groupby("step")["reward"].mean()
        ax.plot(per_step.index, per_step.values, alpha=0.25)
        ax.plot(per_step.index, smooth(per_step.values, 20), label=f"{name} (20-step mean)")
    ax.set(xlabel="step", ylabel="mean reward", title="Training reward")
    ax.legend(); fig.tight_layout(); fig.savefig(os.path.join(out, "curves_reward.png"), dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    for name, (_, ev, _) in runs.items():
        if ev.empty:
            continue
        for k in (1, 8):
            pk = (ev[ev.sample_idx < k].groupby(["step", "example_idx"])["is_correct"].max()
                  .groupby("step").mean())
            ax.plot(pk.index, pk.values, marker="o", label=f"{name} pass@{k}")
    if reference:
        for label, (x, y) in reference.items():
            ax.scatter(x, y, marker="*", s=150, zorder=5, label=label)
    ax.set(xlabel="step", ylabel="GSM8K test accuracy", title="Eval pass@k during RL")
    ax.legend(fontsize=8); fig.tight_layout(); fig.savefig(os.path.join(out, "curves_passk.png"), dpi=150); plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(13, 3.5))
    for name, (ro, _, _) in runs.items():
        g = ro.groupby("step")
        axes[0].plot(smooth(g["num_tokens"].mean().values, 20), label=name)
        axes[1].plot(smooth(g["truncated"].mean().values, 20), label=name)
        zero = ro.groupby(["step", "rank", "example_idx"])["reward"].nunique().eq(1).groupby("step").mean()
        axes[2].plot(smooth(zero.values, 20), label=name)
    for a, t in zip(axes, ["mean response tokens", "fraction truncated", "groups with zero signal"]):
        a.set(title=t, xlabel="step")
    axes[0].legend(); fig.tight_layout(); fig.savefig(os.path.join(out, "curves_rollout_stats.png"), dpi=150); plt.close(fig)


def bar(series, title, ylabel, path, rot=30):
    fig, ax = plt.subplots(figsize=(7, 4))
    series.plot.bar(ax=ax)
    ax.set(title=title, ylabel=ylabel)
    plt.setp(ax.get_xticklabels(), rotation=rot, ha="right")
    fig.tight_layout(); fig.savefig(path, dpi=150); plt.close(fig)

# ----------------------------------------------------------------------------

def analyse_run(name, ro, ev, problems, out):
    lines = [f"## {name}", ""]
    n_steps = ro.step.max() + 1
    ro = ro.merge(problems[["example_idx", "topic", "cluster", "ref_steps", "has_division", "q_words"]], on="example_idx")
    third = n_steps / 3
    ro["phase"] = pd.cut(ro.step, [-1, third, 2 * third, n_steps], labels=["early", "middle", "late"])

    # Per-problem solve rates; with 1 epoch each problem is seen once, so compare groups of problems.
    per_problem = ro.groupby("example_idx").agg(solve_rate=("correct", "mean"), step=("step", "first"),
                                                 mean_tokens=("num_tokens", "mean"))
    per_problem["outcome"] = pd.cut(per_problem.solve_rate, [-0.01, 0, 0.5, 0.99, 1],
                                    labels=["never (0/16)", "rarely (<50%)", "mostly (>=50%)", "always (16/16)"])
    lines += ["Problem outcomes over all rollouts:", "", per_problem.outcome.value_counts().sort_index().to_markdown(), ""]

    # Error categories
    pmap = problems.set_index("example_idx").to_dict("index")
    wrong = ro[ro.correct == 0].copy()
    wrong["error"] = [error_category(r, pmap[r["example_idx"]]) for r in wrong.to_dict("records")]
    wrong.drop(columns=["response"]).to_csv(os.path.join(out, f"errors_{name}.csv"), index=False)
    counts = wrong.error.value_counts(normalize=True).rename("share of wrong samples")
    lines += ["Error categories:", "", counts.to_frame().to_markdown(floatfmt=".3f"), ""]

    by_phase = wrong.groupby("phase", observed=True).error.value_counts(normalize=True).unstack(fill_value=0)
    fig, ax = plt.subplots(figsize=(8, 4))
    by_phase.plot.bar(stacked=True, ax=ax)
    ax.set(title=f"{name}: error categories by training phase", ylabel="share of wrong samples")
    ax.legend(fontsize=7, bbox_to_anchor=(1, 1)); fig.tight_layout()
    fig.savefig(os.path.join(out, f"error_types_over_training_{name}.png"), dpi=150); plt.close(fig)
    lines += ["Error categories by phase:", "", by_phase.to_markdown(floatfmt=".3f"), ""]

    # Solve rate vs problem features
    for col, title in [("ref_steps", "reference calculation steps"), ("topic", "topic (keyword rules)"),
                       ("cluster", "TF-IDF cluster"), ("has_division", "solution uses division")]:
        t = ro.groupby([col, "phase"], observed=True).correct.mean().unstack()
        fig, ax = plt.subplots(figsize=(7, 4))
        t.plot.bar(ax=ax)
        ax.set(title=f"{name}: rollout accuracy by {title}", ylabel="accuracy")
        fig.tight_layout(); fig.savefig(os.path.join(out, f"solve_rate_by_{col}_{name}.png"), dpi=150); plt.close(fig)
        lines += [f"Accuracy by {title}:", "", t.to_markdown(floatfmt=".3f"), ""]

    # Length: correct vs wrong
    fig, ax = plt.subplots(figsize=(7, 4))
    for c, lab in [(1, "correct"), (0, "wrong")]:
        ax.hist(ro[ro.correct == c].num_tokens, bins=50, alpha=0.5, density=True, label=lab)
    ax.set(title=f"{name}: response length", xlabel="tokens"); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(out, f"length_{name}.png"), dpi=150); plt.close(fig)

    # Tool use: correct vs wrong
    t = ro.groupby("correct").num_tool_calls.describe()[["mean", "50%"]]
    lines += ["Calculator calls per sample:", "", t.to_markdown(floatfmt=".2f"), ""]

    # A few examples per error category for the report
    lines += ["Example wrong answers (one per category):", ""]
    raw = ro[ro.correct == 0].assign(error=wrong.error.values)
    for cat, g in raw.groupby("error"):
        r = g.iloc[0]
        q = pmap[r.example_idx]["question"].replace("\n", " ")
        resp = r.response.replace("\n", " ")[:400]
        lines += [f"- **{cat}** (ref {r.ref}, pred {r.pred}): {q[:250]} → `{resp}`"]
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", action="append", required=True)
    ap.add_argument("--name", action="append", help="label per --log-dir (default: folder name)")
    ap.add_argument("--out", default="figures/part3")
    ap.add_argument("--clusters", type=int, default=8)
    ap.add_argument("--nanochat-dir", default=DEFAULT_NANOCHAT, help="nanochat source tree (for the GSM8K loader)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    names = args.name or [os.path.basename(os.path.normpath(d)) for d in args.log_dir]
    runs = {n: load_run(d) for n, d in zip(names, args.log_dir)}

    problems = problem_features(load_gsm8k("train", args.nanochat_dir))
    problems["cluster"], top_terms = tfidf_clusters(problems.question.tolist(), k=args.clusters)
    problems.drop(columns=["intermediates"]).to_csv(os.path.join(args.out, "problems.csv"), index=False)

    plot_curves(runs, args.out)

    lines = ["# Part 3 analysis", "", "TF-IDF clusters (top terms):", ""]
    lines += [f"- {c}: {t} (n={int((problems.cluster == c).sum())})" for c, t in top_terms.items()]
    lines += ["", "Topic counts:", "", problems.topic.value_counts().to_frame().to_markdown(), ""]
    for n, (ro, ev, _) in runs.items():
        if not ro.empty:
            lines += analyse_run(n, ro, ev, problems, args.out)
    with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"Wrote {args.out}/summary.md")


if __name__ == "__main__":
    main()
