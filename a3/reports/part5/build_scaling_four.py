"""Verify the frozen four-run fit, then display the held-out d20 results."""
import csv
import hashlib
import json
import math
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fit(rows):
    """Least-squares fit of log(BPB) = log(a) - alpha * log(N / 1e8)."""
    x = [math.log(row["scaling_params"] / 1e8) for row in rows]
    y = [math.log(row["val_bpb"]) for row in rows]
    mx, my = sum(x)/len(x), sum(y)/len(y)
    slope = sum((a-mx)*(b-my) for a, b in zip(x, y)) / sum((a-mx)**2 for a in x)
    return {"a": math.exp(my-slope*mx), "alpha": -slope}


def predict(coefficients, n):
    return coefficients["a"] * (n/1e8)**(-coefficients["alpha"])

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"


def close(a, b):
    """Exact up to last-digit libm differences between platforms."""
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    return math.isclose(a, b, rel_tol=1e-12)


def main():
    calibration = json.loads((DATA / "scaling_calibration_four.json").read_text())
    frozen = json.loads((DATA / "scaling_prediction_four_point.json").read_text())
    rows = calibration["runs"]
    assert [r["depth"] for r in rows] == [8, 10, 12, 14]
    assert digest(calibration) == frozen["calibration_sha256"]
    coefficients = fit(rows)
    assert close(coefficients, frozen["coefficients"])
    assert close(predict(coefficients, frozen["target"]["scaling_params"]), frozen["predicted_bpb"])
    for model in frozen["leave_one_out_fits"]:
        assert close(fit([r for r in rows if r["depth"] != model["omitted_depth"]]), {
            k: model[k] for k in ("a", "alpha")})
    a, alpha = coefficients["a"], coefficients["alpha"]
    results = json.loads((DATA / "d20_comparison_summary.json").read_text())
    actual_bpb = results["final_posttrain_val_bpb"]
    error = actual_bpb - frozen["predicted_bpb"]
    relative_error = 100*abs(error)/actual_bpb
    equation = rf"\widehat{{\mathrm{{BPB}}}}(N)={a:.6f}\left(\frac{{N}}{{10^8}}\right)^{{-{alpha:.6f}}}"
    tex = [
        r"\subsection{Scaling methodology: metric and literature rationale}\label{p5:scaling-methodology}",
        r"We fit $\mathrm{BPB}=a(N/10^8)^{-\alpha}$ by log-log least squares to final-architecture "
        r"runs d8, d10, d12 and d14 at $D\approx12N$, then predict d20 before evaluating it.",
        r"Here $N$ counts all transformer-block parameters plus the output language-model head. "
        r"It excludes input token embeddings, value "
        r"embeddings and the separate scalar/gating group, including Peri-LN gains. $D$ counts "
        r"training-token exposures; $D\approx12N$ uses this same $N$, rounded to whole global batches.",
        r"Bits per byte (BPB) measures held-out next-token loss per byte of text:",
        r"\[\mathrm{BPB}=\frac{\text{total negative log-likelihood in nats}}{\ln(2)\,\text{total evaluated bytes}}.\]",
        r"Lower is better. Nanochat's \texttt{evaluate\_bpb} excludes zero-byte special tokens. "
        r"All runs share one tokenizer, so on identical text BPB is a fixed rescaling of token "
        r"cross-entropy: convenient rather than necessary. CORE and paired questions separately "
        r"assess downstream abilities.",
        r"Kaplan et al.~\cite{kaplan} report empirical power laws relating next-token loss to "
        r"model size, data and compute. Hoffmann et al.'s Chinchilla analysis~\cite[Section 3.3]{hoffmann} models",
        r"\[L(N,D)=E+\frac{A}{N^\alpha}+\frac{B}{D^\beta}.\]",
        r"Four observations cannot determine its five constants; fixed $D/N$ also prevents separating "
        r"model and data effects. We therefore fit a local two-parameter power law to our own results. "
        r"If a positive loss floor causes flattening, we expect our no-floor extrapolation to be "
        r"optimistic: actual d20 BPB would exceed its prediction. This is a testable expectation, "
        r"not a guaranteed error direction.",
        r"The ratio 12 comes from the recipe, not a measured optimum. For compute comparisons, "
        r"$C\approx6ND$ is a leading-order training-FLOP proxy~\cite{hoffmann}; attention and other "
        r"operations add overhead. It is not measured FLOPs or dollar cost.",
        r"\subsection{Scaling prediction}\label{p5:scaling}",
        r"Table~\ref{p5:scaling-calibration} includes all four calibration runs. "
        r"We use final post-training validation BPB consistently for all four sizes.",
        r"\begin{table}[H]\centering\small",
        r"\caption{Four-point calibration for the final combined architecture. $N$ is the scaling count, not total parameters.}",
        r"\label{p5:scaling-calibration}",
        r"\begin{tabular}{lrrr}\toprule Model & $N$ (millions) & $D$ (billions) & Validation BPB \\ \midrule",
    ]
    tex += [f"d{r['depth']} & {r['scaling_params']/1e6:.3f} & {r['tokens']/1e9:.3f} & {r['val_bpb']:.6f}" + r" \\" for r in rows]
    tex += [r"\bottomrule\end{tabular}\end{table}",
            rf"The fit is \[{equation}.\]",
            rf"For d20 ($N=435.160$M), it predicts \textbf{{BPB {frozen['predicted_bpb']:.6f}}}. "
            rf"Four leave-one-out refits give {frozen['loo_min']:.6f}--{frozen['loo_max']:.6f}; "
            r"this is a sensitivity range, not a confidence interval. Four observations and two "
            r"fitted parameters leave two residual degrees of freedom; seed, evaluation-sampling "
            r"and curve-form uncertainty are absent from this range.",
            rf"This prediction was frozen at \texttt{{{frozen['frozen_at_utc'][:19].replace('T', ' ')}}} UTC, "
            r"before launching d20's BPB/CORE evaluation. D20 training had already completed; "
            r"its validation and final evaluation were deferred until after prediction.",
            rf"D20's measured validation BPB is \textbf{{{actual_bpb:.6f}}}, giving an "
            rf"actual-minus-predicted error of $+{error:.6f}$ ({relative_error:.2f}\% absolute relative error). "
            r"The fit is optimistic, consistent with the anticipated loss-floor risk. The observation "
            r"also lies above the leave-one-out range, illustrating that this range omits curve-form "
            r"uncertainty. D20 remains excluded from fitting; its CORE result is reported in "
            r"Section~\ref{p5:results}.",
            r"\begin{figure}[H]\centering\includegraphics[width=0.76\linewidth]{part5/figures/scaling_four_point.pdf}",
            r"\caption{Fit to all four calibration runs, frozen d20 prediction and held-out d20 observation. "
            r"Dotted curves show leave-one-out sensitivity, not confidence bounds.}",
            r"\label{p5:scaling-figure}\end{figure}",
            r"\paragraph{Discussion: relation to Chinchilla.}",
            r"Chinchilla, discussed in lecture, seeks a compute-optimal allocation between model "
            r"parameters and training tokens~\cite{hoffmann}. Our budget of roughly US\$100 per run, with credits reserved for future reruns, supported four "
            r"calibration sizes and d20, rather than a broad grid varying $N$ and $D$ independently. "
            r"Four points cannot determine "
            r"Chinchilla's five loss constants. Our simpler fit predicts loss along the chosen "
            r"$D\approx12N$ recipe; it does not establish a compute-optimal allocation."]
    (BASE / "scaling_four_point.tex").write_text("\n\n".join(tex) + "\n", encoding="utf-8")
    with (DATA / "scaling_four_points.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(["depth", "scaling_params", "tokens", "val_bpb", "fitted_bpb", "actual_minus_fit"])
        for row in rows:
            fitted = predict(coefficients, row["scaling_params"])
            writer.writerow([row["depth"], row["scaling_params"], row["tokens"], row["val_bpb"], fitted, row["val_bpb"]-fitted])
    md = ["# Scaling prediction from all four calibration runs", "", frozen["timing"], "", f"Frozen: {frozen['frozen_at_utc']}", "",
          f"BPB = {a:.8f} * (N/100M)^(-{alpha:.8f}); fitted on d8/d10/d12/d14 at D approximately 12N.", "",
          f"**d20 prediction: {frozen['predicted_bpb']:.6f} BPB.** "
          f"LOO sensitivity {frozen['loo_min']:.6f}–{frozen['loo_max']:.6f}, not a confidence interval.", "",
          "N = transformer-block + output-head parameters; excludes input/value embeddings and the separate scalar/gating group. "
          "The four-point fit has two residual degrees of freedom and does not identify independent N and D effects.", "",
          "The default analysis includes every calibration size: d8, d10, d12 and d14. "
          f"Actual d20 BPB: {actual_bpb:.6f}; actual-minus-predicted {error:+.6f}; "
          f"absolute relative error {relative_error:.2f}%. D20 is excluded from fitting. "
          "Its observation lies above the LOO sensitivity range. The report uses scaling_four_point.tex."]
    (BASE / "SCALING_FOUR_POINT.md").write_text("\n".join(md)+"\n", encoding="utf-8")
    plot = [r"\documentclass[tikz,border=4pt]{standalone}", r"\usepackage{pgfplots}",
            r"\pgfplotsset{compat=1.18}", r"\begin{document}\begin{tikzpicture}",
            r"\begin{axis}[width=12cm,height=6.5cm,xmode=log,ymode=log,",
            r"xlabel={Scaling parameters (millions)},ylabel={Validation bits per byte},",
            r"xmin=35,xmax=520,ymin=0.69,ymax=0.99,grid=both,",
            r"xtick={41.943232,70.123820,110.100912,164.233804,435.160240},",
            r"xticklabels={41.9,70.1,110.1,164.2,435.2},",
            r"ytick={0.70,0.75,0.80,0.85,0.90,0.95},yticklabels={0.70,0.75,0.80,0.85,0.90,0.95},",
            r"legend style={font=\small,at={(0.98,0.98)},anchor=north east},tick label style={font=\small}]"]
    for i, model in enumerate(frozen["leave_one_out_fits"]):
        style = "gray!65,dotted" if i == 0 else "forget plot,gray!65,dotted"
        plot += [rf"\addplot[{style},domain=40:460,samples=100] {{{model['a']:.12f}*(x/100)^(-{model['alpha']:.12f})}};"]
        if i == 0:
            plot += [r"\addlegendentry{Leave-one-out fits}"]
    plot += [rf"\addplot[blue,thick,domain=40:460,samples=100] {{{a:.12f}*(x/100)^(-{alpha:.12f})}};",
             r"\addlegendentry{Four-point fit}"]
    coords = " ".join(f"({r['scaling_params']/1e6},{r['val_bpb']})" for r in rows)
    plot += [r"\addplot[only marks,mark=*,blue] coordinates {"+coords+"};",
             r"\addlegendentry{d8/d10/d12/d14 observed}",
             rf"\addplot[only marks,mark=diamond*,red] coordinates {{({frozen['target']['scaling_params']/1e6},{frozen['predicted_bpb']})}};",
             r"\addlegendentry{d20 prediction}",
             rf"\addplot[only marks,mark=x,mark size=3pt,thick,black] coordinates {{({frozen['target']['scaling_params']/1e6},{actual_bpb})}};",
             r"\addlegendentry{d20 observed}", r"\end{axis}\end{tikzpicture}\end{document}"]
    (BASE / "figures/scaling_four_point.tex").write_text("\n".join(plot)+"\n", encoding="utf-8")
    print(json.dumps({"coefficients": coefficients, "d20_prediction": frozen["predicted_bpb"]}, indent=2))


if __name__ == "__main__":
    main()
