"""Part Two benchmark figure from the committed evaluation results.

Reads a4/outputs/eval/<tag>/results.json (written by a4/part2/modal_eval.py) and
writes a4/report/figures/part2/eval/benchmarks.pdf. Run from the repository root:

    python a4/report/scripts/part2_eval_figure.py
"""
import json
from math import sqrt
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
EVAL = ROOT / "a4/outputs/eval"
OUT = ROOT / "a4/report/figures/part2/eval/benchmarks.pdf"

# (tag, legend label, colour): pretrained is a neutral reference; SFT runs use
# categorical slots 1-4 of the validated reference palette, in fixed order.
MODELS = [
    ("a4-baseline-d20-s42-r2", "Pretrained (chat format)", "#9b9a95"),
    ("a4-d20-sft-compare-s42-original", "Original SFT", "#2a78d6"),
    ("a4-d20-sft-compare-s42-original-plus-openmath1m", "+ OpenMath", "#eb6834"),
    ("a4-d20-sft-compare-s42-original-plus-ultrachat", "+ UltraChat", "#1baf7a"),
    ("a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat", "+ both", "#eda100"),
]
TASKS = [("ARC-Easy", 2376), ("ARC-Challenge", 1172), ("MMLU", 14042), ("GSM8K", 1319), ("HumanEval", 164)]
CHANCE = {"ARC-Easy": 25, "ARC-Challenge": 25, "MMLU": 25}

results = {tag: json.loads((EVAL / tag / "results.json").read_text())["chat_eval"] for tag, _, _ in MODELS}

plt.rcParams.update({"font.size": 9, "axes.edgecolor": "#52514e", "axes.labelcolor": "#0b0b0b",
                     "xtick.color": "#52514e", "ytick.color": "#52514e"})
fig, ax = plt.subplots(figsize=(7.2, 3.2))
width = 0.16
for i, (tag, label, colour) in enumerate(MODELS):
    for j, (task, n) in enumerate(TASKS):
        if task not in results[tag]:
            continue  # pretrained model is not scored on generative tasks
        p = results[tag][task]
        x = j + (i - 2) * width
        ax.bar(x, 100 * p, width * 0.88, color=colour, label=label if j == 0 else None, zorder=2)
        ax.errorbar(x, 100 * p, yerr=196 * sqrt(p * (1 - p) / n), color="#0b0b0b",
                    elinewidth=0.8, capsize=1.5, zorder=3)
for j, (task, _) in enumerate(TASKS):
    if task in CHANCE:
        ax.hlines(CHANCE[task], j - 2.6 * width, j + 2.6 * width, colors="#52514e",
                  linestyles=(0, (3, 2)), linewidth=0.8, zorder=1)
ax.text(2 + 2.7 * width, 25, "chance", fontsize=7, color="#52514e", va="center")
ax.set_xticks(range(len(TASKS)), [f"{t}\n(n={n:,})" for t, n in TASKS])
ax.set_ylabel("Accuracy (%)")
ax.set_ylim(0, 70)
ax.grid(axis="y", color="#e4e3df", linewidth=0.6, zorder=0)
ax.spines[["top", "right"]].set_visible(False)
ax.legend(ncol=5, fontsize=7.5, frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.13))
fig.tight_layout()
OUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT)
fig.savefig(OUT.with_suffix(".png"), dpi=200)
print("wrote", OUT)
