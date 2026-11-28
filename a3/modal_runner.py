"""Modal backend for run.py. Imported only for --target modal."""

from pathlib import Path
import sys
import tomllib


def launch(plan):
    try:
        import modal
    except ImportError as error:
        raise RuntimeError("Install Modal in your local environment: python -m pip install modal") from error

    root = Path(__file__).resolve().parent
    project = tomllib.loads((root / "nanochat" / "pyproject.toml").read_text(encoding="utf-8"))
    # requests and PyYAML are imported by upstream dataset/base_eval but omitted from its metadata.
    image = (modal.Image.debian_slim(python_version="3.11")
             .apt_install("git")
             .pip_install(*project["project"]["dependencies"], "requests", "pyyaml")
             .add_local_dir(root / "nanochat", remote_path="/opt/a3/nanochat",
                            ignore=[".venv", ".git", "__pycache__"])
             .add_local_file(root / "variants.py", remote_path="/opt/a3/variants.py")
             .add_local_file(root / "run.py", remote_path="/opt/a3/run.py"))
    volume = modal.Volume.from_name("movemint-a3", create_if_missing=True)
    app = modal.App("movemint-a3")

    @app.function(image=image, gpu=None if plan["gpu"].lower() == "none" else plan["gpu"], cpu=4, memory=16384, serialized=True,
                  timeout=plan["timeout"], volumes={"/vol": volume})
    def remote_run(remote_plan):
        sys.path.insert(0, "/opt/a3")
        from run import execute
        remote_plan.update(data_dir="/vol/cache", output_dir="/vol/outputs")
        try:
            return execute(remote_plan)
        finally:
            volume.commit()

    with modal.enable_output(), app.run():
        location = remote_run.remote(dict(plan))
    print(f"Artifacts in Modal volume movemint-a3: {location}")
    print(f"Download: modal volume get movemint-a3 outputs/{plan['run_id']} ./a3/outputs/{plan['run_id']}")
