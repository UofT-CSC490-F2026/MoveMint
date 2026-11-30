"""Exercise native MediaPipe inference, every stage's imports and writable scratch without AWS access."""

import json
import os
from pathlib import Path
import tempfile

import av
import mediapipe
import numpy as np
import pyarrow
import scipy
import sklearn

# Each dataset worker imports its pipeline, so a missing package or module fails here, before publishing.
from infra.worker import chain_worker, frontend_worker, gold_worker, kinecal_worker, training_worker
from infra.worker import exercise_worker, exercise_gold_worker
from data_pipeline.adapters.youtube_pose import pose_detector
from data_pipeline.youtube_pose import DEFAULT_MODEL
from infra.worker import rehab24_worker


training_worker.default_recipe()  # imports form_analysis, which training loads lazily
training_worker.exercise.default_recipe("shoulder_abduction")
training_worker.exercise.form_analysis("exercise_training")
import data_pipeline.synthetic_arm  # noqa: E402,F401  (exercise training remakes synthetic faults)
assert os.getuid() == 10001
with tempfile.TemporaryDirectory() as directory:
    (Path(directory) / "scratch-check").write_bytes(b"writable")
with pose_detector(DEFAULT_MODEL) as detect:
    result = detect(np.zeros((480, 640, 3), dtype=np.uint8), 0)
    assert not result.pose_landmarks  # A blank image contains no person.
print(json.dumps({"av": av.__version__, "mediapipe": mediapipe.__version__,
                  "pyarrow": pyarrow.__version__, "scipy": scipy.__version__,
                  "sklearn": sklearn.__version__,
                  "stages": [m.__name__ for m in (gold_worker, frontend_worker, kinecal_worker, training_worker,
                                                  chain_worker, rehab24_worker)],
                  "model_bytes": DEFAULT_MODEL.stat().st_size,
                  "native_cpu_inference": "passed", "nonroot_scratch": "passed"}))
