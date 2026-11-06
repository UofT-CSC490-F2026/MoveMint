"""Plot per-task CORE accuracy changes (final minus baseline d20) as a pgfplots bar chart."""
import csv
import shutil
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
LABELS = {"hellaswag_zeroshot": "HellaSwag (0-shot)", "hellaswag": "HellaSwag", "jeopardy": "Jeopardy",
          "bigbench_qa_wikidata": "BB QA Wikidata", "arc_easy": "ARC-Easy", "arc_challenge": "ARC-Challenge",
          "copa": "COPA", "commonsense_qa": "CommonsenseQA", "piqa": "PIQA", "openbook_qa": "OpenBookQA",
          "lambada_openai": "LAMBADA", "winograd": "Winograd", "winogrande": "WinoGrande",
          "bigbench_dyck_languages": "BB Dyck languages", "agi_eval_lsat_ar": "AGIEval LSAT-AR",
          "bigbench_cs_algorithms": "BB CS algorithms", "bigbench_operators": "BB operators",
          "bigbench_repeat_copy_logic": "BB repeat-copy logic", "squad": "SQuAD", "coqa": "CoQA",
          "boolq": "BoolQ", "bigbench_language_identification": "BB language ID"}


def main():
    with (BASE / "data" / "d20_task_comparison.csv").open(encoding="utf-8") as source:
        rows = sorted(csv.DictReader(source), key=lambda r: float(r["accuracy_delta_pp"]))
    names = [LABELS.get(r["task"], r["task"].replace("_", " ")) for r in rows]
    coords = " ".join(f"({float(r['accuracy_delta_pp']):.3f},{i})" for i, r in enumerate(rows))
    tex = [r"\documentclass[tikz,border=4pt]{standalone}", r"\usepackage{pgfplots}",
           r"\pgfplotsset{compat=1.18}", r"\begin{document}\begin{tikzpicture}",
           r"\begin{axis}[xbar,width=11cm,height=12cm,bar width=6pt,xmin=-5,xmax=5.5,grid=major,"
           r"xlabel={Accuracy change, combined minus baseline (percentage points)},"
           rf"ytick={{0,...,{len(rows)-1}}},yticklabels={{{','.join('{'+n+'}' for n in names)}}},"
           rf"ymin=-0.7,ymax={len(rows)-0.3},tick label style={{font=\small}},y dir=normal]",
           rf"\addplot[fill=blue!55,draw=blue!70!black] coordinates {{{coords}}};",
           r"\draw[black,thin] (axis cs:0,-0.7) -- (axis cs:0," + f"{len(rows)-0.3}" + ");",
           r"\end{axis}\end{tikzpicture}\end{document}"]
    out = BASE / "figures" / "d20_task_deltas.tex"
    out.write_text("\n".join(tex) + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdflatex", "-interaction=nonstopmode", "-output-directory", tmp, str(out)],
                       check=True, stdout=subprocess.DEVNULL)
        shutil.copy(Path(tmp) / out.with_suffix(".pdf").name, out.with_suffix(".pdf"))


if __name__ == "__main__":
    main()
