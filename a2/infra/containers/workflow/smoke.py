"""Exercise native MediaPipe inference, gold imports and writable scratch without AWS access."""

import json
import os
from pathlib import Path
import tempfile

import av
import mediapipe
import numpy as np
import pyarrow
import scipy

from a2.infra.worker import gold_worker  # Gold stage: pipeline, features (SciPy), validation.
from a2.pipelines.adapters.youtube_pose import pose_detector
from a2.pipelines.youtube_pose import DEFAULT_MODEL


assert os.getuid() == 10001
with tempfile.TemporaryDirectory() as directory:
    (Path(directory) / "scratch-check").write_bytes(b"writable")
with pose_detector(DEFAULT_MODEL) as detect:
    result = detect(np.zeros((480, 640, 3), dtype=np.uint8), 0)
    assert not result.pose_landmarks  # A blank image contains no person.
print(json.dumps({"av": av.__version__, "mediapipe": mediapipe.__version__,
                  "pyarrow": pyarrow.__version__, "scipy": scipy.__version__, "gold_stage": gold_worker.__name__,
                  "model_bytes": DEFAULT_MODEL.stat().st_size,
                  "native_cpu_inference": "passed", "nonroot_scratch": "passed"}))
