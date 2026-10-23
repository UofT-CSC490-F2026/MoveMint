"""Map annotated intervals of original YouTube videos to canonical pose tables."""

from bisect import bisect_left
from contextlib import ExitStack, contextmanager
from functools import partial
import hashlib
import importlib.metadata
import json
import logging
import math
from pathlib import Path

from ..shared.coordinates import normalize_world_landmarks
from ..shared.dataset_mapper import ClinicalDatasetMapper
from ..shared.schema import CAMERA_VIEWS
from ..youtube import source_filename


LOGGER = logging.getLogger("movemint.youtube_pose")


def decode_video(path):
    """Yield original decoded indices and presentation timestamps, never guessed FPS times.

    The last item is a callable returning the RGB array, so frames outside every
    clip skip the costly colour conversion.
    """
    import av

    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        origin = None
        previous = -1
        for index, frame in enumerate(container.decode(stream)):
            if frame.pts is None or frame.time_base is None:
                raise ValueError(f"Missing presentation timestamp in {path}, frame {index}")
            time = frame.pts * frame.time_base
            if origin is None:
                origin = time
            timestamp = round((time - origin) * 1000)
            if timestamp <= previous:
                raise ValueError(f"Non-increasing millisecond timestamps in {path}, frame {index}")
            previous = timestamp
            duration = frame.duration * frame.time_base if frame.duration else None
            if duration is None and stream.average_rate:
                duration = 1 / stream.average_rate
            if duration is None:
                raise ValueError(f"Frame duration unavailable in {path}")
            yield index, timestamp, max(1, round(duration * 1000)), partial(frame.to_ndarray, format="rgb24")


@contextmanager
def pose_detector(model_path):
    """Synchronous VIDEO mode processes every supplied frame in order."""
    import mediapipe as mp

    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_poses=2,
    )
    with mp.tasks.vision.PoseLandmarker.create_from_options(options) as detector:
        yield lambda rgb, timestamp: detector.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), timestamp)


def _validate_target_person(clip):
    """Reviewer hint naming the person to keep: {"position": left|right|center} or {"box": [x0, y0, x1, y1]}."""
    hint = clip.get("target_person")
    if hint is None:
        return
    box = hint.get("box") if isinstance(hint, dict) else None
    valid = isinstance(hint, dict) and len(hint) == 1 and (
        hint.get("position") in ("left", "right", "center")
        or (isinstance(box, list) and len(box) == 4
            and all(type(v) in (float, int) and math.isfinite(v) for v in box)
            and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1))
    if not valid:
        raise ValueError(f"Clip {clip['clip_id']}: target_person must be "
                         '{"position": "left"|"right"|"center"} or {"box": [x0, y0, x1, y1]} normalized')


def landmark_rows(points):
    if len(points) != 33:
        raise ValueError("MediaPipe must return 33 landmarks per pose")
    return [{"joint_id": index, "x": float(point.x), "y": float(point.y), "z": float(point.z),
             "visibility": getattr(point, "visibility", None), "presence": getattr(point, "presence", None)}
            for index, point in enumerate(points)]


