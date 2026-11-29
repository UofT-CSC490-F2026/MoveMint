"""Download YouTube videos and source metadata into the raw data directory."""

import argparse
import json
import logging
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import parse_qs, urlparse

from .shared.config import PROJECT_ROOT


LOGGER = logging.getLogger("movemint.youtube")
DEFAULT_OUTPUT = PROJECT_ROOT / "a2/data/sample-raw-data/youtube"


def source_filename(info, video_id):
    """Validate sidecar identity and extension before using it as a filename."""
    extension = info.get("ext")
    if info.get("id") != video_id or extension not in ("mp4", "webm", "mkv", "mov", "avi"):
        raise ValueError(f"Invalid source metadata: {video_id}")
    return f"{video_id}.{extension}"


def timestamp_ms(value):
    """Parse elapsed HH:MM:SS[.mmm] using integer arithmetic."""
    if not isinstance(value, str):
        raise ValueError("Timestamp must use HH:MM:SS or HH:MM:SS.mmm")
    match = re.fullmatch(r"(\d{2,}):([0-5]\d):([0-5]\d)(?:\.(\d{1,3}))?", value, flags=re.ASCII)
    if not match:
        raise ValueError(f"Invalid timestamp {value!r}; expected HH:MM:SS or HH:MM:SS.mmm")
    hours, minutes, seconds, fraction = match.groups()
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int((fraction or "0").ljust(3, "0"))


def _convert_boundaries(interval):
    """Normalize editable timestamps; also accept generated millisecond manifests."""
    if "start_time" in interval or "end_time" in interval:
        if "start_ms" in interval or "end_ms" in interval:
            raise ValueError("Use either start_time/end_time or start_ms/end_ms, not both")
        if "start_time" not in interval or "end_time" not in interval:
            raise ValueError("Provide both start_time and end_time")
        for boundary in ("start", "end"):
            value = interval.pop(f"{boundary}_time")
            interval[f"{boundary}_ms"] = None if value is None else timestamp_ms(value)


def load_manifest(path):
    """Read source videos and proposed clip intervals; do not infer rep labels."""
    path = Path(path).expanduser()
    path = path if path.is_absolute() else PROJECT_ROOT / path
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 2:
        raise ValueError("Expected raw manifest schema_version 2 (repetitions nested under clips)")
    if "repetitions" in manifest:
        raise ValueError("Place repetitions under their matching clip_id")
    sources = manifest.get("sources", [])
    if not sources:
        raise ValueError("Manifest must contain sources")
    source_ids = set()
    for source in sources:
        source_id = source["video_id"]
        if not isinstance(source_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source_id):
            raise ValueError("Invalid video_id")
        if source_id in source_ids:
            raise ValueError(f"Duplicate source: {source_id}")
        source_ids.add(source_id)
        # Canonical URLs prevent accidental mismatch between identity and URL.
        if source["url"] != f"https://www.youtube.com/watch?v={source_id}":
            raise ValueError(f"Source URL must match video_id: {source_id}")
    clip_ids = set()
    rep_ids = set()
    for clip in manifest.get("clips", []):
        _convert_boundaries(clip)
        if clip["clip_id"] in clip_ids:
            raise ValueError(f"Duplicate clip: {clip['clip_id']}")
        clip_ids.add(clip["clip_id"])
        if clip["video_id"] not in source_ids:
            raise ValueError(f"Unknown clip source: {clip['video_id']}")
        if not isinstance(clip.get("exercise_id"), str) or not clip["exercise_id"].strip():
            raise ValueError("Each clip requires a nonempty exercise_id")
        start, end = clip["start_ms"], clip["end_ms"]
        if (start is None) != (end is None):
            raise ValueError("Clip boundaries must both be set or both be null")
        if start is not None and (type(start) is not int or type(end) is not int
                                  or not 0 <= start < end):
            raise ValueError("Clip boundaries require integer 0 <= start_ms < end_ms")
        for rep in clip.get("repetitions", []):
            _convert_boundaries(rep)
            if rep["rep_id"] in rep_ids:
                raise ValueError(f"Duplicate repetition: {rep['rep_id']}")
            rep_ids.add(rep["rep_id"])
            rep_start, rep_end = rep["start_ms"], rep["end_ms"]
            if type(rep_start) is not int or type(rep_end) is not int or not 0 <= rep_start < rep_end:
                raise ValueError("Repetition boundaries require integer 0 <= start_ms < end_ms")
            if start is None or not start <= rep_start < rep_end <= end:
                raise ValueError(f"Repetition must lie within clip: {clip['clip_id']}")
            if not clip.get("exercise_id") or rep.get("status") not in ("unreviewed", "reviewed"):
                raise ValueError("Repetitions require clip exercise_id and status (unreviewed or reviewed)")
            if rep.get("correct") is not None and type(rep["correct"]) is not bool:
                raise ValueError("Repetition correct must be true, false, or null (unknown)")
    if source_ids - {clip["video_id"] for clip in manifest.get("clips", [])}:
        raise ValueError("Each source must have at least one clip with an exercise_id")
    manifest["time_convention"] = "Source-video milliseconds, start inclusive, end exclusive; null boundaries require review before extraction."
    return manifest


