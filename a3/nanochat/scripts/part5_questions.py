"""Paired base-checkpoint completions; no SFT, tools, or validation-set scoring."""
import argparse
import csv
import gc
import hashlib
import json
import time
from pathlib import Path

import torch

from nanochat.checkpoint_manager import load_model
from nanochat.common import compute_init, compute_cleanup, get_base_dir
from nanochat.engine import Engine

DEMONSTRATIONS = (
    "Question: What is 2 + 3?\nAnswer: 5\n\n"
    "Question: What is the capital of France?\nAnswer: Paris\n\n"
    "Question: Complete the sentence: The opposite of hot is ___.\nAnswer: cold\n\n"
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    destination = Path(args.output)
    destination.mkdir(parents=True, exist_ok=True)
    manifest_path = destination / "manifest.json"
    if manifest_path.exists():
        raise FileExistsError("A comparison already exists; preserve it rather than overwriting")
    pool_path = Path(args.questions)
    with pool_path.open(encoding="utf-8", newline="") as source:
        questions = list(csv.DictReader(source, delimiter="\t"))
    assert len(questions) == len({row["id"] for row in questions}) == 80
    for row in questions:
        row["prompt"] = DEMONSTRATIONS + f"Question: {row['question']}\nAnswer:"
    settings = {"temperature": 0.0, "top_k": None, "max_tokens": 64, "seed": 42}
    manifest = {
        "created_unix": time.time(), "questions_sha256": hashlib.sha256(pool_path.read_bytes()).hexdigest(),
        "questions": questions, "demonstrations": DEMONSTRATIONS, "generation": settings,
        "source": "base", "pico": {"tag": "final-d12-s42", "step": 2520},
        "nano": {"tag": "final-d20-s42", "step": 4980},
        "stopping": "first newline, any special token, or 64 generated tokens",
        "grading": "Manual semantic correctness of first answer line against frozen answer key; "
                   "contradictions, multiple incompatible answers, and missing answers are incorrect. "
                   "Harmless elaboration, case, punctuation, and number words are accepted.",
        "selection": "Report whole pool and reverse cases; select ten observed nano-only successes if available.",
        "status": "running",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    device = compute_init("cuda", seed=42)[-1]
    results = []
    tokenizer_hash = hashlib.sha256((Path(get_base_dir()) / "tokenizer/tokenizer.pkl").read_bytes()).hexdigest()
    manifest["tokenizer_sha256"] = tokenizer_hash
    started = time.time()
    with (destination / "responses.jsonl").open("w", encoding="utf-8") as output:
        for role in ("pico", "nano"):
            config = manifest[role]
            model, tokenizer, meta = load_model("base", device, phase="eval",
                                                model_tag=config["tag"], step=config["step"])
            assert meta["step"] == config["step"]
            assert model.config.peri_ln and model.config.rope_pattern == "RRRN" and model.config.qk_norm
            manifest[role].update({"model_config": meta["model_config"],
                                   "parameters": model.num_scaling_params(),
                                   "training_tokens": meta["step"] * meta["total_batch_size"]})
            engine = Engine(model, tokenizer)
            specials = {tokenizer.encode_special(token) for token in tokenizer.get_special_tokens()}
            for question in questions:
                tokens = tokenizer.encode(question["prompt"], prepend=tokenizer.get_bos_token_id())
                assert len(tokens) + settings["max_tokens"] <= model.config.sequence_len
                generated = []
                stop = "token_limit"
                with torch.inference_mode():
                    stream = engine.generate(tokens, num_samples=1, **settings)
                    try:
                        for column, _ in stream:
                            token = column[0]
                            if token in specials:
                                stop = "special_token"
                                break
                            generated.append(token)
                            if "\n" in tokenizer.decode(generated):
                                stop = "newline"
                                break
                    finally:
                        stream.close()
                raw = tokenizer.decode(generated)
                result = {"role": role, "tag": config["tag"], "step": meta["step"],
                          "id": question["id"], "question": question["question"],
                          "raw_completion": raw, "answer": raw.split("\n", 1)[0].strip(),
                          "generated_ids": generated, "stop_reason": stop}
                results.append(result)
                output.write(json.dumps(result, ensure_ascii=False) + "\n")
                output.flush()
                print(f"{role} {question['id']}: {result['answer']}", flush=True)
            del engine, model
            gc.collect()
            torch.cuda.empty_cache()
    manifest["status"] = "completed"
    manifest["elapsed_seconds"] = time.time() - started
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    compute_cleanup()


if __name__ == "__main__":
    main()
