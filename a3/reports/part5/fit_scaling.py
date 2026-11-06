"""Freeze a three-point BPB scaling prediction without reading d14/d20 scores."""
import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
FIGURES = BASE / "figures"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fit(rows):
    x = [math.log(row["scaling_params"] / 1e8) for row in rows]
    y = [math.log(row["val_bpb"]) for row in rows]
    mx, my = sum(x)/len(x), sum(y)/len(y)
    slope = sum((a-mx)*(b-my) for a, b in zip(x, y)) / sum((a-mx)**2 for a in x)
    return {"a": math.exp(my-slope*mx), "alpha": -slope}


def predict(coefficients, n):
    return coefficients["a"] * (n/1e8)**(-coefficients["alpha"])


def main():
    calibration = json.loads((DATA / "scaling_calibration_three.json").read_text(encoding="utf-8"))
    rows = sorted(calibration["runs"], key=lambda row: row["depth"])
    assert [row["depth"] for row in rows] == [8, 10, 12]
    targets = json.loads((DATA / "scaling_targets.json").read_text(encoding="utf-8"))
    assert [row["depth"] for row in targets] == [14, 20]
    coefficients = fit(rows)
    loo = [{"omitted_depth": omitted["depth"],
            **fit([row for row in rows if row["depth"] != omitted["depth"]])} for omitted in rows]
    predictions = []
    for target in targets:
        sensitivity = [predict(model, target["scaling_params"]) for model in loo]
        predictions.append({**target, "predicted_bpb": predict(coefficients, target["scaling_params"]),
                            "loo_min": min(sensitivity), "loo_max": max(sensitivity)})
    payload = {"method": "OLS log(BPB) against log(N_scaling/100M); no loss floor",
               "equation": "BPB = a * (N_scaling / 100000000)^(-alpha)",
               "N_definition": "transformer_matrices + lm_head, not total parameter count",
               "D_rule": "Approximately 12*N_scaling, rounded to whole global batches",
               "calibration_sha256": digest(calibration), "target_counts_sha256": digest(targets),
               "coefficients": coefficients, "calibration_depths": [8, 10, 12],
               "predictions": predictions, "leave_one_out_fits": loo,
               "range_interpretation": "Leave-one-out sensitivity, not a statistical confidence interval",
               "limitations": ["Three points and two fitted parameters leave one residual degree of freedom",
                               "No seed replication, loss floor, or independent variation of N and D",
                               "LOO spread does not cover model-form, evaluation-sampling or seed uncertainty",
                               "d20 training has finished, but d20 validation/evaluation was deferred",
                               "d14 final evaluation was not used; it is a prospective check of this fit"]}
    frozen = DATA / "scaling_prediction_three_point.json"
    if frozen.exists():
        saved = json.loads(frozen.read_text(encoding="utf-8"))
        assert all(saved[key] == value for key, value in payload.items()), "Frozen prediction changed; preserve original"
        payload = saved
    else:
        payload["frozen_at_utc"] = datetime.now(timezone.utc).isoformat()
        frozen.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with (DATA / "scaling_three_points.csv").open("w", newline="", encoding="utf-8") as output:
        fields = ["depth", "scaling_params", "total_params", "tokens", "val_bpb", "fitted_bpb", "actual_minus_fit"]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            fitted = predict(coefficients, row["scaling_params"])
            writer.writerow({**{key: row[key] for key in fields[:5]}, "fitted_bpb": fitted,
                             "actual_minus_fit": row["val_bpb"]-fitted})
    a, alpha = coefficients["a"], coefficients["alpha"]
    method_md = [
        "We fit BPB = a * (N/100M)^(-alpha) by log-log least squares to final-architecture runs "
        "d8, d10 and d12, with D approximately 12N, and freeze the d20 prediction before viewing its "
        "validation result. d14 is a held-out check, not a fitted observation.", "",
        "N is nanochat's scaling-parameter count: all transformer-block parameters plus the output "
        "language-model head (`transformer_matrices + lm_head`). It excludes input token embeddings, "
        "value embeddings and the separate scalar/gating parameter group (including Peri-LN gains). "
        "D counts training-token exposures; D approximately 12N uses this same N, rounded to whole global batches."]
    md = ["# Frozen three-point scaling prediction", "",
          f"Frozen at {payload['frozen_at_utc']}; fits only d8, d10, d12. Neither d14 nor d20 final scores were used.", "",
          f"**BPB(N) = {a:.8f} × (N / 100,000,000)^(-{alpha:.8f})**", "",
          "N means transformer-matrix plus output-head parameters. Actual training exposures are approximately D=12N.", "",
          "| Calibration | Scaling parameters | Actual training tokens | Validation BPB |", "|---|---:|---:|---:|"]
    md += [f"| d{r['depth']} | {r['scaling_params']:,} | {r['tokens']:,} | {r['val_bpb']:.6f} |" for r in rows]
    md += ["", "| Target | Predicted BPB | Leave-one-out sensitivity range |", "|---|---:|---:|"]
    md += [f"| d{r['depth']} | {r['predicted_bpb']:.6f} | {r['loo_min']:.6f}–{r['loo_max']:.6f} |" for r in predictions]
    md += ["", "The sensitivity range is **not a confidence interval**. Three points leave only one residual degree "
           "of freedom. The no-floor power law is a local recipe extrapolation; model size and data both grow. "
           "The range excludes important uncertainty from the curve form, seed and evaluation sample. "
           "A three-parameter floor fit on three points would have no residual degrees of freedom and is omitted.", "",
           "Treat d14 as an additional prospective check. If an updated four-point fit is made later, "
           "keep this original prediction and label the new one separately. Record prediction error only after final evaluations."]
    md += ["", "### Discussion: relation to Chinchilla", "",
           "The Chinchilla approach discussed in lecture jointly models loss in terms of parameters N and "
           "training tokens D to choose their allocation under a compute budget "
           "([Hoffmann et al., 2022](https://arxiv.org/abs/2203.15556)). Our US$130 total compute budget "
           "supported a small calibration suite plus the final d20 run, rather than a broad grid varying N and D "
           "independently. Four calibration sizes were planned, but only d8, d10 and d12 had completed "
           "evaluation when we chose to freeze the prediction while d14 was still pending. We retained "
           "d14 as a held-out check and deferred d20 evaluation until after freezing. Thus three points "
           "reflect the timing of this prediction, not a claim that three runs are sufficient for full scaling analysis. "
           "We use a simpler power law because three calibration runs at D approximately 12N cannot determine Chinchilla's five loss constants "
           "or separate parameter and data effects. Our prediction therefore evaluates scaling along the "
           "chosen recipe; it does not establish a compute-optimal model/token allocation."]
    literature_md = [
           "[Kaplan et al. (2020)](https://arxiv.org/abs/2001.08361) report empirical power-law relationships "
           "between next-token loss and model size, data and compute, motivating our two-parameter fit.", "",
           "[Hoffmann et al. (2022), Chinchilla, Section 3.3](https://arxiv.org/pdf/2203.15556) model loss as "
           "L(N,D) = E + A/N^alpha + B/D^beta. Three observations cannot determine its five constants; "
           "our fixed D/N also prevents separating model and data effects. We therefore estimate a local "
           "power law from our own BPB results. If a positive loss floor causes flattening at larger sizes, "
           "we expect our no-floor extrapolation to be optimistic: d20's actual BPB should exceed the prediction. "
           "This is a testable model-form expectation, not a guaranteed error direction.", "",
           "The ratio 12 comes from the training recipe, not a measured optimum. For compute comparisons, "
           "C approximately 6ND is a leading-order training-FLOP proxy, not measured FLOPs or dollar cost; "
           "attention and other operations add overhead. Our fit predicts loss along this recipe."]
    metric_md = [
           "Bits per byte (BPB) expresses held-out negative log-likelihood per byte of text: "
           "BPB = total NLL in nats / (ln(2) * total evaluated bytes). Lower is better. "
           "The implementation is nanochat/nanochat/loss_eval.py::evaluate_bpb; zero-byte special tokens "
           "are excluded. We use this recorded validation metric to extrapolate next-token loss. "
           "All runs share one tokenizer, so on identical text BPB is a fixed rescaling of token cross-entropy: "
           "convenient rather than necessary. CORE and paired questions separately assess downstream abilities."]
    md = ["# Scaling methodology and prediction", "", "## Metric and literature rationale", "",
          *method_md, "", *metric_md, "", *literature_md, "", "## Frozen three-point scaling prediction", "", *md[2:]]
    (BASE / "SCALING_PREDICTION.md").write_text("\n".join(md)+"\n", encoding="utf-8")
    tex = [r"\subsection{Frozen scaling prediction from three small models}\label{p5:scaling}",
           r"Before evaluating d20, we fit the completed d8, d10 and d12 validation BPB values "
           r"(0.948802, 0.899220 and 0.853744). We define $N$ as transformer-matrix plus output-head "
           r"parameters: 41.943M, 70.124M and 110.101M. These runs process 0.503B, 0.841B and 1.321B "
           r"tokens, respectively, following $D\approx12N$ after batch rounding. This estimates scaling "
           r"along that training recipe, rather than separate parameter and token effects.",
           r"Regressing $\log(\mathrm{BPB})$ on $\log(N/10^8)$ gives",
           rf"\[\widehat{{\mathrm{{BPB}}}}(N)={a:.6f}\left(\frac{{N}}{{10^8}}\right)^{{-{alpha:.6f}}}.\]",
           r"\begin{table}[H]\centering\small",
           r"\caption{Predictions frozen using d8/d10/d12 only, before d14 final evaluation and deferred d20 evaluation.}",
           r"\label{p5:scaling-predictions}",
           r"\begin{tabular}{lrrr}\toprule Target & Scaling parameters & Predicted BPB & LOO range \\ \midrule"]
    tex += [f"d{r['depth']} & {r['scaling_params']/1e6:.3f}M & {r['predicted_bpb']:.6f} & "
            f"{r['loo_min']:.6f}--{r['loo_max']:.6f}" + r" \\" for r in predictions]
    tex += [r"\bottomrule\end{tabular}\end{table}",
            r"The range comes from three leave-one-out refits, each on two calibration points; "
            r"it measures sensitivity and is not a confidence interval. Three points and two fitted "
            r"parameters leave only one residual degree of freedom. The no-floor form, single training "
            r"seed and long extrapolation add uncertainty absent from that range. We do not fit a "
            r"three-parameter loss-floor model to only three observations. The original prediction "
            r"will be retained if a separate four-point update is made after d14 finishes. D20 training "
            r"began before this prediction, as requested, but validation and final evaluation were deferred; "
            r"its actual BPB and prediction error remain to be measured.",
            r"\begin{figure}[H]\centering\includegraphics[width=0.76\linewidth]{part5/figures/scaling_three_point.pdf}",
            r"\caption{Three calibration points and frozen extrapolations. Dotted curves are leave-one-out sensitivity fits, not confidence bounds.}",
            r"\label{p5:scaling-figure}\end{figure}", "",
            r"\paragraph{Discussion: relation to Chinchilla.}",
            r"The Chinchilla approach discussed in lecture jointly models loss in terms of parameters "
            r"$N$ and training tokens $D$ to choose their allocation under a compute budget~\cite{hoffmann}. "
            r"Our US\$130 total compute budget supported a small calibration suite plus the final d20 run, "
            r"rather than a broad grid varying $N$ and $D$ independently. Four calibration sizes were "
            r"planned, but only d8, d10 and d12 had completed evaluation when we chose to freeze the "
            r"prediction while d14 was still pending. We retained d14 as a held-out check and deferred "
            r"d20 evaluation until after freezing. Thus three points reflect the timing of this prediction, "
            r"not a claim that three runs are sufficient for full scaling analysis. "
            r"We use a simpler power law because three calibration runs at $D\approx12N$ cannot determine "
            r"Chinchilla's five loss constants or separate parameter and data effects. Our prediction "
            r"therefore evaluates scaling along the chosen recipe; it does not establish a compute-optimal "
            r"model/token allocation."]
    prediction_tex = "\n\n".join(tex[:4])+"\n\n"+"\n".join(tex[4:])+"\n"
    literature_tex = [
            r"Kaplan et al.~\cite{kaplan} report empirical power-law relationships between language-model "
            r"next-token loss and model size, data and compute, motivating our two-parameter fit.", "",
            r"Hoffmann et al.'s Chinchilla analysis~\cite[Section 3.3]{hoffmann} models loss as",
            r"\[L(N,D)=E+\frac{A}{N^\alpha}+\frac{B}{D^\beta}.\]",
            r"Three observations cannot determine its five constants; our fixed $D/N$ also prevents "
            r"separating model and data effects. We therefore estimate a local power law from our own "
            r"BPB results. If a positive loss floor causes flattening at larger sizes, we expect our "
            r"no-floor extrapolation to be optimistic: d20's actual BPB should exceed the prediction. "
            r"This is a testable model-form expectation, not a guaranteed error direction.", "",
            r"The ratio 12 comes from the training recipe, not a measured optimum. For compute "
            r"comparisons, $C\approx6ND$ is a leading-order training-FLOP proxy~\cite{hoffmann}, "
            r"not measured FLOPs or dollar cost; attention and other operations add overhead. "
            r"Our fit predicts loss along this recipe."]
    metric_tex = [
            r"Bits per byte (BPB) expresses held-out negative log-likelihood per byte of text:",
            r"\[\mathrm{BPB}=\frac{\text{total negative log-likelihood in nats}}{\ln(2)\,\text{total evaluated bytes}}.\]",
            r"Lower is better. Nanochat's \texttt{evaluate\_bpb} implementation in "
            r"\texttt{nanochat/loss\_eval.py} excludes zero-byte special tokens. We use this recorded "
            r"validation metric to extrapolate next-token loss. All runs share one tokenizer, so on "
            r"identical text BPB is a fixed rescaling of token cross-entropy: convenient rather than "
            r"necessary. CORE and paired questions separately assess downstream abilities."]
    method_tex = [
        r"We fit $\mathrm{BPB}=a(N/10^8)^{-\alpha}$ by log-log least squares to final-architecture "
        r"runs d8, d10 and d12, with $D\approx12N$, and freeze the d20 prediction before viewing its "
        r"validation result. D14 is a held-out check, not a fitted observation.", "",
        r"Here $N$ is nanochat's scaling-parameter count: all transformer-block parameters plus the "
        r"output language-model head (\texttt{transformer\_matrices + lm\_head}). It excludes input "
        r"token embeddings, value embeddings and the separate scalar/gating parameter group "
        r"(including Peri-LN gains). $D$ counts training-token exposures; $D\approx12N$ uses this "
        r"same $N$, rounded to whole global batches."]
    rationale_tex = [r"\subsection{Scaling methodology: metric and literature rationale}\label{p5:scaling-methodology}",
                     "", *method_tex, "", *metric_tex, "", *literature_tex]
    (BASE / "scaling_prediction.tex").write_text(
        "\n".join(rationale_tex)+"\n\n"+prediction_tex, encoding="utf-8")
    FIGURES.mkdir(exist_ok=True)
    plot = [r"\documentclass[tikz,border=4pt]{standalone}", r"\usepackage{pgfplots}",
            r"\pgfplotsset{compat=1.18}", r"\begin{document}\begin{tikzpicture}",
            r"\begin{axis}[width=12cm,height=6.5cm,xmode=log,ymode=log,",
            r"xlabel={Scaling parameters (millions)},ylabel={Validation bits per byte},",
            r"xmin=35,xmax=520,ymin=0.69,ymax=0.99,grid=both,",
            r"xtick={41.943232,70.123820,110.100912,164.233804,435.160240},",
            r"xticklabels={41.9,70.1,110.1,164.2,435.2},",
            r"ytick={0.70,0.75,0.80,0.85,0.90,0.95},",
            r"yticklabels={0.70,0.75,0.80,0.85,0.90,0.95},",
            r"legend style={font=\small,at={(0.98,0.98)},anchor=north east},tick label style={font=\small}]"]
    for index, model in enumerate(loo):
        plot += [rf"\addplot[gray!65,dotted,domain=40:460,samples=100] {{{model['a']:.12f}*(x/100)^(-{model['alpha']:.12f})}};"]
        if index == 0:
            plot += [r"\addlegendentry{Leave-one-out fits}"]
        else:
            plot[-1] = plot[-1].replace("[gray!65,", "[forget plot,gray!65,")
    plot += [rf"\addplot[blue,thick,domain=40:460,samples=100] {{{a:.12f}*(x/100)^(-{alpha:.12f})}};",
             r"\addlegendentry{Three-point fit}",
             r"\addplot[only marks,mark=*,blue] coordinates {"+" ".join(f"({r['scaling_params']/1e6},{r['val_bpb']})" for r in rows)+"};",
             r"\addlegendentry{d8/d10/d12 observed}",
             r"\addplot[only marks,mark=diamond*,red] coordinates {"+" ".join(f"({r['scaling_params']/1e6},{r['predicted_bpb']})" for r in predictions)+"};",
             r"\addlegendentry{d14/d20 predictions}", r"\end{axis}\end{tikzpicture}\end{document}"]
    (FIGURES / "scaling_three_point.tex").write_text("\n".join(plot)+"\n", encoding="utf-8")
    print(json.dumps({"frozen_at_utc":payload["frozen_at_utc"],"coefficients":coefficients,"predictions":predictions}, indent=2))


if __name__ == "__main__":
    main()
