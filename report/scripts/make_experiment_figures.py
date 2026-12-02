"""Builds the Section 4 figures from run outputs.

Inputs (paths relative to the repository root):
  data/gold/predictions/20261024T000210Z.parquet + data/gold/gold-20261023T222109Z-9581fa43  (A2 ladder)
  form-analysis-model/artifacts/<name>/{report.json,cv-*.csv,test.csv,cv.csv}                (committed models)
  ABL: a folder of train.py outputs for the ablation runs (see report/README-experiments.md)
Numbers typed in by hand are marked HAND and come from docs/experiments/2026-11-28-landmark-synthetic-faults.md.
"""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT, ABL, OUT = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)
ART = ROOT / "form-analysis-model/artifacts"
G, O, B, GREY, INK = "#1F8A70", "#D9731A", "#4A78C2", "#9A9A9A", "#222222"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Nimbus Roman", "Liberation Serif", "DejaVu Serif"],
    "font.size": 9, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#555555",
    "axes.linewidth": 0.6, "xtick.color": "#555555", "ytick.color": "#555555", "axes.labelcolor": INK,
    "axes.grid": True, "grid.color": "#E3E3E3", "grid.linewidth": 0.5, "axes.axisbelow": True,
    "legend.frameon": False, "pdf.fonttype": 42, "axes.titlesize": 9, "axes.titleweight": "bold"})

def save(fig, name):
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight"); fig.savefig(OUT / f"{name}.png", dpi=170, bbox_inches="tight"); plt.close(fig)

def counts(folder):
    r = json.loads((folder / "report.json").read_text()); sel = r["selected_model"]
    out = {}
    for split, f in (("cv", f"cv-{sel}.csv"), ("test", "test.csv")):
        d = pd.read_csv(folder / f)
        for src, g in d.groupby("source_dataset"):
            c, i = g[g.label_correct == True], g[g.label_correct == False]
            out[(split, src)] = ((c.probability_correct < .5).sum(), len(c), (i.probability_correct < .5).sum(), len(i))
    return out

def pct(a, b): return 100 * a / b if b else np.nan

# ---------- A. A2 baseline ladder ----------
p = pd.read_parquet(ROOT / "data/gold/predictions/20261024T000210Z.parquet")
g = pd.read_parquet(ROOT / "data/gold/gold-20261023T222109Z-9581fa43/rep_features.parquet")
m = p.merge(g[["recording_id", "rep_index", "label_correct", "source_dataset"]], on=["recording_id", "rep_index"])
m["fs"] = m.run_id.str.split("-").str[1]
fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.5))
fsets = [("raw", "Absolute\nmeasurements"), ("relative", "Absolute +\nperson-relative"), ("relative_only", "Person-relative\nonly")]
models = [("rules_v1", "Rules", GREY), ("logreg", "Logistic regression", G), ("lightgbm", "Boosted trees", O)]
for ax, (role, src, title, kind) in zip(axes, [("test", "youtube", "False alarms on older adults' correct reps\n(YouTube, 11 held-out reps)", "fa"),
                                               ("cv_validation", "ui_prmd", "Balanced accuracy on UI-PRMD\n(8 people, leave-one-person-out)", "ba")]):
    for k, (mn, lab, col) in enumerate(models):
        vals = []
        for fs, _ in fsets:
            d = m[(m.eval_role == role) & (m.source_dataset == src) & (m.model_name == mn) & (m.fs == fs)]
            c, i = d[d.label_correct == True], d[d.label_correct == False]
            fa = (~c.predicted_correct).mean(); det = (~i.predicted_correct).mean() if len(i) else np.nan
            vals.append(100 * fa if kind == "fa" else 100 * (1 - fa + det) / 2)
        x = np.arange(3) + (k - 1) * 0.26
        ax.bar(x, vals, 0.24, color=col, label=lab)
        for xi, v in zip(x, vals): ax.text(xi, v + 1.5, f"{v:.0f}", ha="center", va="bottom", fontsize=7, color=INK)
    ax.set_xticks(range(3), [l for _, l in fsets]); ax.set_ylim(0, 112); ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_ylabel("%"); ax.set_title(title, loc="left"); ax.grid(axis="x", visible=False)
