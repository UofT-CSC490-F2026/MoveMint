"""Import saved paired responses, apply reviewed grades, and render report artifacts."""
import argparse
import csv
import hashlib
import json
import shutil
from pathlib import Path

BASE = Path(__file__).resolve().parent


def tex(value):
    escapes = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
               "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
               "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(escapes.get(char, char) for char in str(value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    data = BASE / "data"
    data.mkdir(exist_ok=True)
    if args.run_dir:
        for source, target in (("manifest.json", "protocol.json"), ("responses.jsonl", "responses.jsonl"),
                               ("runtime.json", "runtime.json")):
            shutil.copyfile(args.run_dir / source, data / target)
    protocol = json.loads((data / "protocol.json").read_text(encoding="utf-8"))
    responses = [json.loads(line) for line in (data / "responses.jsonl").read_text(encoding="utf-8").splitlines()]
    grades = json.loads((data / "grades.json").read_text(encoding="utf-8"))
    assert protocol["status"] == "completed" and len(responses) == 160
    indexed = {(row["role"], row["id"]): row for row in responses}
    assert len(indexed) == 160
    correct = {role: set(grades[f"{role}_correct_ids"]) for role in ("pico", "nano")}
    rows = []
    for question in protocol["questions"]:
        identity = question["id"]
        pair = {role: indexed[role, identity] for role in ("pico", "nano")}
        for role in pair:
            assert pair[role]["tag"] == protocol[role]["tag"]
            assert pair[role]["step"] == protocol[role]["step"]
            assert pair[role]["question"] == question["question"]
        rows.append({"id": identity, "category": question["category"], "question": question["question"],
                     "reference": question["accepted_answers"],
                     "pico_answer": pair["pico"]["answer"], "nano_answer": pair["nano"]["answer"],
                     "pico_correct": identity in correct["pico"], "nano_correct": identity in correct["nano"]})
    assert all(ids <= {row["id"] for row in rows} for ids in correct.values())
    winners = [row for row in rows if row["nano_correct"] and not row["pico_correct"]]
    reverse = [row for row in rows if row["pico_correct"] and not row["nano_correct"]]
    selected = winners[:10]
    assert len(selected) == 10, "Fewer than ten actual successes: do not fabricate the required table"
    categories = {}
    for row in rows:
        counts = categories.setdefault(row["category"], {"total": 0, "pico": 0, "nano": 0})
        counts["total"] += 1
        counts["pico"] += row["pico_correct"]
        counts["nano"] += row["nano_correct"]
    summary = {"pico_tag": protocol["pico"]["tag"], "nano_tag": protocol["nano"]["tag"],
               "total": len(rows), "pico_correct": len(correct["pico"]), "nano_correct": len(correct["nano"]),
               "both_correct": sum(row["pico_correct"] and row["nano_correct"] for row in rows),
               "nano_only": len(winners), "pico_only": len(reverse),
               "both_wrong": sum(not row["pico_correct"] and not row["nano_correct"] for row in rows),
               "categories": categories, "selected": selected, "reverse_cases": reverse,
               "responses_sha256": hashlib.sha256((data / "responses.jsonl").read_bytes()).hexdigest(),
               "pool_sha256": protocol["questions_sha256"]}
    (data / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (data / "all_answers.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    markdown = ["# Pico versus nano: observed question comparison", "",
                "Pico: **final-d12-s42**, step 2520. Nano: **final-d20-s42**, step 4980.",
                "Both are pretrained base models with Peri-LN + RRRN and QK normalization on; no SFT.", "",
                f"Across 80 fixed questions: pico {summary['pico_correct']}/80 ({100*summary['pico_correct']/80:.2f}%), "
                f"nano {summary['nano_correct']}/80 ({100*summary['nano_correct']/80:.2f}%). Both correct: {summary['both_correct']}; "
                f"nano-only: {len(winners)}; pico-only: {len(reverse)}; both wrong: {summary['both_wrong']}.", "",
                "The table selects the first ten nano-only successes in the frozen pool order. "
                "These are observed differences under one fixed prompt, not proof of a sudden emergence threshold.", "",
                "| Question | Pico answer | Nano answer |", "|---|---|---|"]
    markdown.extend(f"| {r['question']} | {r['pico_answer']} | {r['nano_answer']} |" for r in selected)
    markdown += ["", "Full pairs and grades: [all_answers.csv](data/all_answers.csv). "
                 "Raw generations: [responses.jsonl](data/responses.jsonl). "
                 "Protocol and prompts: [protocol.json](data/protocol.json).", "",
                 "Pico's Delhi was conservatively accepted as shorthand for New Delhi. "
                 "Neither model solved any of the 20 arithmetic questions in this Q/A format. "
                 "The selected wins mainly concern factual recall; reading accuracy tied, and nano "
                 "scored one fewer reasoning item. Different prompts could produce different answers."]
    (BASE / "QUESTIONS_RESULTS.md").write_text("\n".join(markdown) + "\n", encoding="utf-8")
    lines = [r"\subsection{Emergent abilities: observed pico--nano capability differences}\label{p5:questions}",
             r"We compare the final combined-architecture picochat, \texttt{final-d12-s42} "
             r"(checkpoint 2520), with nanochat \texttt{final-d20-s42} (checkpoint 4980). "
             r"Both use Peri-LN, RRRN and QK normalization; neither received chat fine-tuning. "
             r"They have 286.28M/896.58M total parameters and 1.321B/5.222B pretraining tokens, respectively. "
             r"Thus model size and training exposure both change; this does not isolate an architecture effect.",
             r"Before generating answers, we froze 80 questions and reference answers: 40 factual, "
             r"20 arithmetic, ten reasoning and ten reading questions. Each received the same three "
             r"Q/A demonstrations, greedy decoding, a 64-token limit, and first-newline or special-token stopping. "
             r"We manually graded the first answer against the fixed key, accepting harmless wording. "
             r"For example, we conservatively accepted d12's `Delhi' as shorthand for New Delhi.",
             r"Pico answered 36/80 correctly (45.00\%) and nano 43/80 (53.75\%). "
             r"Thirty questions were correct for both; 13 only for nano, six only for pico, and 31 for neither. "
             r"Table~\ref{p5:question-table} shows the first ten nano-only successes in the frozen order; "
             r"answers are reproduced without rewriting.",
             r"\begin{table}[H]\centering\small",
             r"\caption{Ten observed questions answered correctly by d20 and incorrectly by d12 under the fixed completion prompt.}",
             r"\label{p5:question-table}",
             r"\begin{tabularx}{\linewidth}{@{}X p{0.23\linewidth} p{0.25\linewidth}@{}}",
             r"\toprule Question & Pico (d12) & Nano (d20) \\ \midrule"]
    lines += [" & ".join(tex(r[key]) for key in ("question", "pico_answer", "nano_answer")) + r" \\" for r in selected]
    lines += [r"\bottomrule\end{tabularx}\end{table}",
              r"The gains are concentrated in factual recall: pico/nano scored 24/40 versus 32/40 "
              r"on facts, 0/20 versus 0/20 on arithmetic, 7/10 versus 6/10 on reasoning, "
              r"and 5/10 versus 5/10 on reading. Both often echoed arithmetic expressions instead "
              r"of calculating. Reverse cases matter: d12 correctly gave Cairo as Egypt's capital "
              r"while d20 gave Luxor, and d12 gave George Washington as the first US president "
              r"while d20 gave Abraham Lincoln. These selected examples illustrate capability "
              r"differences for two checkpoints and one prompt format; they do not establish a sudden "
              r"emergence threshold or universal inability of pico to answer those questions."
              r" Wei et al.~\cite{wei} call an ability emergent if it is not present in smaller models but is present in larger models. Our results show no clear emergent ability in this sense: the gains are recall of facts in a category d12 already partly answers (24/40), rather than new capabilities, and arithmetic stayed at 0/20 for both models."]
    rendered = "\n\n".join(lines[:4]) + "\n\n" + "\n".join(lines[4:-1]) + "\n\n" + lines[-1] + "\n"
    (BASE / "emergent_abilities.tex").write_text(rendered, encoding="utf-8")
    print(json.dumps({k:summary[k] for k in ("total", "pico_correct", "nano_correct", "nano_only", "pico_only", "both_correct", "both_wrong")}, indent=2))


if __name__ == "__main__":
    main()
