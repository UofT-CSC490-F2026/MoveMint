"""Offline checks of claims in the Part 3/4 report that were stated without a direct test.

Uses only the per-sample logs already in outputs/<run>/ (no GPU, no Modal):

  1d   Is "wrong setup" a residual class? Does its answer equal the model's last calculator
       result, and how does it split by process F1 against the reference's intermediate values?
  1e-i Do the process run's wrong samples match most reference intermediates (F1 >= 0.5)?
  1e-ii Are the extra "small slips" in the shaped runs a rule-order artefact, or do they sit on
       problems the baseline used to abort?
  1c   Standard error of run-vs-run differences in 8-sample accuracy (vs within-run checkpoints).
  P3   Sharpening vs expansion: did step-0 samples of newly solved problems already contain the
       right number without an answer line?

Run from a4/part3:  python check_claims.py --out figures/part4/check_claims.md
"""
import argparse
import os
import re
import sys

import types

import numpy as np
import pandas as pd

# nanochat.common imports torch only for training utilities; the GSM8K loader needs just get_base_dir.
# Stub it so this CPU-only script runs without torch (data is read from the local task_data cache).
if "nanochat.common" not in sys.modules:
    _pkg, _common = types.ModuleType("nanochat"), types.ModuleType("nanochat.common")
    _common.get_base_dir = lambda: os.environ.get("NANOCHAT_BASE_DIR", os.path.expanduser("~/.cache/nanochat"))
    _pkg.common = _common
    sys.modules.update({"nanochat": _pkg, "nanochat.common": _common})

from analyze_rl import (NUM_RE, error_category, load_gsm8k, problem_features, read_jsonl, tool_outputs,
                        DEFAULT_NANOCHAT)
from compare_errors import coarse, load_rollouts

sys.path.insert(0, os.path.abspath(DEFAULT_NANOCHAT))
from tasks.gsm8k_rewards import _canon  # noqa: E402  (same canonicalisation as the reward)

RUNS = ["a4-rl-baseline-r2", "a4-rl-format", "a4-rl-process", "a4-rl-combined"]
SHORT = {r: r.replace("a4-rl-", "").replace("-r2", "") for r in RUNS}
SLIP = "small slips (arithmetic, sign, scale, format)"
ARITH = "arithmetic error (wrong sum in text, not calculator)"


def f1(ref_vals, response):
    ref = {c for c in map(_canon, ref_vals) if c is not None}
    got = {c for c in map(_canon, tool_outputs(response)) if c is not None}
    if not ref or not got:
        return 0.0
    hit = len(ref & got)
    if hit == 0:
        return 0.0
    p, r = hit / len(got), hit / len(ref)
    return 2 * p * r / (p + r)


def last_output_equals_pred(row):
    outs = tool_outputs(row["response"])
    return bool(outs) and _canon(outs[-1]) is not None and _canon(outs[-1]) == _canon(row["pred"])


def label(df, pmap, correct_col):
    """Fine label, coarse outcome, F1, and the label with wrong setup checked before the text-arithmetic rule."""
    recs = df.to_dict("records")
    fine, alt, f1s = [], [], []
    for r in recs:
        p = pmap[r["example_idx"]]
        f1s.append(f1(p["intermediates"], r["response"]))
        if r[correct_col] == 1:
            fine.append("correct"); alt.append("correct"); continue
        c = error_category(r, p)
        fine.append(c)
        # Alternative order: if the answer equals one of the model's calculator results, call it wrong setup
        # even when the text also contains a false equation.
        if c == ARITH and _canon(r["pred"]) in {_canon(o) for o in tool_outputs(r["response"])}:
            alt.append("wrong setup (right arithmetic on the wrong expression)")
        else:
            alt.append(c)
    out = df.assign(fine=fine, outcome=[coarse(f) for f in fine], outcome_alt=[coarse(f) for f in alt], f1=f1s)
    return out


def paired(a, b, n=10000, seed=0):
    d = (b - a).to_numpy()
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return d.mean(), np.percentile(boots, 2.5), np.percentile(boots, 97.5), boots.std()


def ci(m, lo, hi):
    return f"{100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}]"