axes[0].legend(loc="upper center", bbox_to_anchor=(1.1, -0.28), ncol=3, fontsize=8)
save(fig, "baseline-ladder")

# ---------- B. operating points ----------
pts = [("UI-PRMD labels only", ABL / "uiprmd_src", GREY, (7, 6)), ("+ KINECAL as\ncorrect examples", ART / "kinecal-v2", G, (-34, 14)),
       ("+ 3 synthetic faults", ART / "kinecal-v3", G, (8, -1)), ("+ stance and arm inputs,\n6 faults (deployed)", ART / "kinecal-v4", G, (8, 0)),
       ("Boosted trees", ABL / "boosted", O, (7, -6)), ("Boosted trees +\nsynthetic faults", ABL / "boosted_syn", O, (-6, -15))]
fig, ax = plt.subplots(figsize=(4.6, 3.1)); path = []
for lab, folder, col, off in pts:
    c = counts(folder); fa = pct(*c[("test", "kinecal")][:2]); det = pct(*c[("test", "ui_prmd")][2:])
    dep = "deployed" in lab
    ax.scatter(fa, det, s=70 if dep else 38, color=col, edgecolor="white", linewidth=1.2, zorder=3, marker="D" if dep else "o")
    ax.annotate(lab, (fa, det), xytext=off, textcoords="offset points", fontsize=7.5, color=INK, va="center")
    if col != O: path.append((fa, det))
for a, b in zip(path, path[1:]):
    ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="-|>", color="#777777", lw=0.8, shrinkA=5, shrinkB=5), zorder=2)
ax.set_xlim(0, 22); ax.set_ylim(35, 85)
ax.set_xlabel("Normal older-adult reps flagged, KINECAL test (%)  [lower is better]")
ax.set_ylabel("Incorrect reps caught, UI-PRMD test (%)\n[higher is better]")
save(fig, "operating-points")

# ---------- C. ablations ----------
fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.5), gridspec_kw={"width_ratios": [1, 1, 1.15]})
def pair(ax, a, b, la, lb, ca, cb, title, third):
    ca_, cb_ = counts(a), counts(b)
    rows = [("KINECAL\ntest", ("test", "kinecal"), 0), ("Fallers\ntest", ("test", "kinecal_fallers"), 0), third]
    for k, (cc, lab, col) in enumerate([(ca_, la, ca), (cb_, lb, cb)]):
        vals = [pct(*cc[key][:2]) for _, key, _ in rows]; x = np.arange(len(rows)) + (k - .5) * 0.36
        ax.bar(x, vals, 0.34, color=col, label=lab)
        for xi, v in zip(x, vals): ax.text(xi, v + .5, f"{v:.0f}", ha="center", fontsize=7, color=INK)
    ax.set_xticks(range(len(rows)), [r[0] for r in rows], fontsize=7.5); ax.set_ylim(0, 24); ax.set_title(title, loc="left"); ax.grid(axis="x", visible=False)
    ax.legend(fontsize=7, loc="upper right", handlelength=1)
pair(axes[0], ABL / "uiprmd_src", ART / "kinecal-v2", "UI-PRMD only", "+ KINECAL", GREY, G, "(a) Older adults in training", ("UI-PRMD\ntest", ("test", "ui_prmd"), 0))
axes[0].set_ylabel("Correct reps flagged (%)")
pair(axes[1], ART / "kinecal-v2", ABL / "boosted", "Logistic", "Boosted trees", G, O, "(b) Model family", ("UI-PRMD\nCV", ("cv", "ui_prmd"), 0))
ws = [0, .1, .2, .3, .5, .7]; fa, det, fal = [], [], []
for w in ws:
    c = counts(ART / "kinecal-v2" if w == 0 else ABL / f"syn3_w{w}")
    fa.append(pct(*c[("test", "kinecal")][:2])); det.append(pct(*c[("test", "ui_prmd")][2:])); fal.append(pct(*c[("test", "kinecal_fallers")][:2]))
