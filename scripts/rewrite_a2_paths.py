"""Rewrite a2/ imports and paths to the post-move layout. Safe to rerun.

    python scripts/rewrite_a2_paths.py           # rewrite tracked text files
    python scripts/rewrite_a2_paths.py --check   # list what would change; exit 1 if anything would

Dated records (data/, model artifacts, deployment evidence) and the docs that describe the move
itself are left as written. References this script can't map (the retired A2 model ladder,
a2/CLAUDE.md) are listed at the end for a manual fix.
"""

import argparse
from pathlib import Path
import re
import subprocess
import sys

# Not rewritten: records of what was true at the time, and docs about the move.
SKIP = (
    "a2/", "a1/", "a3/", "a4/", "data/", "form-analysis-model/artifacts/", "infra/evidence/", "docs/experiments/",
    "docs/cloud-pipeline-plan.md", "docs/cloud-pipeline-decisions.md",
    "docs/data-platform-refactor.md", "docs/review-handoff.md", "scripts/rewrite_a2_paths.py",
)
_ = r"(?<![\w-])"  # not part of a longer name, so .../MoveMint/a2/... in records is left alone
SEP = r"[/\\]"
RULES = [  # applied in order; earlier rules are more specific
    (rf"{_}from a2\.models import augment\b", "from data_pipeline import synthetic as augment"),
    (rf"{_}a2\.models\.augment\b", "data_pipeline.synthetic"),
    (rf"{_}a2{SEP}models{SEP}tests{SEP}test_augment\.py", "data_pipeline/tests/test_synthetic.py"),
    (rf"{_}a2{SEP}models{SEP}augment\.py", "data_pipeline/synthetic.py"),
    (rf"{_}a2{SEP}models{SEP}(?=[\w*]+\.(?:task|download)\b)", "data/models/"),
    (rf"{_}a2\.pipelines\b", "data_pipeline"),
    (rf"{_}a2{SEP}pipelines\b", "data_pipeline"),
    (rf"{_}a2\.demo\b", "data_pipeline.demo"),
    (rf"{_}a2{SEP}demo\b", "data_pipeline/demo"),
    (rf"{_}a2\.infra\b", "infra"),
    (rf"{_}a2{SEP}infra\b", "infra"),
    (rf"{_}a2{SEP}envs\b", "data_pipeline/envs"),
    (rf"{_}a2{SEP}diagrams\b", "data_pipeline/diagrams"),
    (rf"{_}a2{SEP}gold-pipeline-context\.md", "data_pipeline/gold-pipeline-context.md"),
    (rf"{_}a2{SEP}data\b", "data"),
]
RULES = [(re.compile(pattern), replacement) for pattern, replacement in RULES]
LEFTOVER = re.compile(rf"{_}a2(?:\.(?:models|pipelines|infra|demo)\b|{SEP}(?!a2\.pdf)[\w.-]+)")


def tracked_text_files(root):
    names = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True,
                           capture_output=True).stdout.decode().split("\0")
    for name in filter(None, names):
        path = root / name
        if name.startswith(SKIP) or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" not in data[:8192]:
            yield name, path, data.decode("utf-8", errors="surrogateescape")


def rewrite(text):
    for pattern, replacement in RULES:
        text = pattern.sub(replacement, text)
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report only; exit 1 if anything would change")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: current directory)")
    args = parser.parse_args(argv)
    changed, leftovers = [], []
    for name, path, text in tracked_text_files(args.root):
        new = rewrite(text)
        if new != text:
            changed.append(name)
            if not args.check:
                path.write_bytes(new.encode("utf-8", errors="surrogateescape"))
        for number, line in enumerate(new.splitlines(), 1):
            if LEFTOVER.search(line) and "a2-final" not in line:  # tag references are deliberate
                leftovers.append(f"{name}:{number}: {line.strip()[:120]}")
    print(f"{'Would rewrite' if args.check else 'Rewrote'} {len(changed)} files")
    for name in changed:
        print(f"  {name}")
    if leftovers:
        print(f"\n{len(leftovers)} references to fix by hand:")
        print("\n".join(f"  {line}" for line in leftovers))
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
