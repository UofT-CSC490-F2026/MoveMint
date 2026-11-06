"""Compare supplied baseline and completed final d20 artifacts without GPU work."""
import csv
import hashlib
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"


def read_scores(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return {row[0].strip(): {"accuracy": float(row[1]) if row[1].strip() else None,
                                "centered": float(row[2])}
                for row in list(csv.reader(source))[1:] if row}


def main():
    baseline_dir, final_dir = DATA / "baseline-d20", DATA / "final-d20"
    bm = json.loads((baseline_dir / "meta_004980.json").read_text())
    fm = json.loads((final_dir / "meta_004980.json").read_text())
    baseline_csv = baseline_dir / "baseline-d20-s42_004980.csv"
    final_csv = final_dir / "final-d20-s42_004980.csv"
    b, f = read_scores(baseline_csv), read_scores(final_csv)
    assert b.keys() == f.keys() and len(b) == 23
    assert json.loads((final_dir / "eval.json").read_text())["returncode"] == 0
    matched = ["seed", "fp8", "fp8_recipe", "depth", "aspect_ratio", "head_dim", "max_seq_len",
               "window_pattern", "target_param_data_ratio", "device_batch_size", "embedding_lr",
               "unembedding_lr", "weight_decay", "matrix_lr", "scalar_lr", "warmup_steps",
               "warmdown_ratio", "final_lr_frac"]
    assert all(bm["user_config"][key] == fm["user_config"][key] for key in matched)
    assert (bm["step"], bm["total_batch_size"], bm["world_size"]) == (fm["step"], fm["total_batch_size"], fm["world_size"])
    assert bm["model_config"]["peri_ln"] is False and fm["model_config"]["peri_ln"] is True
    assert bm["model_config"]["rope_pattern"] == "R" and fm["model_config"]["rope_pattern"] == "RRRN"
    log = (final_dir / "eval.log").read_text(encoding="utf-8")
    final_bpb = float(re.findall(r"^val bpb:\s*([\d.]+)", log, re.MULTILINE)[-1])
    tasks = [{"task": task, "baseline_accuracy": b[task]["accuracy"], "final_accuracy": f[task]["accuracy"],
              "accuracy_delta_pp": 100*(f[task]["accuracy"]-b[task]["accuracy"]),
              "baseline_centered": b[task]["centered"], "final_centered": f[task]["centered"],
              "centered_delta": f[task]["centered"]-b[task]["centered"]}
             for task in b if task != "CORE"]
    for scores in [b, f]:
        assert abs(sum(r["centered"] for k, r in scores.items() if k != "CORE")/22 - scores["CORE"]["centered"]) < 2e-6
    core_delta = f["CORE"]["centered"]-b["CORE"]["centered"]
    baseline_seconds = bm["loop_state"]["total_training_time"]
    final_seconds = fm["loop_state"]["total_training_time"]
    summary = {
        "baseline_core": b["CORE"]["centered"], "final_core": f["CORE"]["centered"],
        "core_delta": core_delta, "core_relative_change_pct": 100*core_delta/b["CORE"]["centered"],
        "baseline_checkpoint_val_bpb": bm["val_bpb"], "final_posttrain_val_bpb": final_bpb,
        "bpb_protocol": "Baseline: checkpoint validation, configured 41943040 tokens; final: post-training, 20971520 tokens. Not matched BPB protocols.",
        "baseline_training_loop_seconds": baseline_seconds, "final_training_loop_seconds": final_seconds,
        "training_loop_change_pct": 100*(final_seconds/baseline_seconds-1),
        "tasks_improved": sum(r["accuracy_delta_pp"] > 0 for r in tasks),
        "tasks_worse": sum(r["accuracy_delta_pp"] < 0 for r in tasks),
        "tasks_tied": sum(r["accuracy_delta_pp"] == 0 for r in tasks),
        "matched_user_config_keys": matched,
        "limitations": ["Both architecture changes toggle together; individual effects and interactions are not identified",
                        "One seed; no significance claim", "Baseline tokenizer/data hashes and post-eval command not supplied",
                        "Baseline actual GPU model not recorded; runtime is descriptive"],
        "source_sha256": {p.relative_to(BASE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in [baseline_dir / "meta_004980.json", final_dir / "meta_004980.json",
                                    baseline_csv, final_csv, final_dir / "eval.log", final_dir / "eval.json"]}}
    (DATA / "d20_comparison_summary.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
    with (DATA / "d20_task_comparison.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(tasks[0]))
        writer.writeheader()
        writer.writerows(tasks)
    tex = [r"\subsection{Final d20 results and impact of the architecture changes}\label{p5:results}",
           r"We compare the supplied \texttt{baseline-d20-s42} checkpoint with \texttt{final-d20-s42}. "
           r"Both finish at update 4980 after 5.222B tokens, with 20 layers, width 1,280, "
           r"2,048-token context, SSSL windows, QK normalization, seed 42, FP8 and matching optimizer "
           r"and learning-rate settings. The baseline uses Pre-LN and RoPE throughout; the final model "
           r"enables Peri-LN and the RRRN RoPE/NoPE pattern together.",
           r"\begin{table}[H]\centering\small",
           r"\caption{D20 baseline versus combined architecture. Higher CORE is better; lower BPB is better.}",
           r"\label{p5:d20-results}",
           r"\begin{tabular}{lrr}\toprule Measure & Baseline d20 & Peri-LN + RRRN d20 \\ \midrule",
           r"Peri-LN & Off & On \\",
           r"Positional pattern & R (all RoPE) & RRRN \\",
           rf"CORE (22 tasks) & {summary['baseline_core']:.6f} & {summary['final_core']:.6f} \\",
           rf"Available validation BPB$^*$ & {bm['val_bpb']:.6f} & {final_bpb:.6f} \\",
           rf"Recorded training-loop time (min)$^\dagger$ & {baseline_seconds/60:.2f} & {final_seconds/60:.2f} \\",
           r"\bottomrule\end{tabular}",
           r"\par\smallskip\begin{minipage}{0.97\linewidth}\footnotesize "
           r"$^*$Baseline BPB is the checkpoint's in-training validation value (configured 41.94M tokens); "
           r"final BPB is post-training evaluation on 20.97M tokens. These are different protocols. "
           r"$^\dagger$The loop counter excludes the first 11 updates and separate evaluation/checkpoint work; "
           r"it is not end-to-end runtime. Baseline actual GPU hardware is not supplied.\end{minipage}\end{table}",
           rf"The combined model improves CORE by {core_delta:.6f} "
           rf"({100*core_delta:.4f} points on a 0--100 scale; {summary['core_relative_change_pct']:.2f}\% relative). "
           r"CORE is the mean chance-centered task score, rather than pooled accuracy. "
           rf"It improves {summary['tasks_improved']} task accuracies, worsens {summary['tasks_worse']} and ties "
           rf"{summary['tasks_tied']}. Its available BPB is higher than the baseline checkpoint value, "
           r"but the differing BPB protocols prevent treating this as a controlled loss regression. "
           r"Thus the observed downstream gain is modest and does not establish a universal improvement. "
           r"The supplied baseline artifacts omit tokenizer/data hashes and its final evaluation command; "
           r"matching metadata supports comparability, but does not establish identical evaluation inputs.",
           r"\begin{table}[H]\centering\small",
           r"\caption{Largest task-accuracy gains and losses. Differences are percentage points, not relative percentages.}",
           r"\label{p5:d20-task-changes}",
           r"\begin{tabular}{lrrr}\toprule Task & Baseline (\%) & Combined (\%) & Change (pp) \\ \midrule"]
    selected = sorted(tasks, key=lambda r:r["accuracy_delta_pp"], reverse=True)[:3] + sorted(tasks, key=lambda r:r["accuracy_delta_pp"])[:3]
    labels = {"boolq": "BoolQ", "bigbench_dyck_languages": "Dyck languages", "squad": "SQuAD",
              "openbook_qa": "OpenBookQA", "agi_eval_lsat_ar": "LSAT analytical reasoning", "winogrande": "WinoGrande",
              "bigbench_repeat_copy_logic": "Repeat-copy logic", "bigbench_operators": "Operators"}
    tex += [f"{labels.get(r['task'], r['task'].replace('_', ' '))} & {100*r['baseline_accuracy']:.2f} & "
            f"{100*r['final_accuracy']:.2f} & {r['accuracy_delta_pp']:+.2f}" + r" \\" for r in selected]
    tex += [r"\bottomrule\end{tabular}\end{table}",
            r"\paragraph{Impact of each change.}",
            r"\textbf{Peri-LN} adds normalization of sublayer outputs before residual addition. "
            r"Its intended benefit is more stable activation and gradient scaling~\cite{periln}; "
            r"the completed combined run shows it is trainable at d20, but does not quantify its "
            r"standalone quality gain. \textbf{RRRN} removes RoPE in every fourth, full-context layer "
            r"while retaining positional local layers, motivated by the hybrid attention design~\cite{ropenope}. "
            r"The mixed task changes show a trade-off rather than improvement on every benchmark; "
            r"a 2,048-token evaluation does not establish a long-context advantage. \textbf{QK normalization "
            r"and SSSL windows} remain enabled in both runs and cannot explain the difference as changed factors.",
            r"The measured CORE increase belongs to \emph{Peri-LN and RRRN together}. Separate d20 "
            r"Peri-LN-only and RRRN-only runs would be needed to distinguish their individual effects "
            r"and interaction; those results are not present in the supplied artifacts. "
            rf"The recorded loop time rises by {summary['training_loop_change_pct']:.2f}\%, "
            r"but without verified identical hardware this is descriptive, not an isolated architecture overhead. "
            r"With one seed per configuration, we make no statistical-significance claim."]
    (BASE / "results.tex").write_text("\n\n".join(tex)+"\n", encoding="utf-8")
    md = ["# D20 baseline versus combined architecture", "",
          "| Measure | Baseline | Peri-LN + RRRN |", "|---|---:|---:|",
          f"| CORE | {summary['baseline_core']:.6f} | {summary['final_core']:.6f} |",
          f"| Available validation BPB (different protocols) | {bm['val_bpb']:.6f} | {final_bpb:.6f} |",
          f"| Recorded loop minutes | {baseline_seconds/60:.2f} | {final_seconds/60:.2f} |", "",
          f"CORE gain {core_delta:.6f} ({summary['core_relative_change_pct']:.2f}% relative); "
          f"{summary['tasks_improved']} task gains, {summary['tasks_worse']} losses, {summary['tasks_tied']} tie.", "",
          summary["bpb_protocol"], "", *summary["limitations"], "",
          "Peri-LN and RRRN change together. QK normalization and SSSL windows are unchanged. "
          "The table establishes the combined observed difference; it cannot allocate credit to each architecture change. "
          "All 22 per-task differences are in data/d20_task_comparison.csv."]
    (BASE / "RESULTS.md").write_text("\n".join(md)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