def f1_bin(row):
    if row["outcome"] != "wrong setup":
        return None
    if row["f1"] == 0:
        return "off path (F1 = 0)"
    if row["f1"] < 0.5:
        return "partly on path (0 < F1 < 0.5)"
    return "on path (F1 >= 0.5)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outputs", default="outputs")
    ap.add_argument("--step", type=int, default=420)
    ap.add_argument("--out", default="figures/part4/check_claims.md")
    args = ap.parse_args()

    test = problem_features(load_gsm8k("test")).set_index("example_idx").to_dict("index")
    train = problem_features(load_gsm8k("train")).set_index("example_idx").to_dict("index")

    ev = {}
    for r in RUNS:
        e = read_jsonl(os.path.join(args.outputs, r, "eval_rank*.jsonl"))
        ev[r] = label(e[e.step.isin([0, 240, 300, args.step])], test, "is_correct")
    S = args.step
    at = {r: ev[r][ev[r].step == S] for r in RUNS}
    base = "a4-rl-baseline-r2"
    L = [f"# Offline checks of report claims (eval step {S}, 400 problems x 8 samples unless stated)\n"]

    # ---------------- 1d
    L.append("## 1d. Is 'wrong setup' a residual class?\n")
    L.append("Share of wrong-setup samples whose answer equals the model's *last* calculator result:\n")
    L.append("| run | wrong-setup samples | answer = last calculator result |")
    L.append("|:--|--:|--:|")
    for r in RUNS:
        ws = at[r][at[r].outcome == "wrong setup"]
        L.append(f"| {SHORT[r]} | {len(ws)} | {ws.apply(last_output_equals_pred, axis=1).mean():.3f} |")
    ro = load_rollouts(os.path.join(args.outputs, base))
    ro = ro.rename(columns={"correct": "is_correct_ro"})
    ro = label(ro.drop(columns=["components"]), train, "is_correct_ro")
    ws = ro[ro.outcome == "wrong setup"]
    L.append(f"| baseline, all training rollouts | {len(ws)} | {ws.apply(last_output_equals_pred, axis=1).mean():.3f} |\n")

    L.append("Wrong setup split by process F1 with the reference's intermediates, as a share of ALL samples "
             "(paired difference vs baseline in points, 95% CI):\n")
    bins = ["off path (F1 = 0)", "partly on path (0 < F1 < 0.5)", "on path (F1 >= 0.5)"]
    L.append("| bin | " + " | ".join(SHORT[r] for r in RUNS) + " |")
    L.append("|:--|" + "--:|" * len(RUNS))
    for b in bins:
        cells = []
        pb = at[base].assign(x=at[base].apply(f1_bin, axis=1) == b).groupby("example_idx").x.mean()
        for r in RUNS:
            pr = at[r].assign(x=at[r].apply(f1_bin, axis=1) == b).groupby("example_idx").x.mean()
            if r == base:
                cells.append(f"{pr.mean():.3f}")
            else:
                m, lo, hi, _ = paired(pb, pr)
                cells.append(f"{pr.mean():.3f} ({ci(m, lo, hi)})")
        L.append(f"| {b} | " + " | ".join(cells) + " |")
    wsr = ro[ro.outcome == "wrong setup"]
    L.append("\nBaseline training rollouts, wrong setup by F1 bin (share of wrong-setup rollouts): "
             + ", ".join(f"{b}: {(wsr.apply(f1_bin, axis=1) == b).mean():.3f}" for b in bins) + "\n")

    # ---------------- 1e-i
    L.append("## 1e-i. Process F1 of wrong samples\n")
    L.append("| run | wrong samples | mean F1 | F1 > 0 | F1 >= 0.5 | F1 >= 0.5, with answer line | F1 >= 0.5, abort |")
    L.append("|:--|--:|--:|--:|--:|--:|--:|")
    for r in RUNS:
        w = at[r][at[r].is_correct == 0]
        hi_ = w.f1 >= 0.5
        L.append(f"| {SHORT[r]} | {len(w)} | {w.f1.mean():.3f} | {(w.f1 > 0).mean():.3f} | {hi_.mean():.3f} | "
                 f"{(hi_ & w.has_marker).mean():.3f} | {(hi_ & ~w.has_marker.astype(bool)).mean():.3f} |")
    L.append("")

    # ---------------- 1e-ii
    L.append("## 1e-ii. Small slips: rule order and where they occur\n")
    L.append("| run | slips (current order) | slips (wrong setup checked first) | calculator calls / sample | "
             "slips per 100 calls | slips on baseline-abort problems | slips elsewhere |")
    L.append("|:--|--:|--:|--:|--:|--:|--:|")
    babort = at[base].assign(a=at[base].outcome == "no answer line (abort)").groupby("example_idx").a.mean()
    abort_probs = set(babort[babort >= 0.5].index)
    for r in RUNS:
        d = at[r]
        s = (d.outcome == SLIP)
        s_alt = (d.outcome_alt == SLIP)
        on = d.example_idx.isin(abort_probs)
        L.append(f"| {SHORT[r]} | {s.mean():.3f} | {s_alt.mean():.3f} | {d.num_tool_calls.mean():.2f} | "
                 f"{100 * s.sum() / max(d.num_tool_calls.sum(), 1):.2f} | {s[on].mean():.3f} | {s[~on].mean():.3f} |")
    L.append(f"\nBaseline-abort problems: {len(abort_probs)} of 400 (baseline aborts on >= 4 of 8 samples at step {S}).")
    pb = at[base].assign(x=at[base].outcome_alt == SLIP).groupby("example_idx").x.mean()
    for r in RUNS[1:]:
        pr = at[r].assign(x=at[r].outcome_alt == SLIP).groupby("example_idx").x.mean()
        m, lo, hi, _ = paired(pb, pr)
        L.append(f"- {SHORT[r]} slips vs baseline, wrong-setup-first order: {ci(m, lo, hi)}")
    sub = [c for c in at[base].fine.unique()]
    L.append("\nFine slip labels at step %d (share of all samples):\n" % S)
    L.append("| label | " + " | ".join(SHORT[r] for r in RUNS) + " |")
    L.append("|:--|" + "--:|" * len(RUNS))
    for lab in sorted({f for r in RUNS for f in at[r].fine if coarse(f) == SLIP}):
        L.append(f"| {lab} | " + " | ".join(f"{(at[r].fine == lab).mean():.3f}" for r in RUNS) + " |")
    L.append("")

    # ---------------- 1c
    L.append("## 1c. Noise: within-run vs between-run SE of 8-sample accuracy\n")
    acc = {r: {s: ev[r][ev[r].step == s].groupby("example_idx").is_correct.mean() for s in (240, 300, S)} for r in RUNS}
    m, lo, hi, se = paired(acc[base][300], acc[base][S])
    L.append(f"- within run (baseline step 300 vs {S}): diff {ci(m, lo, hi)}, SE {100 * se:.2f} points, MDE (2.8 SE) {280 * se:.1f}")
    for r in RUNS[1:]:
        m, lo, hi, se = paired(acc[base][S], acc[r][S])
        L.append(f"- {SHORT[r]} vs baseline at {S}: diff {ci(m, lo, hi)}, SE {100 * se:.2f} points, MDE {280 * se:.1f}")
    L.append("")

    # ---------------- P3 sharpening
    L.append("## Part 3. Sharpening vs expansion (baseline eval)\n")
    b = ev[base]
    s0 = b[b.step == 0].groupby("example_idx").is_correct.sum()
    sN = b[b.step == S].groupby("example_idx").is_correct.sum()
    new = s0[(s0 == 0) & (sN > 0)].index
    never = s0[(s0 == 0) & (sN == 0)].index

    def has_ref_without_answer(idx):
        p = test[idx]
        ref = _canon(p["ref"])
        qnums = {_canon(n) for n in NUM_RE.findall(p["question"])}
        rows = b[(b.step == 0) & (b.example_idx == idx) & (~b.has_marker.astype(bool))]
        for resp in rows.response:
            text = re.sub(r"<\|[a-z_]+\|>", " ", resp)
            nums = {_canon(n) for n in NUM_RE.findall(text)}
            if ref in nums and ref not in qnums:
                return True
        return False

    fn = np.mean([has_ref_without_answer(i) for i in new])
    fc = np.mean([has_ref_without_answer(i) for i in never])
    L.append(f"- Problems 0/8 at step 0 and solved at least once at step {S}: {len(new)}; "
             f"share with a step-0 sample (no answer line) whose text contains the reference number: {fn:.3f}")
    L.append(f"- Control, problems 0/8 at both steps: {len(never)}; same share: {fc:.3f}")
    L.append("  (reference numbers that also appear in the question are excluded)")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    open(args.out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