ax = axes[2]
ax.plot(ws, det, color=G, lw=2, marker="o", ms=4, label="UI-PRMD incorrect caught"); ax.plot(ws, fa, color=O, lw=2, marker="s", ms=4, label="KINECAL flagged")
ax.text(.7, det[-1] + 3, "Incorrect reps caught", ha="right", fontsize=7.5, color=INK); ax.text(.7, fa[-1] + 3, "Normal reps flagged", ha="right", fontsize=7.5, color=INK)
ax.set_xticks(ws, ["0", ".1", ".2", ".3", ".5", ".7"]); ax.set_ylim(0, 75); ax.set_xlabel("Synthetic share of incorrect-class weight"); ax.set_ylabel("% of held-out reps")
ax.set_title("(c) Synthetic-fault weight", loc="left"); ax.axvline(.3, color="#BBBBBB", lw=.8, ls=":"); ax.text(.31, 70, "chosen", fontsize=7, color="#666666")
fig.tight_layout(w_pad=1.2); save(fig, "ablations")

# ---------- D. synthetic faults (HAND: experiment log 2026-11-28, held-out people) ----------
faults = ["Too shallow", "Trunk lean", "Knee asymmetry", "Feet wider", "Feet narrower", "Arms moved"]
series = [("Real reps only (5 inputs)", [14, 91, 33, np.nan, np.nan, np.nan], GREY), ("+ 3 synthetic faults (5 inputs)", [87, 96, 60, 9, 9, 9], B),
          ("+ stance/arm inputs, 6 faults (deployed)", [75, 97, 51, 100, 95, 23], G)]
fig, ax = plt.subplots(figsize=(6.4, 2.6))
for k, (lab, vals, col) in enumerate(series):
    x = np.arange(6) + (k - 1) * 0.27; ax.bar(x, vals, 0.25, color=col, label=lab)
    for xi, v in zip(x, vals):
        if not np.isnan(v): ax.text(xi, v + 1.5, f"{v:.0f}", ha="center", fontsize=7, color=INK)
ax.set_xticks(range(6), faults); ax.set_ylim(0, 115); ax.set_yticks([0, 25, 50, 75, 100]); ax.set_ylabel("Synthetic faults caught (%)"); ax.grid(axis="x", visible=False)
ax.legend(loc="upper center", bbox_to_anchor=(.5, -0.14), ncol=3, fontsize=7.5)
save(fig, "synthetic-faults")

# ---------- E. shoulder abduction ----------
def ex(name):
    d = pd.read_csv(ART / name / "cv.csv"); return d.false_alarms.sum(), d.real_correct.sum(), d.caught.sum(), d.real_incorrect.sum()
vers = [("REHAB24-6\nonly", "rehab24-shoulder-abduction-cloud-s2"), ("UI-PRMD\nonly", "shoulder-abduction-v1"), ("Both, all\nlabels", "shoulder-abduction-cloud-v1"),
        ("Both, REHAB24\ncorrect only", "shoulder-abduction-cloud-v2"), ("+ height floor\n(deployed)", "shoulder-abduction-cloud-v3")]
fig, ax = plt.subplots(figsize=(5.6, 2.6))
for k, (lab, col, idx) in enumerate([("Incorrect reps caught", G, (2, 3)), ("Correct reps flagged", O, (0, 1))]):
    vals = [pct(ex(n)[idx[0]], ex(n)[idx[1]]) for _, n in vers]; x = np.arange(len(vers)) + (k - .5) * 0.38
    ax.bar(x, vals, 0.36, color=col, label=lab)
    for xi, v, (_, n) in zip(x, vals, vers): ax.text(xi, v + 1.5, f"{ex(n)[idx[0]]}/{ex(n)[idx[1]]}", ha="center", fontsize=6.5, color=INK)
