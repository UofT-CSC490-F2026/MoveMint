"""Ask one question using the same completion format as the paired comparison."""
import argparse

import torch

from nanochat.checkpoint_manager import load_model
from nanochat.common import compute_init, compute_cleanup
from nanochat.engine import Engine
from scripts.part5_questions import DEMONSTRATIONS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depth", type=int, choices=(12, 20), default=20)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--max-tokens", type=int, default=64)
    parser.add_argument("--temperature", type=float, default=0.0)
    args = parser.parse_args()
    if not args.prompt.strip() or not 1 <= args.max_tokens <= 256 or not 0 <= args.temperature <= 2:
        parser.error("Supply a question, 1–256 max tokens, and temperature between 0 and 2")
    tag = f"final-d{args.depth}-s42"
    step = {12: 2520, 20: 4980}[args.depth]
    device = compute_init("cuda", seed=42)[-1]
    model, tokenizer, _ = load_model("base", device, phase="eval", model_tag=tag, step=step)
    prompt = DEMONSTRATIONS + f"Question: {args.prompt}\nAnswer:"
    tokens = tokenizer.encode(prompt, prepend=tokenizer.get_bos_token_id())
    if len(tokens) + args.max_tokens > model.config.sequence_len:
        raise ValueError("Question exceeds the model's 2048-token context budget")
    specials = {tokenizer.encode_special(token) for token in tokenizer.get_special_tokens()}
    generated = []
    with torch.inference_mode():
        stream = Engine(model, tokenizer).generate(tokens, num_samples=1, max_tokens=args.max_tokens,
                                                  temperature=args.temperature, top_k=None, seed=42)
        try:
            for column, _ in stream:
                token = column[0]
                if token in specials:
                    break
                generated.append(token)
                if "\n" in tokenizer.decode(generated):
                    break
        finally:
            stream.close()
    answer = tokenizer.decode(generated).split("\n", 1)[0].strip()
    print(f"\nModel: {tag}, checkpoint {step}\nQuestion: {args.prompt}\nAnswer: {answer}", flush=True)
    compute_cleanup()


if __name__ == "__main__":
    main()
