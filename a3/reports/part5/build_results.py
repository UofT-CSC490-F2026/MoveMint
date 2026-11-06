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
    final_manifest_path = DATA / "final_training_manifest.json"
    final_manifest = json.loads(final_manifest_path.read_text())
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
    log_path = final_dir / "eval.log"  # *.log is gitignored; fall back to the recorded summary value
    if log_path.exists():
        final_bpb = float(re.findall(r"^val bpb:\s*([\d.]+)", log_path.read_text(encoding="utf-8"), re.MULTILINE)[-1])
    else:
        final_bpb = json.loads((DATA / "d20_comparison_summary.json").read_text())["final_posttrain_val_bpb"]
    be = json.loads((baseline_dir / "eval.json").read_text())
    fe = json.loads((final_dir / "eval.json").read_text())
    assert be["num_gpus"] == fe["num_gpus"] == 1 and "--device-batch-size=16" in be["command"] and "--device-batch-size=16" in fe["command"]
    baseline_bpb = be["val_bpb"]
    bpb_delta = final_bpb - baseline_bpb
    tasks = [{"task": task, "baseline_accuracy": b[task]["accuracy"], "final_accuracy": f[task]["accuracy"],
              "accuracy_delta_pp": 100*(f[task]["accuracy"]-b[task]["accuracy"]),
              "baseline_centered": b[task]["centered"], "final_centered": f[task]["centered"],
              "centered_delta": f[task]["centered"]-b[task]["centered"]}
             for task in b if task != "CORE"]
    for scores in [b, f]:
        assert abs(sum(r["centered"] for k, r in scores.items() if k != "CORE")/22 - scores["CORE"]["centered"]) < 2e-6
    core_delta = f["CORE"]["centered"]-b["CORE"]["centered"]
    def history(run):
        with (DATA / run / "history.csv").open(encoding="utf-8") as source:
            return [r for r in csv.DictReader(source) if r.get("train/loss") and float(r["step"]) >= 100]
    hb, hf = history("baseline-d20"), history("final-d20")
    mean = lambda rows, key: sum(float(r[key]) for r in rows) / len(rows)
    loss_gap = {int(float(r["step"])): float(r["train/loss"]) for r in hf}
    loss_gap = {s: loss_gap[s] - float(r["train/loss"]) for r in hb for s in [int(float(r["step"]))] if s in loss_gap}
    rate = 8*0.001097 + 8*0.0000131 + 64*0.00000222  # Modal USD/s for H100:8 (nanochat_modal.D20_GPU_RATE)
    baseline_wall = max(float(r["_runtime"]) for r in csv.DictReader((DATA / "baseline-d20" / "history.csv").open(encoding="utf-8")) if r.get("_runtime"))
    final_wall = json.loads((final_dir / "pretrain.json").read_text())["elapsed_seconds"]
    baseline_seconds = bm["loop_state"]["total_training_time"]
    final_seconds = fm["loop_state"]["total_training_time"]
    # Checkpoint world_size establishes process count, not the requested or actual GPU model.
    # Only the final run has a supplied training hardware manifest.
    training_hardware = {
        "baseline": {"num_processes": bm["world_size"], "requested_gpu": None,
                     "reported_gpu_model": None, "evidence": "data/baseline-d20/meta_004980.json"},
        "final": {"num_processes": fm["world_size"],
                  "requested_gpu": final_manifest["requested_gpu"],
                  "reported_gpu_model": final_manifest["reported_gpu_model"],
                  "evidence": "data/final_training_manifest.json"},
    }
    summary = {
        "baseline_core": b["CORE"]["centered"], "final_core": f["CORE"]["centered"],
        "core_delta": core_delta, "core_relative_change_pct": 100*core_delta/b["CORE"]["centered"],
        "baseline_posttrain_val_bpb": baseline_bpb, "final_posttrain_val_bpb": final_bpb,
        "bpb_delta": bpb_delta, "bpb_relative_change_pct": 100*bpb_delta/baseline_bpb,
        "bpb_protocol": "Both: post-training scripts.base_eval on 20971520 validation tokens, 1xH100, device batch 16.",
        "baseline_training_loop_seconds": baseline_seconds, "final_training_loop_seconds": final_seconds,
        "training_loop_change_pct": 100*(final_seconds/baseline_seconds-1),
        "training_hardware": training_hardware,
        "training_runtime_interpretation": "Observed times only; matching actual training hardware is unverified, so the difference is not an architectural-overhead estimate.",
        "baseline_mean_tok_per_sec": mean(hb, "train/tok_per_sec"), "final_mean_tok_per_sec": mean(hf, "train/tok_per_sec"),
        "baseline_mean_mfu_pct": mean(hb, "train/mfu"), "final_mean_mfu_pct": mean(hf, "train/mfu"),
        "baseline_wall_seconds": baseline_wall, "final_wall_seconds": final_wall,
        "baseline_est_cost_usd": baseline_wall*rate, "final_est_cost_usd": final_wall*rate,
        "cost_basis": "Recorded wall time at the 8xH100 Modal rate, including requested CPU/RAM; this rate is an unverified assumption for the baseline, not a billing readback.",
        "mfu_reference": "Logged MFU against the H100 dense BF16 peak, not the actual H200 peak.",
        "train_loss_gap_by_step": loss_gap,
        "tasks_improved": sum(r["accuracy_delta_pp"] > 0 for r in tasks),
        "tasks_worse": sum(r["accuracy_delta_pp"] < 0 for r in tasks),
        "tasks_tied": sum(r["accuracy_delta_pp"] == 0 for r in tasks),
        "matched_user_config_keys": matched,
        "limitations": ["Both architecture changes toggle together; individual effects and interactions are not identified",
                        "Baseline requested and actual training GPU models are not recorded; final requested H100:8 and reported NVIDIA H200. Runtime is not a controlled hardware comparison.",
                        "One seed; no significance claim"],
        "source_sha256": {p.relative_to(BASE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in [baseline_dir / "meta_004980.json", final_dir / "meta_004980.json",
                                    baseline_csv, final_csv, final_dir / "eval.json", baseline_dir / "eval.json",
                                    final_manifest_path, baseline_dir / "history.csv", final_dir / "history.csv",
                                    final_dir / "pretrain.json"] + ([log_path] if log_path.exists() else [])}}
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
           r"Requested training GPUs & Not recorded & 8$\times$H100 \\",
           r"Actual training GPU model & Not recorded & NVIDIA H200 \\",
           rf"CORE (22 tasks) & {summary['baseline_core']:.6f} & {summary['final_core']:.6f} \\",
           rf"Validation BPB$^*$ & {baseline_bpb:.6f} & {final_bpb:.6f} \\",
           rf"Recorded training-loop time (min)$^\dagger$ & {baseline_seconds/60:.2f} & {final_seconds/60:.2f} \\",
           rf"Mean throughput (M tokens/s)$^\ddagger$ & {summary['baseline_mean_tok_per_sec']/1e6:.3f} & {summary['final_mean_tok_per_sec']/1e6:.3f} \\",
           rf"Mean MFU (\%)$^\ddagger$ & {summary['baseline_mean_mfu_pct']:.1f} & {summary['final_mean_mfu_pct']:.1f} \\",
           rf"Estimated pretraining cost (USD)$^\S$ & {summary['baseline_est_cost_usd']:.2f} & {summary['final_est_cost_usd']:.2f} \\",
           r"\bottomrule\end{tabular}",
           r"\par\smallskip\begin{minipage}{0.97\linewidth}\footnotesize "
           r"$^*$Both BPB values come from the same post-training evaluation: \texttt{scripts.base\_eval} "
           r"on 20.97M ClimbMix validation tokens, one H100, device batch 16. "
           r"$^\dagger$The loop counter excludes the first 11 updates and separate evaluation/checkpoint work; "
           r"it is not end-to-end runtime. Both checkpoints record eight training processes. "
           r"The final manifest confirms an 8$\times$H100 request and H200 execution; the baseline artifacts "
           r"do not identify its requested or actual training GPU model. "
           r"$^\ddagger$Averaged over W\&B training logs from step 100 onward; MFU is nanochat's figure "
           r"against the H100 dense BF16 peak, not the actual H200 peak. "
           r"$^\S$Recorded wall time multiplied by Modal's 8$\times$H100 rate (\$32.48/h). "
           r"That rate is an assumption for the baseline, whose GPU request is unverified. Its wall time "
           r"also includes in-training validation and CORE evaluation.\end{minipage}\end{table}",
           rf"The combined model improves CORE by {core_delta:.6f} "
           rf"({100*core_delta:.4f} points on a 0--100 scale; {summary['core_relative_change_pct']:.2f}\% relative). "
           r"CORE is the mean chance-centered task score, rather than pooled accuracy. "
           rf"It improves {summary['tasks_improved']} task accuracies, worsens {summary['tasks_worse']} and ties "
           rf"{summary['tasks_tied']}. On validation BPB, however, the combined model is slightly worse: "
           rf"{final_bpb:.6f} versus {baseline_bpb:.6f}, a change of {bpb_delta:+.6f} "
           rf"({summary['bpb_relative_change_pct']:+.2f}\% relative). This matches the direction and size of the "
           r"Peri-LN-only BPB penalty observed at d12 in Part~2 (+0.30\%). The combined changes therefore trade a small "
           r"increase in next-token loss for a small downstream gain; neither difference is large, and the CORE gain "
           r"does not establish a universal improvement. Both models share the tokenizer, training shards and "
           r"validation shard, so the comparison isolates the architecture. The baseline is also above the frozen "
           rf"scaling prediction (0.733810) by {baseline_bpb-0.733810:+.6f}, so the prediction's optimism "
           r"(Section~\ref{p5:scaling}) is not specific to the combined architecture.",
           r"\begin{figure}[H]\centering\includegraphics[width=0.72\linewidth]{part5/figures/d20_training_loss.pdf}",
           r"\caption{D20 training loss (W\&B smoothed loss, logged every 100 steps). Top: both runs; bottom: combined minus baseline.}",
           r"\label{p5:d20-training-figure}\end{figure}",
           rf"The training curves (Figure~\ref{{p5:d20-training-figure}}) nearly overlap. The combined model starts slower "
           rf"({loss_gap[100]:+.3f} loss at step 100, {loss_gap[500]:+.3f} at step 500), catches up by about step 2000, "
           rf"and finishes slightly behind ({loss_gap[max(loss_gap)]:+.4f} at step {max(loss_gap)}), consistent with its higher validation BPB.",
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
            r"\begin{figure}[H]\centering\includegraphics[width=0.72\linewidth]{part5/figures/d20_task_deltas.pdf}",
            r"\caption{Per-task CORE accuracy change at d20, combined architecture minus baseline. "
            r"Reading-comprehension tasks (BoolQ, SQuAD, CoQA) and several symbolic BIG-bench tasks gain; most commonsense multiple-choice tasks lose slightly.}",
            r"\label{p5:d20-task-figure}\end{figure}",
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
            rf"The recorded loop times are {baseline_seconds/60:.2f} minutes for the baseline and "
            rf"{final_seconds/60:.2f} minutes for the combined model, an observed increase of "
            rf"{summary['training_loop_change_pct']:.2f}\%. Matching actual training hardware cannot be verified, "
            r"so this difference is not an estimate of architectural overhead. "
            r"With one seed per configuration, we make no statistical-significance claim."]
    (BASE / "results.tex").write_text("\n\n".join(tex)+"\n", encoding="utf-8")
    md = ["# D20 baseline versus combined architecture", "",
          "| Measure | Baseline | Peri-LN + RRRN |", "|---|---:|---:|",
          "| Requested training GPUs | Not recorded | 8xH100 |",
          "| Actual training GPU model | Not recorded | NVIDIA H200 |",
          f"| CORE | {summary['baseline_core']:.6f} | {summary['final_core']:.6f} |",
          f"| Validation BPB (matched post-training eval) | {baseline_bpb:.6f} | {final_bpb:.6f} |",
          f"| Recorded loop minutes | {baseline_seconds/60:.2f} | {final_seconds/60:.2f} |", "",
          f"CORE gain {core_delta:.6f} ({summary['core_relative_change_pct']:.2f}% relative); "
          f"{summary['tasks_improved']} task gains, {summary['tasks_worse']} losses, {summary['tasks_tied']} tie.", "",
          summary["bpb_protocol"], "",
          "Both checkpoints record eight training processes. The final hardware is documented in "
          "data/final_training_manifest.json; the supplied baseline artifacts do not identify its training GPU model.", "",
          summary["training_runtime_interpretation"], "", *summary["limitations"], "",
          "Peri-LN and RRRN change together. QK normalization and SSSL windows are unchanged. "
          "The table establishes the combined observed difference; it cannot allocate credit to each architecture change. "
          "All 22 per-task differences are in data/d20_task_comparison.csv."]
    (BASE / "RESULTS.md").write_text("\n".join(md)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
