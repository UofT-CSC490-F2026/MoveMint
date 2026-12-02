"""Likert figure for the 1-2 Dec patient user study (8 responses, Google Form export)."""
import sys
import numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Nimbus Roman", "Liberation Serif", "DejaVu Serif"], "font.size": 9,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False, "pdf.fonttype": 42})
# counts: strongly disagree, disagree, neutral, agree, strongly agree
items = [("The spoken coaching was clear and helpful", [0, 0, 0, 6, 2]), ("I knew where to stand for the camera", [0, 0, 1, 4, 3]),
         ("I felt safe doing the exercise", [0, 0, 1, 2, 5]), ("I always knew how to pause, stop or get help", [0, 0, 2, 4, 2]),
         ("The summary at the end was easy to understand", [0, 0, 2, 4, 2]), ("I could read the screen from where I stood", [0, 1, 1, 3, 3]),
         ("Getting started (code and safety check) was easy", [0, 1, 2, 3, 2]), ("I'm comfortable with the camera, knowing video stays on my device", [0, 0, 3, 3, 2])]
cols = ["#B5531A", "#E39A5C", "#C9C9C9", "#6DBBA6", "#1F8A70"]; labs = ["Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree"]
fig, ax = plt.subplots(figsize=(6.6, 2.7)); y = np.arange(len(items))[::-1]
for yi, (name, c) in zip(y, items):
    left = -(c[0] + c[1] + c[2] / 2)
    for k, v in enumerate(c):
        if v:
            ax.barh(yi, v, left=left, color=cols[k], height=0.62, edgecolor="white", linewidth=1.5)
            ax.text(left + v / 2, yi, str(v), ha="center", va="center", fontsize=7.5, color="white" if k in (0, 4) else "#222222")
        left += v
ax.set_yticks(y, [n for n, _ in items]); ax.tick_params(axis="y", length=0); ax.axvline(0, color="#777777", lw=0.6)
ax.set_xlim(-3.2, 8.2); ax.set_xticks([-2, 0, 2, 4, 6, 8], ["2", "0", "2", "4", "6", "8"]); ax.set_xlabel("Number of testers (of 8)")
ax.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in cols[1:]], labs[1:], loc="upper center", bbox_to_anchor=(0.3, -0.2), ncol=4, fontsize=7.5, frameon=False)
fig.savefig(sys.argv[1] + "/user-study.pdf", bbox_inches="tight"); fig.savefig(sys.argv[1] + "/user-study.png", dpi=170, bbox_inches="tight")
