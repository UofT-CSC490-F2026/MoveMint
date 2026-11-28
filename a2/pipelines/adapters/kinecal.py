"""KINECAL Kinect v2 sit-to-stand and eyes-open balance adapter.

Source layout (PhysioNet KINECAL 1.0.3, CC0):

    <root>/register.csv                                   participant groups
    <root>/kinecal/<n>/<n>_STS-5/skel/[<body_id>_]<clock_ms>.txt   one skeleton frame per file

Each frame file has 25 lines, one per Kinect v2 joint:
``<JointName> <Tracked|Inferred|NotTracked> x y z pixel_x pixel_y`` in metres, camera
space. File names are millisecond clock readings, so timestamps come from the source.

KINECAL has no form labels. Participants were asked to stand up five times "as quickly
as possible" with arms crossed. Reps are found automatically from the knee angle and
labelled correct with ``label_source="assumed_normal"``: a cohort assumption, not a
review. Only the groups passed in are mapped (default: healthy adults and non-fallers).
Balance trials retain their frames without repetition annotations or assumed form labels.
"""

import csv
import io
import logging
import math
import posixpath
import re

import pyarrow.fs as fs

from ..shared.coordinates import hip_midpoint, kinect_to_mediapipe_axes, normalize_world_landmarks
from ..shared.dataset_mapper import ClinicalDatasetMapper, resolve_filesystem
from ..shared.segmentation import segment_frames


# Kinect v2 JointType order; native indices feed coordinates.KINECT_V2_TO_MEDIAPIPE.
KINECT_V2_JOINTS = (
    "SpineBase", "SpineMid", "Neck", "Head", "ShoulderLeft", "ElbowLeft", "WristLeft", "HandLeft",
    "ShoulderRight", "ElbowRight", "WristRight", "HandRight", "HipLeft", "KneeLeft", "AnkleLeft",
    "FootLeft", "HipRight", "KneeRight", "AnkleRight", "FootRight", "SpineShoulder", "HandTipLeft",
    "ThumbLeft", "HandTipRight", "ThumbRight",
)
_JOINT_INDEX = {name: index for index, name in enumerate(KINECT_V2_JOINTS)}
TRACKING_STATES = ("Tracked", "Inferred", "NotTracked")
# Register group codes: Healthy-Adult (<65, no falls), Non-Faller (65+), single / multiple fallers.
GROUPS = {"HA": "healthy_adult", "NF": "non_faller", "FHs": "faller_single", "FHm": "faller_multiple"}
DEFAULT_GROUPS = ("HA", "NF")
MOVEMENT = "STS-5"
# Exact movement folder suffixes in the public KINECAL 1.0.3 release.
EXERCISE_MOVEMENTS = {
    "sit_to_stand": MOVEMENT,
    "single_leg_balance": "Unilateral-Stance-Eyes-Open",
    "tandem_stance": "Tandem-Balance",
    "semi_tandem_stance": "Semi-Tandem-Balance",
}
LOGGER = logging.getLogger("movemint.kinecal")


def register_groups(text, groups):
    """{folder number: group code} for register.csv participants in the given groups."""
    selected = {}
    for row in csv.DictReader(io.StringIO(text)):
        match = re.fullmatch(r"SPPB(\d+)", (row.get("part_id") or "").strip())
        if match is None:
            raise ValueError(f"register.csv: unexpected part_id {row.get('part_id')!r}")
        group = (row.get("group") or "").strip()
        if group not in GROUPS:
            raise ValueError(f"register.csv: unknown group {group!r} for {row['part_id']}")
        if group in groups:
            selected[match.group(1)] = group
    return selected


