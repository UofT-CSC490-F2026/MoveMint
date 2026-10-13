"""Runtime settings; independent of where the pipeline is executed."""

from dataclasses import dataclass
import math
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
LOCAL_CONFIG = PROJECT_ROOT / "a2/envs/.env.configs.local"


def _location(value):
    if "://" in value:
        return value
    path = Path(value).expanduser()
    return str((path if path.is_absolute() else PROJECT_ROOT / path).resolve())


@dataclass(frozen=True)
class PipelineConfig:
    input_uri: str
    output_uri: str
    source_unit: str = "cm"
    sample_rate_hz: float = 30.0
    segmented: bool = False

    @classmethod
    def load(cls, path=LOCAL_CONFIG, *, environ=None, overrides=None):
        """Read literal .env settings, then environment and explicit CLI overrides.

        Passing path=None uses only environment variables, suitable for a future
        job runner. Relative data paths always resolve from the project root.
        No shell expansion is performed and no process variables are modified.
        """
        keys = {"PIPELINE_INPUT_URI", "PIPELINE_OUTPUT_URI", "PIPELINE_SOURCE_UNIT",
                "PIPELINE_SAMPLE_RATE_HZ", "PIPELINE_SEGMENTED"}
        values = {}
        if path is not None:
            for number, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                key, separator, value = line.partition("=")
                key, value = key.strip(), value.strip()
                if not separator or not key:
                    raise ValueError(f"Config line {number}: expected KEY=value")
                if key not in keys:
                    continue  # The shared config may contain unrelated application settings.
                if key in values:
                    raise ValueError(f"Duplicate config key: {key}")
                if value.startswith(("'", '"')):
                    if len(value) < 2 or value[-1] != value[0]:
                        raise ValueError(f"Config line {number}: unmatched quote")
                    value = value[1:-1]
                values[key] = value
        env = os.environ if environ is None else environ
        values.update({key: env[key] for key in keys if key in env})
        if overrides is not None:
            unknown = set(overrides) - keys
            if unknown:
                raise ValueError(f"Unknown pipeline settings: {sorted(unknown)}")
            values.update(overrides)
        for key in ("PIPELINE_INPUT_URI", "PIPELINE_OUTPUT_URI"):
            if not values.get(key, "").strip():
                raise ValueError(f"Missing required setting: {key}")
        unit = values.get("PIPELINE_SOURCE_UNIT", "cm")
        if unit not in ("m", "cm", "mm"):
            raise ValueError("PIPELINE_SOURCE_UNIT must be m, cm, or mm")
        rate = float(values.get("PIPELINE_SAMPLE_RATE_HZ", "30"))
        if not math.isfinite(rate) or not 0 < rate <= 1000:
            raise ValueError("PIPELINE_SAMPLE_RATE_HZ must be finite and in (0, 1000]")
        segmented = values.get("PIPELINE_SEGMENTED", "false").lower()
        if segmented not in ("true", "false"):
            raise ValueError("PIPELINE_SEGMENTED must be true or false")
        return cls(_location(values["PIPELINE_INPUT_URI"]),
                   _location(values["PIPELINE_OUTPUT_URI"]), unit, rate, segmented == "true")