class YouTubePoseMapper(ClinicalDatasetMapper):
    """One logical recording per clip; source videos are neither cut nor modified.

    Canonical indices are local to the logical recording. Source frame offsets
    and original clip times are stored in Parquet metadata for exact mapping.
    source_video_uris optionally maps video IDs to durable original locations
    when the decoder reads temporary local copies staged from cloud storage.
    """

    dataset_name = "youtube"

    def __init__(self, manifest, raw_dir, model_path, *, decoder=decode_video, detector_factory=pose_detector,
                 source_video_uris=None):
        super().__init__()
        self.manifest = manifest
        self.raw_dir = Path(raw_dir)
        self.model_path = Path(model_path)
        self.source_video_uris = dict(source_video_uris or {})
        self.decoder = decoder
        self.detector_factory = detector_factory
        self._frames = {}
        self._clips = {}
        self._provenance = {}
        if not manifest.get("clips"):
            raise ValueError("Manifest has no selected clips")
        for clip in manifest["clips"]:
            if clip.get("participant_id") is not None and (
                    not isinstance(clip["participant_id"], str) or not clip["participant_id"].strip()):
                raise ValueError("participant_id must be a nonempty pseudonymous string when supplied")
            if clip["start_ms"] is None or clip["end_ms"] is None:
                raise ValueError(f"Clip {clip['clip_id']} needs reviewed time boundaries before extraction")
            roi = clip.get("roi")
            if roi is not None and (not isinstance(roi, list) or len(roi) != 4
                    or any(type(v) not in (float, int) or not math.isfinite(v) for v in roi)
                    or not 0 <= roi[0] < roi[2] <= 1 or not 0 <= roi[1] < roi[3] <= 1):
                raise ValueError("roi must be normalized [left, top, right, bottom] within [0,1]")
            if clip.get("camera_view") is not None and clip["camera_view"] not in CAMERA_VIEWS:
                raise ValueError(f"Clip {clip['clip_id']}: camera_view must be one of {sorted(CAMERA_VIEWS)}")
            _validate_target_person(clip)
            for rep in clip.get("repetitions", []):
                if rep.get("status") != "reviewed" or type(rep.get("correct")) is not bool:
                    raise ValueError(f"Rep {rep['rep_id']} requires reviewed status and boolean correct")

    def _source_path(self, video_id):
        info_path = self.raw_dir / f"{video_id}.info.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        path = self.raw_dir / source_filename(info, video_id)
        if not path.is_file():
            raise FileNotFoundError(f"Source video missing: {path}")
        return path

    def _detect_frame(self, detect, rgb, timestamp, clip, recording_id, frame_index):
        height, width = rgb.shape[:2]
        left, top, right, bottom = 0, 0, width, height
        if clip.get("roi"):
            x0, y0, x1, y1 = clip["roi"]
            left, top, right, bottom = int(x0 * width), int(y0 * height), int(x1 * width), int(y1 * height)
            if right <= left or bottom <= top:
                raise ValueError("roi contains no pixels")
        # Cropped arrays must be contiguous for MediaPipe's image input.
        result = detect(rgb[top:bottom, left:right].copy(), timestamp)
        image = world = None
        if len(result.pose_landmarks) == len(result.pose_world_landmarks) == 1:
            image = landmark_rows(result.pose_landmarks[0])
            world = normalize_world_landmarks(landmark_rows(result.pose_world_landmarks[0]))
            for point in image:
                point["x"] = (left + point["x"] * (right - left)) / width
                point["y"] = (top + point["y"] * (bottom - top)) / height
                point["z"] *= (right - left) / width
            if world is None or any(not math.isfinite(point[axis])
                    for point in image for axis in ("x", "y", "z")):
                image = world = None
        return {"recording_id": recording_id, "frame_index": frame_index,
                "timestamp_ms": timestamp - clip["start_ms"],
                "pose_detected": world is not None,
                "image_landmarks": image, "world_landmarks": world,
                "hip_world_offset": None}

    def _extract_video(self, path, clips):
        """Decode one source video once and run every clip's detector on its frames.

        Each interval gets fresh tracking state, including overlapping clips.
        """
        extracted = {clip["clip_id"]: ([], []) for clip in clips}
        final_end = max(clip["end_ms"] for clip in clips)
        last_timestamp = last_end = -1
        with ExitStack() as videos:
            open_clips = {}
            for source_index, timestamp, duration, rgb in self.decoder(path):
                last_timestamp, last_end = timestamp, timestamp + duration
                if timestamp >= final_end:
                    break
                for clip_id in [clip_id for clip_id, (clip, _, _) in open_clips.items()
                                if timestamp >= clip["end_ms"]]:
                    open_clips.pop(clip_id)[2].close()
                active = [clip for clip in clips if clip["start_ms"] <= timestamp < clip["end_ms"]]
                if not active:
                    continue
                if callable(rgb):
                    rgb = rgb()
                for clip in active:
                    clip_id = clip["clip_id"]
                    if clip_id not in open_clips:
                        LOGGER.info("Extracting clip %s (%d-%d ms)", clip_id, clip["start_ms"], clip["end_ms"])
                        stack = videos.enter_context(ExitStack())
                        open_clips[clip_id] = (clip, stack.enter_context(self.detector_factory(self.model_path)), stack)
                    frames, source_indices = extracted[clip_id]
                    frames.append(self._detect_frame(open_clips[clip_id][1], rgb, timestamp, clip,
                                                     f"youtube:{clip_id}", len(frames)))
                    source_indices.append(source_index)
        for clip in clips:
            frames, _ = extracted[clip["clip_id"]]
            if not frames or (last_timestamp < clip["end_ms"] and last_end < clip["end_ms"]):
                raise ValueError(f"Clip interval is empty or exceeds decoded video: {clip['clip_id']}")
        return extracted

    def map_recordings(self):
        self._frames.clear()
        self._clips.clear()
        self._provenance.clear()
        by_video = {}
        for clip in self.manifest["clips"]:
            by_video.setdefault(clip["video_id"], []).append(clip)
        paths, extracted = {}, {}
        # One decoding pass per source video serves all of its clips.
        for video_id, clips in by_video.items():
            paths[video_id] = self._source_path(video_id)
            extracted.update(self._extract_video(paths[video_id], clips))
        for clip in self.manifest["clips"]:
            recording_id = f"youtube:{clip['clip_id']}"
            path = paths[clip["video_id"]]
            frames, source_indices = extracted[clip["clip_id"]]
            self._frames[recording_id] = frames
            self._clips[recording_id] = clip
            self._provenance[recording_id] = {"video_id": clip["video_id"], "clip_id": clip["clip_id"],
                "source_start_ms": clip["start_ms"], "source_end_ms": clip["end_ms"],
                "source_first_frame": source_indices[0], "roi": clip.get("roi"),
                "rep_ids": [rep["rep_id"] for rep in clip.get("repetitions", [])],
                "target_person": clip.get("target_person"), "arm_strategy": clip.get("arm_strategy"),
                "participant_identity": "provided" if clip.get("participant_id") else "unknown; grouped by source video"}
            yield {"recording_id": recording_id, "exercise_id": clip["exercise_id"],
                   "participant_id": clip.get("participant_id") or f"youtube:unknown:{clip['video_id']}",
                   "source_dataset": self.dataset_name,
                   "video_uri": self.source_video_uris.get(clip["video_id"], path.resolve().as_uri()),
                   "frame_count": len(frames), "duration_ms": clip["end_ms"] - clip["start_ms"],
                   "camera_view": clip.get("camera_view")}

    def map_pose_frames(self, recordings):
        for recording in recordings:
            yield from self._frames[recording["recording_id"]]

    def map_rep_annotations(self, recordings):
        for recording in recordings:
            recording_id = recording["recording_id"]
            clip = self._clips[recording_id]
            times = [row["timestamp_ms"] for row in self._frames[recording_id]]
            for index, rep in enumerate(clip.get("repetitions", [])):
                start, end = rep["start_ms"] - clip["start_ms"], rep["end_ms"] - clip["start_ms"]
                first, last = bisect_left(times, start), bisect_left(times, end)
                if first >= last:
                    raise ValueError(f"Rep contains no decoded frames: {rep['rep_id']}")
                yield {"recording_id": recording_id, "correct": rep["correct"], "rep_index": index,
                       "start_frame": first, "end_frame": last, "start_ms": start, "end_ms": end,
                       "label_source": "manual_review", "reviewed": True}

    def parquet_metadata(self):
        mediapipe_version = importlib.metadata.version("mediapipe")
        model_sha256 = hashlib.sha256(self.model_path.read_bytes()).hexdigest()
        return {"source_dataset": self.dataset_name, "sensor": "mediapipe_pose",
                "pose_model_version": f"mediapipe_{mediapipe_version}|model_{model_sha256[:8]}",
                "landmark_mapping": "MediaPipe 33 (identity)",
                "timestamp_source": "source_pts", "segmentation": "manual_review",
                "world_unit": "m",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "coordinate_transform": "MediaPipe world axes; no body rotation or size scaling",
                "timestamp_provenance": "PyAV presentation timestamps relative to first decoded source frame; rounded to ms",
                "frame_mapping": "source_frame = local frame_index + source_first_frame; source_ms = timestamp_ms + source_start_ms",
                "clip_sources": json.dumps(self._provenance, sort_keys=True),
                "manifest_sha256": hashlib.sha256(json.dumps(self.manifest, sort_keys=True).encode()).hexdigest(),
                "model_sha256": model_sha256,
                "mediapipe_version": mediapipe_version,
                "decoder_version": importlib.metadata.version("av"),
                "person_selection": "accept exactly one detected pose; reject zero/multiple; optional fixed ROI; identity not verified"}
