"""Map and independently verify selected exercise bronze archives from pinned S3 bytes."""

from contextlib import contextmanager
import json
from pathlib import Path
import re
import zipfile

from data_pipeline.adapters.kinecal import GROUPS, KINECALMapper
from data_pipeline.adapters.ui_prmd import UIPRMDMapper
from data_pipeline.shared.config import PipelineConfig
from data_pipeline.shared.exercise_sources import EXERCISE_SOURCES
from .verify_pipeline_s3 import read_tables


def extract_archive(archive, root):
    """Bounded extraction; reject traversal, duplicate paths, symlinks and encrypted entries."""
    from .workflow_worker import validate_source_path

    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        names = [e.filename for e in entries]
        if len(set(names)) != len(names) or sum(e.file_size for e in entries) > 1024 ** 3:
            raise ValueError("Duplicate archive members or archive exceeds 1 GiB")
        for entry in entries:
            validate_source_path(entry.filename)
            if entry.is_dir() or entry.flag_bits & 1 or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Archive must contain ordinary unencrypted files")
            target = Path(root) / entry.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as stream, target.open("wb") as output:
                while chunk := stream.read(1024 * 1024):
                    output.write(chunk)


@contextmanager
def selected_mapper(root, exercise):
    spec = EXERCISE_SOURCES[exercise]
    provenance = json.loads((root / "source.json").read_text(encoding="utf-8"))
    if any(provenance.get(k) != v for k, v in {"exercise_id": exercise, **spec}.items()):
        raise ValueError("Bronze provenance does not match the requested exercise/source/movement")
    target = root / "extracted"
    extract_archive(root / "source.zip", target)
    files = [p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()]
    if spec["source"] == "kinecal":
        movement = re.escape(spec["movement"])
        pattern = re.compile(rf"kinecal/(\d+)/\1_{movement}/skel/(?:\d+_)?\d+\.txt")
        if not {"register.csv", "inventory.json"} <= set(files) or any(
                name not in ("register.csv", "inventory.json") and not pattern.fullmatch(name) for name in files):
            raise ValueError("KINECAL archive contains missing metadata or an unselected movement")
        mapper = KINECALMapper(target, groups=tuple(GROUPS), exercise_id=exercise)
    else:
        movement = re.escape(spec["movement"])
        pattern = re.compile(rf"(?:correct|incorrect)/Kinect/(?:Positions|Angles)/{movement}_s\d{{2}}_e\d{{2}}_(?:positions|angles)(?:_inc)?\.txt")
        if not files or any(not pattern.fullmatch(name) for name in files):
            raise ValueError(f"UI-PRMD archive must contain only segmented {spec['movement']} Kinect pairs")
        mapper = UIPRMDMapper(target, segmented=True, source_unit=provenance["source_unit"], exercise_id=exercise)
    yield mapper


def build_silver(root, exercise, output):
    with selected_mapper(root, exercise) as mapper:
        return mapper.write_parquet(config=PipelineConfig(input_uri=str(root), output_uri=str(output)))


def verify_silver(root, exercise, output):
    with selected_mapper(root, exercise) as mapper:
        expected = mapper.map()
        actual = read_tables(output, mapper.dataset_name)
        for name, table in actual.items():
            if not table.equals(getattr(expected, name), check_metadata=True):
                raise ValueError(f"{name} differs from independently mapped pinned bronze")
        return {"exercise_id": exercise, "rows": {k: t.num_rows for k, t in actual.items()},
                "participants": len(set(actual["recordings"]["participant_id"].to_pylist()))}
