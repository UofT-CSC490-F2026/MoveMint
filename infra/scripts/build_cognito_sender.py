"""Package the Cognito email sender Lambda (infra/modules/app/cognito_sender) for Terraform to zip.

    python -m infra.scripts.build_cognito_sender

Run before a prod plan: Terraform zips infra/modules/app/.build/cognito_sender. Its libraries are Lambda's
(python3.12, arm64), not this machine's.
"""

import shutil
import subprocess
import sys

from data_pipeline.shared.config import PROJECT_ROOT

SOURCE = PROJECT_ROOT / "infra/modules/app/cognito_sender"
BUILD = PROJECT_ROOT / "infra/modules/app/.build/cognito_sender"


def main():
    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(parents=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                    "--target", str(BUILD), "--no-deps", "--only-binary=:all:", "--platform", "manylinux2014_aarch64",
                    "--implementation", "cp", "--python-version", "3.12", "-r", str(SOURCE / "requirements.txt")],
                   check=True)
    shutil.copy(SOURCE / "handler.py", BUILD / "handler.py")
    for cache in BUILD.rglob("__pycache__"):
        shutil.rmtree(cache)
    # Same bytes on every machine (with LF sources and auth.tf's fixed file mode), so CI's plan matches a
    # local one: console scripts carry this machine's Python path, and RECORD files their hashes. The
    # Lambda uses neither.
    shutil.rmtree(BUILD / "bin", ignore_errors=True)
    for record in BUILD.glob("*.dist-info/RECORD"):
        record.unlink()
    print(f"Built {BUILD.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
