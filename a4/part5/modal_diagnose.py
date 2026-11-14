"""Inference-only audit of the stopped SDPO run; no optimizer updates."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

import modal

HERE = Path(__file__).resolve().parent if modal.is_local() else Path("/root/a4/part5")
ROOT = HERE.parents[1]
CACHE = Path("/vol/nanochat_cache/a4")
RUN_TAG = "a4-d20-sdpo-original-openmath-ultrachat-s42-4gpu-r2"
SFT_TAG = "a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat"
app = modal.App("movemint-a4-sdpo-diagnose")
volume = modal.Volume.from_name("nanochat-vol")
image = None
if modal.is_local() and "--worker" not in sys.argv:
    sys.path.insert(0, str(ROOT / "a3"))
    import nanochat_modal as a3
    image = a3.image.run_commands("cd /root/nanochat && uv pip install modal")
    image = image.add_local_file(__file__, "/root/a4/part5/modal_diagnose.py", copy=True)
    image = image.add_local_file(HERE / "sdpo.py", "/root/a4/part5/sdpo.py", copy=True)


@app.function(image=image, gpu="H100:1", cpu=8, memory=32768,
              volumes={"/vol": volume}, timeout=1800, retries=0, scaledown_window=2)
def diagnose(tag: str, mode: str = "teacher"):
    """Read existing checkpoints; write only a fresh diagnostics directory."""
    volume.reload()
    destination = CACHE / "sdpo-diagnostics" / tag
    destination.mkdir(parents=True, exist_ok=False)
    try:
        command = ["/root/nanochat/.venv/bin/python", str(HERE / "modal_diagnose.py"), "--worker", str(destination), mode]
        with (destination / "audit.log").open("w", encoding="utf-8") as stream:
            with subprocess.Popen(command, env=dict(os.environ, PYTHONUNBUFFERED="1"),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
                for line in process.stdout:
                    print(line, end="", flush=True)
                    stream.write(line)
                    stream.flush()
                code = process.wait()
        if code:
            raise subprocess.CalledProcessError(code, command)
    finally:
        volume.commit()


def gate_interventions(base, trained, tokenizer, report, destination):
    """Swap auxiliary parameters in memory only; never save or train a model."""
    import torch
    from nanochat.engine import Engine
    from tasks.gsm8k import GSM8K
    task = GSM8K(subset="main", split="test")
    names = [name for name, _ in base.named_parameters()
             if name in {"x0_lambdas", "resid_lambdas", "smear_lambda", "backout_lambda"}
             or name.startswith("smear_gate.")]
    baseline_parameters = dict(base.named_parameters())
    degraded_parameters = dict(trained.named_parameters())
    baseline_aux = {name: baseline_parameters[name].detach().clone() for name in names}
    degraded_aux = {name: degraded_parameters[name].detach().clone() for name in names}
    report.update(mode="auxiliary_gate_intervention", auxiliary_parameters=names, questions=32)
    report["conditions"] = {}
    for step, name in ((0, "original_sft"), (60, "original_sdpo60")):
        rows = json.loads((CACHE / RUN_TAG / f"gsm8k_{step:06d}.json").read_text())[:32]
        report["conditions"][name] = {"source": "saved identical evaluation", "records": rows,
                                      "correct": sum(row["correct"] for row in rows), "questions": len(rows)}
    conditions = [("sdpo60_with_sft_auxiliary", trained, degraded_parameters, baseline_aux),
                  ("sft_with_sdpo60_auxiliary", base, baseline_parameters, degraded_aux)]
    for name, model, parameters, replacement in conditions:
        for key, value in replacement.items():
            parameters[key].copy_(value)
        engine = Engine(model, tokenizer)
        records = []
        for index in range(32):
            conversation = task[index]
            prefix = tokenizer.render_for_completion(conversation)
            sequences, _ = engine.generate_batch(prefix, num_samples=1, max_tokens=256,
                                                  temperature=0.0, top_k=None, seed=42+index)
            text = tokenizer.decode(sequences[0][len(prefix):])
            records.append({"index": index, "correct": task.reward(conversation, text), "response": text})
        report["conditions"][name] = {"source": "in-memory weight intervention, no optimizer updates",
                                      "records": records, "correct": sum(r["correct"] for r in records),
                                      "questions": len(records)}
        print(json.dumps({"condition": name, "correct": sum(r["correct"] for r in records), "questions": len(records)}), flush=True)
        (destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["completed_unix"] = time.time()
    (destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def worker(destination, mode="teacher"):
    source = Path("/tmp/a4-sdpo-audit")
    with zipfile.ZipFile(CACHE / RUN_TAG / "pretrain_source.zip") as archive:
        for member in archive.infolist():
            if not (source / member.filename).resolve().is_relative_to(source.resolve()):
                raise ValueError("Unsafe archived source path")
        archive.extractall(source)
    sys.path.insert(0, str(source / "nanochat"))
    sys.path.insert(0, str(HERE))
    os.environ["NANOCHAT_BASE_DIR"] = str(CACHE / SFT_TAG)
    import torch
    from nanochat.common import compute_init, compute_cleanup
    from nanochat.checkpoint_manager import build_model
    from nanochat.engine import Engine
    from tasks.gsm8k import GSM8K
    from sdpo import Attempt, assign_peers, response_logits, reverse_kl_sum
    _, _, _, _, device = compute_init("cuda", seed=42)
    report = {"sft_tag": SFT_TAG, "sft_step": 1123, "sdpo_tag": RUN_TAG,
              "sdpo_step": 60, "inference_only": True, "started_unix": time.time()}
    try:
        with torch.no_grad():
            base, tokenizer, _ = build_model(str(CACHE / SFT_TAG / "chatsft_checkpoints" / SFT_TAG),
                                             1123, device, phase="eval")
            trained, _, _ = build_model(str(CACHE / RUN_TAG / "chatrl_checkpoints" / RUN_TAG),
                                        60, device, phase="eval")
            before = dict(base.named_parameters())
            drift = []
            for name, parameter in trained.named_parameters():
                original = before[name]
                original_norm = original.float().norm().item()
                change = (parameter.float() - original.float()).norm().item()
                drift.append({"parameter": name, "original_norm": original_norm,
                              "change_norm": change, "relative_change": change / original_norm if original_norm else None})
            report["parameter_drift"] = drift
            if mode == "gates":
                gate_interventions(base, trained, tokenizer, report, destination)
                return
            if mode != "teacher":
                raise ValueError(mode)
            # Constructing the optimizer only exposes configured groups. Never call step().
            optimizer = base.setup_optimizer(embedding_lr=0.2, unembedding_lr=0.004,
                                             matrix_lr=0.02, weight_decay=0.0)
            names = {id(p): name for name, p in base.named_parameters()}
            report["optimizer_groups"] = [{"kind": g["kind"], "initial_lr": g["lr"] * 0.05,
                                            "weight_decay": g["weight_decay"],
                                            "parameters": [names[id(p)] for p in g["params"]]}
                                           for g in optimizer.param_groups]
            del optimizer
            task = GSM8K(subset="main", split="train")
            engine = Engine(base, tokenizer)
            degraded_engine = Engine(trained, tokenizer)

            def greedy(selected_engine, prefix):
                sequences, _ = selected_engine.generate_batch(
                    prefix, num_samples=1, max_tokens=min(256, 2048 - len(prefix)),
                    temperature=0.0, top_k=None, seed=42)
                return tokenizer.decode(sequences[0][len(prefix):])

            rows = []
            for index in range(8):
                conversation = task[index]
                question = conversation["messages"][0]["content"]
                prefix = tokenizer.render_for_completion(conversation)
                attempts = []
                for offset in (0, 8):
                    sequences, masks = engine.generate_batch(prefix, num_samples=8, max_tokens=256,
                                                              temperature=1.0, top_k=None,
                                                              seed=42 + index * 16 + offset)
                    for sequence, mask in zip(sequences, masks):
                        response = sequence[len(prefix):]
                        attempts.append(Attempt(prefix, response, mask[len(prefix):],
                                                task.reward(conversation, tokenizer.decode(response))))
                counts = assign_peers(attempts, tokenizer, question, 2048)
                row = {"index": index, "question": question, "peer_counts": counts,
                       "sampled_correct": sum(a.reward for a in attempts)}
                baseline = greedy(engine, prefix)
                row.update(sft_response=baseline, sft_correct=task.reward(conversation, baseline))
                eligible = next((attempt for attempt in attempts if attempt.teacher_prefix is not None), None)
                if eligible is not None:
                    peer = min((a for a in attempts if a.reward == 1 and a.response), key=lambda a: len(a.response))
                    peer_text = tokenizer.decode(peer.response)
                    positive_prefix = tokenizer.render_for_completion({"messages": [
                        {"role": "user", "content": question + "\n\nCorrect solution:\n" + peer_text
                         + "\n\nCorrectly solve the original question."},
                        {"role": "assistant", "content": ""}]})
                    teacher_text = greedy(engine, eligible.teacher_prefix)
                    positive_text = greedy(engine, positive_prefix)
                    degraded_text = greedy(degraded_engine, eligible.teacher_prefix)
                    student_logits = response_logits(base, eligible.prefix, eligible.response, device)
                    teacher_logits = response_logits(base, eligible.teacher_prefix, eligible.response, device)
                    mask = torch.tensor(eligible.mask, device=device)
                    stop_id = tokenizer.encode_special("<|assistant_end|>")
                    row.update(peer_solution=peer_text, original_failed_attempt=tokenizer.decode(eligible.response),
                               teacher_response=teacher_text, teacher_correct=task.reward(conversation, teacher_text),
                               positive_teacher_response=positive_text,
                               positive_teacher_correct=task.reward(conversation, positive_text),
                               degraded_teacher_response=degraded_text,
                               degraded_teacher_correct=task.reward(conversation, degraded_text),
                               original_teacher_prompt=tokenizer.decode(eligible.teacher_prefix),
                               reverse_kl=reverse_kl_sum(student_logits, teacher_logits, mask).item() / max(1, mask.sum().item()),
                               student_first_eos_probability=student_logits[0].softmax(-1)[stop_id].item(),
                               teacher_first_eos_probability=teacher_logits[0].softmax(-1)[stop_id].item())
                rows.append(row)
                print(json.dumps({k: v for k, v in row.items() if k.endswith("correct") or k in ("index", "peer_counts")}), flush=True)
                report["questions"] = rows
                (destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            report["completed_unix"] = time.time()
            (destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print("Saved inference-only audit:", destination, flush=True)
    finally:
        compute_cleanup()


@app.local_entrypoint()
def main(tag: str = "peer-teacher-audit-v2", mode: str = "teacher"):
    if mode not in ("teacher", "gates"):
        raise ValueError("mode must be teacher or gates")
    call = diagnose.spawn(tag, mode)
    print(f"Submitted inference-only audit: {call.object_id}")


if __name__ == "__main__" and "--worker" in sys.argv:
    worker(Path(sys.argv[2]), sys.argv[3])