class KINECALMapper(ClinicalDatasetMapper):
    """Map selected KINECAL skeletons and register groups into silver tables."""

    _frame_name = re.compile(r"(?:(\d+)_)?(\d+)\.txt")  # some sessions prefix a Kinect body ID

    def __init__(self, source_dir, *, groups=DEFAULT_GROUPS, dataset_name=None,
                 filesystem=None, exercise_ids=None, exercise_id="sit_to_stand"):
        if exercise_id not in EXERCISE_MOVEMENTS:
            raise ValueError(f"exercise_id must be one of {sorted(EXERCISE_MOVEMENTS)}")
        self.exercise_id = exercise_id
        self.movement = EXERCISE_MOVEMENTS[exercise_id]
        self._dataset_name = dataset_name or (
            "kinecal" if exercise_id == "sit_to_stand" else f"kinecal_{exercise_id}")
        super().__init__(exercise_ids=exercise_ids)
        unknown = set(groups) - set(GROUPS)
        if not groups or unknown:
            raise ValueError(f"groups must be a nonempty subset of {sorted(GROUPS)}")
        self.filesystem, self.source_dir = resolve_filesystem(source_dir, filesystem)
        self.groups = tuple(groups)
        self._frames = {}  # recording_id -> mapped PoseFrame rows, reused for segmentation

    @property
    def dataset_name(self):
        return self._dataset_name

    def _path(self, *parts):
        return posixpath.join(self.source_dir.replace("\\", "/"), *parts)

    def _read_text(self, path):
        with self.filesystem.open_input_stream(path) as stream:
            return stream.read().decode("utf-8-sig")

    def read_register(self):
        """{folder number: group code} for participants in the selected groups."""
        return register_groups(self._read_text(self._path("register.csv")), self.groups)

    def read_frame(self, path):
        """{Kinect joint index: (x, y, z)} for tracked or inferred joints in one frame file."""
        joints = {}
        for line_number, line in enumerate(self._read_text(path).splitlines(), 1):
            fields = line.split()
            if not fields:
                continue
            if len(fields) != 7 or fields[0] not in _JOINT_INDEX or fields[1] not in TRACKING_STATES:
                raise ValueError(f"{path}:{line_number}: expected '<joint> <state> x y z px py'")
            if fields[1] == "NotTracked":
                continue  # absent joints are omitted, never filled
            xyz = tuple(float(value) for value in fields[2:5])
            if all(math.isfinite(value) for value in xyz):
                joints[_JOINT_INDEX[fields[0]]] = xyz
        return joints

    def _frame_files(self, folder):
        """Frame files of one recording as (clock_ms, path), in time order."""
        skel = self._path("kinecal", folder, f"{folder}_{self.movement}", "skel")
        infos = self.filesystem.get_file_info(fs.FileSelector(skel, allow_not_found=True))
        files, bodies = [], set()
        for info in infos:
            match = self._frame_name.fullmatch(info.base_name)
            if info.type == fs.FileType.File and match:
                bodies.add(match.group(1))
                files.append((int(match.group(2)), info.path))
        if len(bodies) > 1:
            raise ValueError(f"{skel}: frames from several tracked bodies {sorted(map(str, bodies))}")
        return sorted(files)

    def map_recordings(self):
        self._frames = {}
        participants = sorted(self.read_register().items(), key=lambda item: int(item[0]))
        for number, (folder, group) in enumerate(participants, 1):
            files = self._frame_files(folder)
            if not files:
                continue  # not every participant completed every movement
            LOGGER.info("Reading participant %s (%d/%d): %d frames", folder, number, len(participants), len(files))
            recording_id = f"kinecal:{folder}:{self.movement.lower()}"
            start = files[0][0]
            self._frames[recording_id] = [self._pose_frame(recording_id, index, clock - start, path)
                                          for index, (clock, path) in enumerate(files)]
            yield {"recording_id": recording_id, "exercise_id": self.exercise_id,
                   "participant_id": f"kinecal:{folder}", "source_dataset": self.dataset_name,
                   "video_uri": None, "frame_count": len(files), "duration_ms": files[-1][0] - start,
                   "camera_view": "front"}  # the Kinect faced the participant
        if not self._frames:
            raise ValueError(f"No {self.movement} skeleton frames found for groups {self.groups}")

    def _pose_frame(self, recording_id, index, timestamp_ms, path):
        points = kinect_to_mediapipe_axes(self.read_frame(path), source_unit="m")
        world = normalize_world_landmarks(points)
        return {"recording_id": recording_id, "frame_index": index, "timestamp_ms": timestamp_ms,
                "pose_detected": world is not None, "image_landmarks": None,
                "world_landmarks": world,
                "hip_world_offset": hip_midpoint(points) if world is not None else None}

    def map_pose_frames(self, recordings):
        for recording in recordings:
            yield from self._frames[recording["recording_id"]]

    def map_rep_annotations(self, recordings):
        # Balance trials have neither reviewed form labels nor supplied hold boundaries.
        # Preserve their complete frames; do not apply sit-to-stand segmentation.
        if self.exercise_id != "sit_to_stand":
            return
        # No supplied boundaries: one rep per automatically detected stand-up cycle.
        for recording in recordings:
            for rep_index, bounds in enumerate(segment_frames(self._frames[recording["recording_id"]])):
                yield {"recording_id": recording["recording_id"], "rep_index": rep_index, **bounds,
                       "correct": True, "label_source": "assumed_normal", "reviewed": None}

    def parquet_metadata(self):
        return {"source_dataset": self.dataset_name, "sensor": "kinect_v2",
                "pose_model_version": "kinect_v2_sdk|kinecal_1.0.3",
                "landmark_mapping": "Kinect v2 25 -> MediaPipe 12 measured limb joints (NotTracked omitted)",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "coordinate_transform": "Kinect camera space XYZ -> (-X,-Y,Z); metres",
                "timestamp_source": "source_pts",
                "timestamp_provenance": "frame file name is a millisecond clock; offset to first frame",
                "segmentation": "auto" if self.exercise_id == "sit_to_stand" else "none",
                "movement": self.movement, "exercise_id": self.exercise_id,
                "groups": ",".join(GROUPS[group] for group in self.groups),
                "label_policy": ("assumed_normal: cohort assumption, not form-reviewed"
                                 if self.exercise_id == "sit_to_stand" else "unlabelled: no rep annotations"),
                "protocol": ("five sit-to-stands, arms crossed, as quickly as possible"
                             if self.exercise_id == "sit_to_stand" else
                             "eyes-open balance trial, up to 20 seconds; no inferred hold boundaries")}
