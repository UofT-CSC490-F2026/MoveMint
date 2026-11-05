"""Extract report tables and plot data from the completed Part 4 run (stdlib only)."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import re
import shutil
import statistics

ROOT = Path(__file__).resolve().parent


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run-dir", type=Path, help="completed run to archive; omit to use included data")
    args = cli.parse_args()
    data, generated = ROOT / "data", ROOT / "generated"
    data.mkdir(exist_ok=True)
    generated.mkdir(exist_ok=True)
    if args.run_dir is not None:
        run_id = json.loads((args.run_dir / "run.json").read_text(encoding="utf-8"))["run_id"]
        for name in ("context_eval.json", "part4_config.json", "preflight.json", "run.json"):
            shutil.copyfile(args.run_dir / name, data / name)
        pattern = re.compile(r"step (\d+)/(\d+).*?loss: ([\d.eE+-]+).*?lrm: ([\d.]+).*?dt: ([\d.]+)ms.*?tok/sec: ([\d,]+)")
        training = []
        log_text = (args.run_dir / f"{run_id}.log").read_text(encoding="utf-8")
        for line in log_text.splitlines():
            match = pattern.search(line)
            if match:
                step, horizon, loss, lr, ms, throughput = match.groups()
                training.append(dict(step=int(step), horizon=int(horizon), ema_loss=float(loss),
                                     lr_multiplier=float(lr), update_ms=float(ms), tokens_per_second=int(throughput.replace(",", ""))))
        write_csv(data / "training_metrics.csv", training)
        epochs = [int(value) for value in re.findall(r"\| epoch: (\d+)", log_text)]
        (data / "execution_summary.json").write_text(json.dumps(dict(
            max_observed_epoch=max(epochs),
            logged_training_minutes=[float(value) for value in re.findall(r"total time: ([\d.]+)m", log_text)][-1],
            rates_usd_per_second=dict(gpu=0.000306, cpu_per_core=0.0000131, memory_per_gib=0.00000222),
            pricing_source="https://modal.com/pricing", pricing_checked="2026-11-04"
        ), indent=2) + "\n", encoding="utf-8")
    else:
        with (data / "training_metrics.csv").open(newline="", encoding="utf-8") as source:
            training = [{key: (int(value) if key in ("step", "horizon", "tokens_per_second") else float(value))
                         for key, value in row.items()} for row in csv.DictReader(source)]

    evaluation = json.loads((data / "context_eval.json").read_text(encoding="utf-8"))
    config = json.loads((data / "part4_config.json").read_text(encoding="utf-8"))
    manifest = json.loads((data / "run.json").read_text(encoding="utf-8"))
    run_id = manifest["run_id"]
    preflight = json.loads((data / "preflight.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert [row["step"] for row in training] == list(range(config["total_steps"]))
    assert [doc["text_sha256"] for doc in evaluation["documents"]] == [doc["text_sha256"] for doc in preflight["eval_sample"]]
    assert len(evaluation["conditions"]) == 6
    assert all(row["documents"] == 128 and row["scored_tokens"] == 16384 for row in evaluation["conditions"])
    for row in evaluation["conditions"]:
        assert len(row["per_document_nll"]) == 128
        assert math.isclose(row["nll"], statistics.mean(row["per_document_nll"]), abs_tol=1e-10)
        assert math.isclose(row["perplexity"], math.exp(row["nll"]), abs_tol=1e-10)
    short = {row["context_length"]: row for row in evaluation["conditions"] if row["step"] == config["short_steps"]}
    long = {row["context_length"]: row for row in evaluation["conditions"] if row["step"] == config["total_steps"]}
    comparisons = {row["context_length"]: row for row in evaluation["checkpoint_deltas"]}
    case_path = data / "regression_cases.json"
    if case_path.exists():
        cases = json.loads(case_path.read_text(encoding="utf-8"))
        assert cases["tokenizer_sha256"] == preflight["tokenizer_sha256"]
        for case in cases["cases"]:
            index = case["document_index"]
            assert case["text_sha256"] == evaluation["documents"][index]["text_sha256"]
            assert case["row"] == evaluation["documents"][index]["row"]
            for score in case["scores"]:
                length = score["input_length"]
                assert math.isclose(score["c1_nll"], short[length]["per_document_nll"][index], abs_tol=1e-10)
                assert math.isclose(score["c2_nll"], long[length]["per_document_nll"][index], abs_tol=1e-10)
    metric_rows, score_rows, delta_rows, control_rows, combined_rows, diagnostic_rows = [], [], [], [], [], []
    for length in sorted(short):
        before, after, delta = short[length], long[length], comparisons[length]
        low, high = delta["bootstrap_95pct_interval"]
        metric_rows.append(dict(length=length, short_nll=before["nll"], long_nll=after["nll"],
                                short_ppl=before["perplexity"], long_ppl=after["perplexity"],
                                delta=delta["mean"], error_minus=delta["mean"] - low, error_plus=high - delta["mean"]))
        score_rows.append(f"{length} & {before['nll']:.5f} & {before['perplexity']:.3f} & {after['nll']:.5f} & {after['perplexity']:.3f}" + r" \\")
        delta_rows.append(f"{length} & {delta['mean']:.5f} & [{low:.5f}, {high:.5f}] & {100 * delta['fraction_documents_improved']:.1f}\\%" + r" \\")
        improved = sum(b < a for a, b in zip(before["per_document_nll"], after["per_document_nll"]))
        assert math.isclose(delta["mean"], after["nll"] - before["nll"], abs_tol=1e-10)
        assert math.isclose(delta["fraction_documents_improved"], improved / 128, abs_tol=1e-10)
        combined_rows.append(f"{length} & {before['nll']:.3f} / {before['perplexity']:.2f} & "
                             f"{after['nll']:.3f} / {after['perplexity']:.2f} & {delta['mean']:.3f} & "
                             f"[{low:.3f}, {high:.3f}] & {improved}/128" + r" \\")
    for row in evaluation["conditions"]:
        if "distant_context_control" in row:
            control = row["distant_context_control"]
            low, high = control["bootstrap_95pct_interval"]
            stage = "C1 (short)" if row["step"] == config["short_steps"] else "C2 (continued)"
            control_rows.append(f"{stage} & {row['context_length']} & {control['mean']:.5f} & [{low:.5f}, {high:.5f}]" + r" \\")
            gain = next(item for item in evaluation["context_gains"]
                        if item["checkpoint"] == row["checkpoint"] and item["context_length"] == row["context_length"])
            gain_low, gain_high = gain["bootstrap_95pct_interval"]
            baseline = short[512] if row["step"] == config["short_steps"] else long[512]
            assert math.isclose(gain["mean"], baseline["nll"] - row["nll"], abs_tol=1e-10)
            assert math.isclose(control["mean"], control["nll"] - row["nll"], abs_tol=1e-10)
            diagnostic_rows.append(f"{stage.split()[0]} & {row['context_length']} & {gain['mean']:.3f} & "
                                   f"[{gain_low:.3f}, {gain_high:.3f}] & {control['mean']:.3f} & "
                                   f"[{low:.3f}, {high:.3f}]" + r" \\")
    write_csv(generated / "evaluation.csv", metric_rows)
    for filename, rows in (("scores.tex", score_rows), ("deltas.tex", delta_rows), ("controls.tex", control_rows),
                           ("context_diagnostics.tex", diagnostic_rows)):
        (generated / filename).write_text("\n".join(rows) + "\n", encoding="utf-8")
    (generated / "tables.tex").write_text("\n".join(
        "\\newcommand{\\Pfour" + name + "}{%\n" + "\n".join(rows) + "\n}"
        for name, rows in (("ScoreRows", score_rows), ("DeltaRows", delta_rows), ("ControlRows", control_rows),
                           ("CombinedRows", combined_rows), ("DiagnosticRows", diagnostic_rows))) + "\n", encoding="utf-8")

    by_stage = [rows for horizon in (config["short_steps"], config["total_steps"])
                if (rows := [row for row in training if row["horizon"] == horizon])]
    for label, rows in zip(("short", "long"), by_stage):
        points = [row for i, row in enumerate(rows) if i % 25 == 0 or i == len(rows) - 1]
        write_csv(generated / f"training_{label}.csv", points)
    params = preflight["parameter_counts"]["total"]
    total_tokens = config["short_tokens"] + config["long_tokens"]
    started = datetime.strptime(run_id.split("_part4")[0], "%Y%m%dT%H%M%S_%fZ")
    finished = datetime.fromisoformat(manifest["finished_at"]).replace(tzinfo=None)
    elapsed = (finished - started).total_seconds()
    rate = 0.000306 + 4 * 0.0000131 + 16 * 0.00000222
    macros = dict(ModelParameters=f"{params:,}", TokensPerParameter=f"{total_tokens / params:.2f}",
                  WallMinutes=f"{elapsed / 60:.2f}", CostEstimate=f"{elapsed * rate:.2f}",
                  PplReduction=f"{100 * (1 - long[2048]['perplexity'] / short[2048]['perplexity']):.1f}",
                  ShortUpdateMs=f"{statistics.median(row['update_ms'] for row in by_stage[0][10:]):.2f}",
                  LongUpdateMs=f"{statistics.median(row['update_ms'] for row in by_stage[1][10:]):.2f}")
    primary = comparisons[2048]
    gain = next(row for row in evaluation["context_gains"]
                if row["checkpoint"] == long[2048]["checkpoint"] and row["context_length"] == 2048)
    control = long[2048]["distant_context_control"]
    for label, row in (("Primary", primary), ("ContextGain", gain), ("PrefixPenalty", control)):
        macros[label + "Mean"] = f"{row['mean']:.3f}"
        macros[label + "Interval"] = "[" + ", ".join(f"{value:.3f}" for value in row["bootstrap_95pct_interval"]) + "]"
    for label, rows in (("Short", short), ("Long", long)):
        for suffix, length in (("Native", 512), ("Extended", 2048)):
            macros[label + suffix + "Ppl"] = f"{rows[length]['perplexity']:.2f}"
    macros.update(ShortSteps=f"{config['short_steps']:,}", LongSteps=f"{config['long_steps']:,}",
                  TotalSteps=f"{config['total_steps']:,}", ShortTokensM=f"{config['short_tokens'] / 1e6:.2f}",
                  LongTokensM=f"{config['long_tokens'] / 1e6:.2f}", TotalTokensM=f"{total_tokens / 1e6:.1f}")
    execution = json.loads((data / "execution_summary.json").read_text(encoding="utf-8"))
    macros["MaxObservedEpoch"] = str(execution["max_observed_epoch"])
    regressions = comparisons[512]["largest_regressions"]
    macros["ShortRegressed"] = str(sum(b > a for a, b in zip(
        short[512]["per_document_nll"], long[512]["per_document_nll"])))
    if regressions:
        worst = regressions[0]
        macros["WorstShortRegression"] = f"{worst['nll_increase']:.3f}"
        macros["WorstShortRow"] = str(evaluation["documents"][worst["document_index"]]["row"])
    # Plot limits and transition follow the selected run, rather than the pilot.
    (generated / "plot_config.tex").write_text(
        f"\\def\\PfourPlotEnd{{{config['total_steps']}}}\n"
        f"\\def\\PfourPlotSwitch{{{config['short_steps']}}}\n"
        "\\def\\PfourPlotTicks{" + ",".join(str(round(config['total_steps'] * i / 5)) for i in range(6)) + "}\n",
        encoding="utf-8")
    (generated / "metrics.tex").write_text("% Generated from the archived run artifacts.\n" +
        "\n".join(f"\\newcommand{{\\Pfour{key}}}{{{value}}}" for key, value in macros.items()) + "\n", encoding="utf-8")
    print(json.dumps(dict(run_id=run_id, verified_updates=len(training), documents=128, metrics=macros), indent=2))


if __name__ == "__main__":
    main()