ax.set_xticks(range(len(vers)), [v for v, _ in vers], fontsize=7.5); ax.set_ylim(0, 112); ax.set_yticks([0, 25, 50, 75, 100]); ax.set_ylabel("% of real reps, leave-one-person-out"); ax.grid(axis="x", visible=False)
ax.legend(loc="upper center", bbox_to_anchor=(.5, -0.2), ncol=2, fontsize=8)
save(fig, "shoulder-versions")

# ---------- F. per-person ----------
d = pd.read_csv(ART / "kinecal-v4/cv-logistic.csv"); d = d[d.source_dataset == "ui_prmd"]
rows = []
for pid, gp in d.groupby("participant_id"):
    c, i = gp[gp.label_correct == True], gp[gp.label_correct == False]
    rows.append((pid.split(":")[1], pct((i.probability_correct < .5).sum(), len(i)), pct((c.probability_correct < .5).sum(), len(c))))
rows.sort(key=lambda r: r[1]); fig, ax = plt.subplots(figsize=(4.4, 2.4)); y = np.arange(len(rows))
ax.hlines(y, [r[2] for r in rows], [r[1] for r in rows], color="#CCCCCC", lw=1.2, zorder=1)
ax.scatter([r[1] for r in rows], y, s=42, color=G, edgecolor="white", linewidth=1, label="Incorrect reps caught", zorder=3)
ax.scatter([r[2] for r in rows], y, s=42, color=O, marker="s", edgecolor="white", linewidth=1, label="Correct reps flagged", zorder=3)
ax.set_yticks(y, [r[0] for r in rows]); ax.set_xlim(-4, 104); ax.set_xlabel("% of that person's held-out reps"); ax.set_ylabel("UI-PRMD participant"); ax.grid(axis="y", visible=False)
ax.legend(loc="upper center", bbox_to_anchor=(.5, -0.25), ncol=2, fontsize=8)
save(fig, "per-person")

# ---------- G. score distribution ----------
te = pd.read_csv(ART / "kinecal-v4/test.csv"); cv = pd.read_csv(ART / "kinecal-v4/cv-logistic.csv"); al = pd.concat([te, cv])
groups = [("UI-PRMD incorrect", al[(al.source_dataset == "ui_prmd") & (al.label_correct == False)], O), ("UI-PRMD correct", al[(al.source_dataset == "ui_prmd") & (al.label_correct == True)], G),
          ("KINECAL adults (assumed correct)", al[al.source_dataset == "kinecal"], B), ("KINECAL fallers (assumed correct)", al[al.source_dataset == "kinecal_fallers"], B)]
fig, ax = plt.subplots(figsize=(5.4, 2.4)); rng = np.random.default_rng(0)
for k, (lab, gd, col) in enumerate(groups):
    ax.scatter(gd.probability_correct, k + rng.uniform(-.28, .28, len(gd)), s=9, color=col, alpha=.75, linewidth=0)
ax.axvline(.5, color="#555555", lw=.8, ls="--"); ax.text(.49, 3.55, "flagged", ha="right", fontsize=7.5, color="#555555"); ax.text(.51, 3.55, "accepted", ha="left", fontsize=7.5, color="#555555")
ax.set_yticks(range(4), [f"{l} (n={len(gd)})" for l, gd, _ in groups]); ax.set_ylim(-.6, 3.8); ax.set_xlim(-.02, 1.02); ax.set_xlabel("Model probability that the rep is correct (held-out)"); ax.grid(axis="y", visible=False)
save(fig, "score-distribution")
print("ok")
