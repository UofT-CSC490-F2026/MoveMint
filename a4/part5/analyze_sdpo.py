"""Summarize downloaded SDPO artifacts without PyTorch or network access."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import mean

ANSWER = re.compile(r"#### (\-?[0-9\.\,]+)")


def evaluation_summary(rows):
    responses = [row["response"] for row in rows]
    answers = [ANSWER.search(response) for response in responses]
    return {"questions": len(rows), "correct": sum(int(row["correct"]) for row in rows),
            "accuracy": mean(row["correct"] for row in rows),
            "missing_numeric_answer": sum(answer is None for answer in answers),
            "mean_words": mean(len(response.split()) for response in responses),
            "mean_characters": mean(len(response) for response in responses),
            "python_tool_responses": sum("<|python_start|>" in response for response in responses),
            "problem_not_correct_responses": sum("problem is not correct" in response.lower() for response in responses),
            "most_common_answers": Counter(answer.group(1).replace(",", "") for answer in answers if answer).most_common(10)}


def analyze(root, checkpoint_step=60):
    root = Path(root)
    before = json.loads((root / "gsm8k_000000.json").read_text(encoding="utf-8"))
    after = json.loads((root / f"gsm8k_{checkpoint_step:06d}.json").read_text(encoding="utf-8"))
    if [row["index"] for row in before] != [row["index"] for row in after]:
        raise ValueError("Before/after question indices do not match")
    metrics = [json.loads(line) for line in (root / "metrics.jsonl").read_text(encoding="utf-8").splitlines()]
    train = [row for row in metrics if "train/reward" in row]
    windows = []
    for start in range(1, train[-1]["step"] + 1, 10):
        rows = [row for row in train if start <= row["step"] < start + 10]
        if rows:
            windows.append({"first_step": start, "last_step": rows[-1]["step"],
                            **{key: mean(row[key] for row in rows) for key in
                               ("train/reward", "train/peer_group_fraction", "train/reverse_kl")}})
    report = {"before": evaluation_summary(before), "after": evaluation_summary(after),
            "lost_correct": sum(bool(a["correct"]) and not b["correct"] for a, b in zip(before, after)),
            "gained_correct": sum(not a["correct"] and bool(b["correct"]) for a, b in zip(before, after)),
            "last_training_record": train[-1], "training_windows": windows,
            "examples": [{"index": a["index"], "before": a["response"], "after": b["response"]}
                         for a, b in list(zip(before, after))[:5]]}
    audit_path = root / "teacher_audit.json"
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        eligible = [row for row in audit["questions"] if "teacher_correct" in row]
        drift = {row["parameter"]: row for row in audit["parameter_drift"]}
        groups = []
        for group in audit["optimizer_groups"]:
            rows = [drift[name] for name in group["parameters"]]
            original = math.sqrt(sum(row["original_norm"] ** 2 for row in rows))
            change = math.sqrt(sum(row["change_norm"] ** 2 for row in rows))
            groups.append({"representative_parameter": group["parameters"][0], "kind": group["kind"],
                           "initial_lr": group["initial_lr"], "relative_l2_change": change / original if original else None})
        report["inference_audit"] = {
            "questions_checked": len(audit["questions"]), "questions_with_peers": len(eligible),
            "sft_correct_on_peer_subset": sum(row["sft_correct"] for row in eligible),
            "current_prompt_correct": sum(row["teacher_correct"] for row in eligible),
            "positive_prompt_correct": sum(row["positive_teacher_correct"] for row in eligible),
            "degraded_teacher_correct": sum(row["degraded_teacher_correct"] for row in eligible),
            "optimizer_group_drift": groups,
            "largest_parameter_drift": sorted(audit["parameter_drift"],
                                               key=lambda row: row["relative_change"] or -1, reverse=True)[:5]}
    gate_path = root / "gate_audit.json"
    if gate_path.exists():
        audit = json.loads(gate_path.read_text(encoding="utf-8"))
        report["auxiliary_gate_intervention"] = {
            "auxiliary_parameters": audit["auxiliary_parameters"],
            "conditions": {name: evaluation_summary(condition["records"])
                           for name, condition in audit["conditions"].items()}}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--checkpoint-step", type=int, default=60)
    args = parser.parse_args()
    report = analyze(args.run_directory, args.checkpoint_step)
    path = args.run_directory / "analysis.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "examples"}, indent=2))
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