def _write_json(path, value):
    """Replace a JSON file atomically so interruption cannot truncate metadata."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sync_metadata(manifest, output=DEFAULT_OUTPUT):
    """Save raw annotations and merge them into existing yt-dlp sidecars offline.

    Only our namespaced block is replaced. Missing sidecars are not fabricated.
    """
    output = Path(output).expanduser()
    output = (output if output.is_absolute() else PROJECT_ROOT / output).resolve()
    updates = []
    for source in manifest["sources"]:
        video_id = source["video_id"]
        clips = [clip for clip in manifest.get("clips", []) if clip["video_id"] == video_id]
        path = output / f"{video_id}.info.json"
        if not path.exists():
            LOGGER.warning("No metadata yet for %s; annotations remain in manifest", video_id)
            continue
        info = json.loads(path.read_text(encoding="utf-8"))
        if info.get("id") != video_id:
            raise ValueError(f"Metadata video ID mismatch: {path.name}")
        repetitions = [rep for clip in clips for rep in clip.get("repetitions", [])]
        duration = info.get("duration")
        if isinstance(duration, (int, float)) and any(rep["end_ms"] > round(duration * 1000)
                                                     for rep in repetitions):
            raise ValueError(f"Repetition exceeds source duration: {video_id}")
        info["movemint"] = {
            "schema_version": manifest["schema_version"],
            "time_convention": manifest.get("time_convention"),
            "annotation_status": manifest.get("annotation_status", "unreviewed"),
            "repetition_notes": manifest.get("repetition_notes"),
            "clips": clips,
        }
        updates.append((path, info))
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    if not manifest_path.exists() or json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
        _write_json(manifest_path, manifest)
    for path, info in updates:
        _write_json(path, info)
    LOGGER.info("Synchronized annotations into %d info.json files", len(updates))
    return len(updates)


def download_videos(urls, output=DEFAULT_OUTPUT):
    """Download individual videos, retain info JSON, and skip completed downloads.

    These are raw source assets, not canonical pose tables. MediaPipe extraction
    and exercise labeling are separate future stages.
    """
    urls = list(urls)
    if not urls:
        raise ValueError("Provide at least one YouTube video URL")
    for url in urls:
        parsed = urlparse(url)
        parts = parsed.path.strip("/").split("/")
        host = (parsed.hostname or "").lower()
        is_video = (
            host in ("youtu.be", "www.youtu.be") and len(parts) == 1 and bool(parts[0])
            or host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com")
            and (parsed.path == "/watch" and bool(parse_qs(parsed.query).get("v"))
                 or len(parts) == 2 and parts[0] in ("shorts", "live", "embed") and bool(parts[1]))
        )
        if parsed.scheme not in ("https", "http") or not is_video:
            raise ValueError(f"Expected a YouTube video URL: {url}")
    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:
        raise RuntimeError("Install pipeline dependencies: python -m pip install -r requirements.txt") from exc

    output = Path(output).expanduser()
    output = (output if output.is_absolute() else PROJECT_ROOT / output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    options = {
        "paths": {"home": str(output)},
        "outtmpl": "%(id)s.%(ext)s",
        # Pose extraction needs no audio. Fall back to video-only when YouTube
        # offers no combined stream; neither choice requires FFmpeg merging.
        "format": "best[ext=mp4]/best/bestvideo[ext=mp4]/bestvideo",
        "noplaylist": True,
        "writeinfojson": True,
        "overwrites": False,
        "download_archive": str(output / "downloaded.txt"),
        "windowsfilenames": True,
        "js_runtimes": {"deno": {}, "node": {}},
        # Try independent sources even when one is unavailable; report failure at end.
        "ignoreerrors": True,
    }
    with YoutubeDL(options) as downloader:
        if downloader.download(urls):
            raise RuntimeError("One or more YouTube downloads failed; see downloader output")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description="Download YouTube videos and metadata as raw source data.")
    parser.add_argument("urls", nargs="*", help="YouTube video URLs (no channel or playlist URLs)")
    parser.add_argument("--manifest", type=Path,
                        help="Curated dataset manifest, e.g. a2/data/sample-raw-data/manifests/youtube.json (see a2/pipelines/README.md)")
    parser.add_argument("--validate-only", action="store_true", help="Validate a manifest without downloading")
    parser.add_argument("--sync-metadata", action="store_true", help="Update raw manifest and existing info.json annotations without downloading")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="Raw output directory (relative paths use the repository root)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.manifest and args.urls:
            raise ValueError("Use either URLs or --manifest")
        if args.validate_only and not args.manifest:
            raise ValueError("--validate-only requires --manifest")
        if args.sync_metadata and (not args.manifest or args.validate_only):
            raise ValueError("--sync-metadata requires --manifest and cannot combine with --validate-only")
        manifest = load_manifest(args.manifest) if args.manifest else None
        if args.validate_only:
            LOGGER.info("Validated %d sources and %d proposed clips", len(manifest["sources"]),
                        len(manifest.get("clips", [])))
            return 0
        if args.sync_metadata:
            sync_metadata(manifest, args.output)
            return 0
        output = args.output
        if manifest:
            try:
                output = download_videos([source["url"] for source in manifest["sources"]], args.output)
            finally:
                sync_metadata(manifest, args.output)
        else:
            output = download_videos(args.urls, args.output)
        LOGGER.info("Raw videos and metadata saved under %s", output)
    except Exception as exc:
        LOGGER.error("YouTube download failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
