"""Configure isolated dev/prod S3 state, migrating an existing local state safely."""

import argparse
import json
import subprocess

from a2.pipelines.shared.config import PROJECT_ROOT
from .s3_runtime import aws_credentials, command_json


def migration_flags(backend, bucket, key, *, remote_exists, has_local):
    same = backend.get("type") == "s3" and all(backend.get("config", {}).get(name) == value
                                             for name, value in (("bucket", bucket), ("key", key)))
    if backend.get("type") == "s3" and not same:
        raise ValueError("An S3 backend already points elsewhere; refusing to abandon its state")
    if remote_exists and has_local and not same:
        raise ValueError("Both local and remote states exist; refusing to overwrite remote state")
    return ["-migrate-state", "-force-copy"] if has_local and not same else ["-reconfigure"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("dev", "prod"))
    args = parser.parse_args(argv)
    foundation = command_json("terraform", "-chdir=a2/infra/foundation", "output", "-json")
    bucket, region = (foundation[key]["value"] for key in ("state_bucket", "region"))
    account = command_json("aws", "sts", "get-caller-identity", "--output", "json")["Account"]
    directory = PROJECT_ROOT / "a2/infra/envs" / args.environment
    key = f"environments/{args.environment}/terraform.tfstate"
    # Determine whether a target already exists without treating permission errors as absence.
    listing = command_json("aws", "s3api", "list-objects-v2", "--bucket", bucket, "--prefix", key,
                           "--expected-bucket-owner", account, "--region", region, "--output", "json")
    exists = any(item["Key"] == key for item in listing.get("Contents", []))
    local_state = directory / "terraform.tfstate"
    source_state = json.loads(local_state.read_text(encoding="utf-8")) if local_state.is_file() else {}
    has_local = bool(source_state.get("resources"))
    metadata = directory / ".terraform/terraform.tfstate"
    backend = (json.loads(metadata.read_text(encoding="utf-8")).get("backend") or {}) if metadata.is_file() else {}
    flags = migration_flags(backend, bucket, key, remote_exists=exists, has_local=has_local)
    config = directory / "backend.hcl"
    config.write_text(f'bucket = "{bucket}"\nkey = "{key}"\nregion = "{region}"\nencrypt = true\nuse_lockfile = true\nallowed_account_ids = ["{account}"]\n', encoding="utf-8")
    (directory / "backend.tf").write_text('terraform {\n  backend "s3" {}\n}\n', encoding="utf-8")
    if "-migrate-state" in flags:
        # Versioned safety copy outside OneDrive before Terraform migrates the state.
        subprocess.run(["aws", "s3", "cp", str(local_state), f"s3://{bucket}/migration-backups/{args.environment}.tfstate",
                        "--region", region, "--only-show-errors"], check=True)
    with aws_credentials(region):
        subprocess.run(["terraform", f"-chdir={directory}", "init", "-input=false", *flags,
                        f"-backend-config={config}"], check=True, cwd=PROJECT_ROOT)
        if "-migrate-state" in flags:
            migrated = command_json("terraform", f"-chdir={directory}", "state", "pull")
            if any(migrated.get(name) != source_state.get(name) for name in ("lineage", "resources", "outputs")):
                raise ValueError("Migrated state differs from the safety copy; inspect before planning any changes")
    # Bootstrap has its own local state; retain a protected versioned recovery copy.
    bootstrap_state = PROJECT_ROOT / "a2/infra/foundation/terraform.tfstate"
    subprocess.run(["aws", "s3", "cp", str(bootstrap_state), f"s3://{bucket}/bootstrap/foundation.tfstate",
                    "--region", region, "--only-show-errors"], check=True)
    print(f"Configured {args.environment} state: s3://{bucket}/{key} (S3 locking enabled)")


if __name__ == "__main__":
    main()
