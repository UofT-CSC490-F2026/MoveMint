"""Plot d20 training loss (baseline vs combined) from W&B history exports."""
import csv
import shutil
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
RUNS = {"final-d20": ("Peri-LN + RRRN", "blue,thick"), "baseline-d20": ("Baseline", "black,dashed,thick")}


def load(run):
    with (BASE / "data" / run / "history.csv").open(encoding="utf-8") as source:
        rows = [r for r in csv.DictReader(source) if r.get("train/loss")]
    return {int(float(r["step"])): float(r["train/loss"]) for r in rows}


def main():
    curves = {run: load(run) for run in RUNS}
    shared = sorted(set(curves["baseline-d20"]) & set(curves["final-d20"]))
    tex = [r"\documentclass[tikz,border=4pt]{standalone}", r"\usepackage{pgfplots}",
           r"\usepgfplotslibrary{groupplots}", r"\pgfplotsset{compat=1.18}",
           r"\begin{document}\begin{tikzpicture}",
           r"\begin{groupplot}[group style={group size=1 by 2,vertical sep=1.6cm},width=12cm,"
           r"grid=major,xmin=0,xmax=5000,tick label style={font=\small},label style={font=\small}]",
           r"\nextgroupplot[height=6cm,ymin=2.3,ymax=4.0,ylabel={Training loss (smoothed)},"
           r"legend style={font=\small,at={(0.98,0.98)},anchor=north east}]"]
    for run, (label, color) in RUNS.items():
        coords = " ".join(f"({s},{l:.5f})" for s, l in sorted(curves[run].items()) if s >= 100)
        tex += [rf"\addplot[{color}] coordinates {{{coords}}};", rf"\addlegendentry{{{label}}}"]
    diff = " ".join(f"({s},{curves['final-d20'][s]-curves['baseline-d20'][s]:.5f})" for s in shared if s >= 100)
    tex += [r"\nextgroupplot[height=4.5cm,xlabel={Optimizer step},ylabel={Combined $-$ baseline loss},yticklabel style={/pgf/number format/fixed,/pgf/number format/precision=2},scaled y ticks=false]",
            rf"\addplot[red,thick] coordinates {{{diff}}};",
            r"\addplot[black,thin,dashed,domain=0:5000] {0};",
            r"\end{groupplot}\end{tikzpicture}\end{document}"]
    out = BASE / "figures" / "d20_training_loss.tex"
    out.write_text("\n".join(tex) + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdflatex", "-interaction=nonstopmode", "-output-directory", tmp, str(out)],
                       check=True, stdout=subprocess.DEVNULL)
        shutil.copy(Path(tmp) / out.with_suffix(".pdf").name, out.with_suffix(".pdf"))


if __name__ == "__main__":
    main()
