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
    baseline_hw_path = baseline_dir / "training_hardware.json"
    baseline_hw = json.loads(baseline_hw_path.read_text())
    assert baseline_hw["num_gpus"] == bm["world_size"] == fm["world_size"] == 8
    assert baseline_hw["reported_gpu_model"] == final_manifest["reported_gpu_model"]
    training_hardware = {
        "baseline": {"num_processes": bm["world_size"], "requested_gpu": baseline_hw["requested_gpu"],
                     "reported_gpu_model": baseline_hw["reported_gpu_model"],
                     "evidence": "data/baseline-d20/training_hardware.json"},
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
        "training_runtime_interpretation": "Both runs trained on 8xH200 (requested 8xH100); one run each, so the time difference is a descriptive overhead estimate.",
        "baseline_mean_tok_per_sec": mean(hb, "train/tok_per_sec"), "final_mean_tok_per_sec": mean(hf, "train/tok_per_sec"),
        "baseline_mean_mfu_pct": mean(hb, "train/mfu"), "final_mean_mfu_pct": mean(hf, "train/mfu"),
        "baseline_wall_seconds": baseline_wall, "final_wall_seconds": final_wall,
        "baseline_est_cost_usd": baseline_wall*rate, "final_est_cost_usd": final_wall*rate,
        "cost_basis": "Recorded wall time at the 8xH100 Modal rate (Modal bills the requested H100 rate when it provides H200), including requested CPU/RAM; not a billing readback.",
        "mfu_reference": "Logged MFU against the H100 dense BF16 peak, not the actual H200 peak.",
        "train_loss_gap_by_step": loss_gap,
        "tasks_improved": sum(r["accuracy_delta_pp"] > 0 for r in tasks),
        "tasks_worse": sum(r["accuracy_delta_pp"] < 0 for r in tasks),
        "tasks_tied": sum(r["accuracy_delta_pp"] == 0 for r in tasks),
        "matched_user_config_keys": matched,
        "limitations": ["Both architecture changes toggle together; individual effects and interactions are not identified",
                        "One seed; no significance claim"],
        "source_sha256": {p.relative_to(BASE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in [baseline_dir / "meta_004980.json", final_dir / "meta_004980.json",
                                    baseline_csv, final_csv, final_dir / "eval.json", baseline_dir / "eval.json",
                                    final_manifest_path, baseline_hw_path, baseline_dir / "history.csv", final_dir / "history.csv",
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
           r"Training GPUs (requested / actual) & 8$\times$H100 / 8$\times$H200 & 8$\times$H100 / 8$\times$H200 \\",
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
           r"it is not end-to-end runtime. Both runs requested 8$\times$H100 on Modal and ran on 8$\times$H200 "
           r"(final: training manifest; baseline: W\&B system hardware). "
           r"$^\ddagger$Averaged over W\&B training logs from step 100 onward; MFU is nanochat's figure "
           r"against the H100 dense BF16 peak, not the actual H200 peak. "
           r"$^\S$Recorded wall time multiplied by Modal's 8$\times$H100 rate (\$32.48/h). "
           r"The baseline wall time also includes in-training validation and CORE evaluation.\end{minipage}\end{table}",
           rf"The combined model's CORE is {core_delta:.6f} higher "
           rf"({100*core_delta:.4f} points on a 0--100 scale; {summary['core_relative_change_pct']:.2f}\% relative). "
           r"CORE is the mean chance-centered task score, rather than pooled accuracy. "
           rf"It improves {summary['tasks_improved']} task accuracies, worsens {summary['tasks_worse']} and ties "
           rf"{summary['tasks_tied']}. On validation BPB, however, the combined model is slightly worse: "
           rf"{final_bpb:.6f} versus {baseline_bpb:.6f}, a change of {bpb_delta:+.6f} "
           rf"({summary['bpb_relative_change_pct']:+.2f}\% relative). "
           r"At d12, the same combined architecture (\texttt{final-d12-s42}, 0.853744) sits +0.0038 (+0.45\%) above Part~2's seed-42 baseline (0.8499), about the sum of Part~2's separate Peri-LN (+0.0025) and \texttt{rnope} (+0.0013) costs; Part~5 recreated the tokenizer with the same code, so this d12 comparison crosses separately prepared runs. The combined changes therefore add a small next-token loss without a demonstrated CORE difference: +0.0060 lies between the two seed differences measured in Part~2 (0.0027 for the baseline and 0.0185 for \texttt{rnope-swa}). Both models share the tokenizer, training shards and "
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
            r"Reading-comprehension tasks (BoolQ, SQuAD, CoQA) and several symbolic BIG-bench tasks gain; most commonsense multiple-choice tasks lose slightly. BoolQ, the largest gain, varied strongly with seed in Part~2, so it should not be read as an architecture effect.}",
            r"\label{p5:d20-task-figure}\end{figure}",
            r"\paragraph{Impact of each change.}",
            r"\textbf{Peri-LN} adds normalization of sublayer outputs before residual addition. "
            r"Its intended benefit is more stable activation and gradient scaling~\cite{periln}; "
            r"the completed combined run shows it is trainable at d20, but does not quantify its "
            r"standalone quality gain. \textbf{RRRN} removes RoPE in every fourth, full-context layer "
            r"while retaining positional local layers, motivated by the hybrid attention design~\cite{ropenope}. "
            r"The mixed task changes show a trade-off rather than improvement on every benchmark; "
            r"a 2,048-token evaluation does not establish a long-context advantage. \textbf{QK normalization "
            r"and SSSL windows} remain enabled in both runs and cannot explain the difference as changed factors. We did not run the Part~2 needle test on the final-architecture checkpoints, so it is unknown whether NoPE's recall gain survives alongside Peri-LN, which had the lowest recall at d12.",
            r"""\begin{table}[H]\centering\small
\caption{Evidence for each change. Part~2 measures each change alone at d12; d20 measures only the combination.}\label{p5:change-evidence}
\begin{tabularx}{\linewidth}{@{}>{\raggedright\arraybackslash}p{0.11\linewidth}YYY@{}}\toprule
Change & d12 evidence & d20 evidence & Not separable \\ \midrule
Peri-LN & BPB +0.0025. Final largest residual RMS about 5 vs 21, and insensitive to 2$\times$ LR. Lowest recall (18.5--48\% from 600 tokens). CORE gap within noise. & Trained to completion; no standalone run. & Its BPB, CORE and recall effects at d20 \\
RRRN & BPB +0.0013. Recall 84.5--93\% vs 46.5--73\% for the baselines from 1,000 tokens (\texttt{rnope}, one seed). CORE gap not firm. & Trained to completion; no standalone run; recall not tested. & Its BPB, CORE and recall effects at d20 \\
Combined & BPB +0.0038 (+0.45\%). CORE 0.1402 vs baselines 0.1510 and 0.1484. & BPB +0.0022 (+0.29\%). CORE +0.0060. & The split between the two changes, and any interaction \\
\bottomrule\end{tabularx}\end{table}""",
            r"Our hypothesis was that Peri-LN may perform better on a larger model (Section~\ref{p5:configuration}). The combined BPB gap is smaller at d20 (+0.29\%) than at d12 (+0.45\%), and CORE moves from below both d12 baselines to slightly above the d20 baseline. That direction fits the hypothesis, but it covers both changes, each d20 configuration has one seed, and the CORE moves are within the largest seed difference measured in Part~2 (0.0185), so it does not establish it.",
            rf"The recorded loop times are {baseline_seconds/60:.2f} minutes for the baseline and "
            rf"{final_seconds/60:.2f} minutes for the combined model, an observed increase of "
            rf"{summary['training_loop_change_pct']:.2f}\% on the same 8$\times$H200 hardware.",
            rf"Both changes were trained together and each model only once (seed 42), so the {core_delta:+.4f} CORE difference "
            r"cannot be split between Peri-LN and RRRN or ruled out as seed noise; their separate effects are measured "
            r"by the Part~2 ablations (Table~\ref{p2:tab:results})."]
    (BASE / "results.tex").write_text("\n\n".join(tex)+"\n", encoding="utf-8")
    md = ["# D20 baseline versus combined architecture", "",
          "| Measure | Baseline | Peri-LN + RRRN |", "|---|---:|---:|",
          "| Training GPUs (requested / actual) | 8xH100 / 8xH200 | 8xH100 / 8xH200 |",
          f"| CORE | {summary['baseline_core']:.6f} | {summary['final_core']:.6f} |",
          f"| Validation BPB (matched post-training eval) | {baseline_bpb:.6f} | {final_bpb:.6f} |",
          f"| Recorded loop minutes | {baseline_seconds/60:.2f} | {final_seconds/60:.2f} |", "",
          f"CORE gain {core_delta:.6f} ({summary['core_relative_change_pct']:.2f}% relative); "
          f"{summary['tasks_improved']} task gains, {summary['tasks_worse']} losses, {summary['tasks_tied']} tie.", "",
          summary["bpb_protocol"], "",
          "Both runs requested 8xH100 and ran on 8xH200: final per data/final_training_manifest.json, "
          "baseline per data/baseline-d20/training_hardware.json (W&B system hardware).", "",
          summary["training_runtime_interpretation"], "", *summary["limitations"], "",
          "Peri-LN and RRRN change together. QK normalization and SSSL windows are unchanged. "
          "The table establishes the combined observed difference; it cannot allocate credit to each architecture change. "
          "All 22 per-task differences are in data/d20_task_comparison.csv."]
    (BASE / "RESULTS.md").write_text("\n".join(md)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
