"""YouTube command checks without network access or real downloads."""

from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from data_pipeline.youtube import download_videos, load_manifest, sync_metadata, timestamp_ms, main, PROJECT_ROOT


class YouTubeTests(unittest.TestCase):
    def setUp(self):
        self.manifest_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.manifest_directory.cleanup)
        self.manifest_path = Path(self.manifest_directory.name) / "youtube.json"
        manifest = {"schema_version": 2,
                    "sources": [{"video_id": "example", "url": "https://www.youtube.com/watch?v=example"}],
                    "clips": [{"clip_id": "cycle", "video_id": "example", "exercise_id": "sit_to_stand",
                               "start_time": "00:00:00", "end_time": "00:00:14",
                               "repetitions": [{"rep_id": "one", "start_time": "00:00:00",
                                                "end_time": "00:00:14", "status": "unreviewed"}]},
                              {"clip_id": "squat", "video_id": "example", "exercise_id": "chair_squat",
                               "start_time": "00:00:31", "end_time": "00:00:35", "repetitions": []}]}
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_timestamp_conversion_and_invalid_formats(self):
        for value, expected in [("00:00:00", 0), ("00:07:03", 423000),
                                ("01:02:03.045", 3723045), ("00:00:06.5", 6500),
                                ("100:00:00", 360000000)]:
            with self.subTest(value=value):
                self.assertEqual(timestamp_ms(value), expected)
        for value in ["7:03", "00:60:00", "00:00:60", "-01:00:00", "00:00:01.0001", 6000, True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                timestamp_ms(value)

    def test_correctness_is_independent_of_review_status_and_survives_sync(self):
        original = json.loads(self.manifest_path.read_text())
        for correct in [True, False, None]:
            original["clips"][0]["repetitions"][0]["correct"] = correct
            self.manifest_path.write_text(json.dumps(original), encoding="utf-8")
            loaded = load_manifest(self.manifest_path)
            with tempfile.TemporaryDirectory() as root:
                path = Path(root) / "example.info.json"
                path.write_text('{"id":"example","duration":40}', encoding="utf-8")
                sync_metadata(loaded, root)
                rep = json.loads(path.read_text())["movemint"]["clips"][0]["repetitions"][0]
                self.assertIs(rep["correct"], correct)
                self.assertEqual(rep["status"], "unreviewed")
        for invalid in ["true", "correct", 1, 0]:
            original["clips"][0]["repetitions"][0]["correct"] = invalid
            self.manifest_path.write_text(json.dumps(original), encoding="utf-8")
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, "correct must"):
                load_manifest(self.manifest_path)

    def test_readable_manifest_converts_nested_times_without_changing_input(self):
        manifest = {"schema_version": 2,
                    "sources": [{"video_id": "example", "url": "https://www.youtube.com/watch?v=example"}],
                    "clips": [{"clip_id": "clip", "video_id": "example", "exercise_id": "sit_to_stand",
                               "start_time": "00:07:03", "end_time": "00:07:09",
                               "repetitions": [{"rep_id": "rep", "start_time": "00:07:03.125",
                                                "end_time": "00:07:08.5", "status": "unreviewed"}]}]}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "input.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            before = path.read_bytes()
            loaded = load_manifest(path)
            clip = loaded["clips"][0]
            self.assertEqual((clip["start_ms"], clip["end_ms"]), (423000, 429000))
            self.assertNotIn("start_time", clip)
            self.assertEqual(clip["repetitions"][0]["start_ms"], 423125)
            self.assertEqual(clip["repetitions"][0]["end_ms"], 428500)
            self.assertEqual(path.read_bytes(), before)
            manifest["clips"][0]["start_ms"] = 0
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not both"):
                load_manifest(path)

    def test_curated_manifest_downloads_each_source_once_across_exercises(self):
        path = self.manifest_path
        manifest = load_manifest(path)
        self.assertEqual(len(manifest["sources"]), 1)
        self.assertEqual(len(manifest["clips"]), 2)
        self.assertNotIn("repetitions", manifest)
        self.assertEqual(sum(len(clip["repetitions"]) for clip in manifest["clips"]), 1)
        with patch("data_pipeline.youtube.download_videos") as download, \
                patch("data_pipeline.youtube.sync_metadata") as sync:
            self.assertEqual(main(["--manifest", str(path)]), 0)
            download.assert_called_once()
            urls, destination = download.call_args.args
            self.assertEqual(len(urls), len(set(urls)))
            self.assertEqual(len(urls), 1)
            self.assertEqual(destination, PROJECT_ROOT / "data/sample-raw-data/youtube")
            sync.assert_called_once()
        with patch("data_pipeline.youtube.download_videos") as download:
            self.assertEqual(main(["--manifest", str(path), "--validate-only"]), 0)
            download.assert_not_called()

    def test_sync_updates_existing_sidecars_offline_and_preserves_source_metadata(self):
        manifest = {"schema_version": 2, "sources": [{"video_id": "example"}],
                    "clips": [{"clip_id": "example_clip", "video_id": "example",
                               "exercise_id": "sit_to_stand", "start_ms": 0, "end_ms": 10000,
                               "repetitions": [
                        {"rep_id": "one",
                         "start_ms": 0, "end_ms": 6000, "status": "unreviewed"},
                        {"rep_id": "two",
                         "start_ms": 7000, "end_ms": 9000, "status": "unreviewed"}]}]}
        with tempfile.TemporaryDirectory() as root:
            output = Path(root)
            path = output / "example.info.json"
            path.write_text(json.dumps({"id": "example", "title": "Original", "duration": 10,
                                        "chapters": [{"title": "Intro"}]}), encoding="utf-8")
            self.assertEqual(sync_metadata(manifest, output), 1)
            info = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(info["title"], "Original")
            self.assertEqual(info["chapters"], [{"title": "Intro"}])
            self.assertEqual(info["movemint"]["clips"], manifest["clips"])
            self.assertNotIn("repetitions", info["movemint"])
            self.assertEqual(json.loads((output / "manifest.json").read_text()), manifest)
            repetitions = manifest["clips"][0]["repetitions"]
            repetitions.pop()
            sync_metadata(manifest, output)
            self.assertEqual(len(json.loads(path.read_text())["movemint"]["clips"][0]["repetitions"]), 1)
            repetitions[0]["end_ms"] = 11000
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "exceeds source duration"):
                sync_metadata(manifest, output)
            self.assertEqual(path.read_bytes(), before)

    def test_sync_command_never_downloads(self):
        path = self.manifest_path
        with patch("data_pipeline.youtube.download_videos") as download, \
                patch("data_pipeline.youtube.sync_metadata") as sync:
            self.assertEqual(main(["--manifest", str(path), "--sync-metadata"]), 0)
            download.assert_not_called()
            sync.assert_called_once()

    def test_one_source_sidecar_contains_clips_for_both_exercises(self):
        manifest = {"schema_version": 2, "sources": [{"video_id": "example"}],
                    "clips": [{"clip_id": exercise, "video_id": "example", "exercise_id": exercise,
                               "start_ms": 0, "end_ms": 1000, "repetitions": []}
                              for exercise in ("sit_to_stand", "chair_squat")]}
        with tempfile.TemporaryDirectory() as root:
            output = Path(root)
            path = output / "example.info.json"
            path.write_text('{"id":"example","title":"Original"}', encoding="utf-8")
            self.assertEqual(sync_metadata(manifest, output), 1)
            info = json.loads(path.read_text())
            self.assertEqual(info["movemint"]["clips"], manifest["clips"])
            self.assertEqual(info["title"], "Original")
            self.assertFalse(any(path.is_dir() for path in output.iterdir()))

    def test_manifest_rejects_invalid_repetitions(self):
        source = self.manifest_path
        manifest = load_manifest(source)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "manifest.json"
            for updates in [{"start_ms": -1}, {"end_ms": 0}, {"end_ms": None},
                            {"end_ms": 15000}, {"status": "guessed"}]:
                invalid = json.loads(json.dumps(manifest))
                clip = next(clip for clip in invalid["clips"] if clip["repetitions"])
                clip["repetitions"][0].update(updates)
                path.write_text(json.dumps(invalid), encoding="utf-8")
                with self.subTest(updates=updates), self.assertRaises(ValueError):
                    load_manifest(path)

    def test_manifest_rejects_invalid_boundaries_and_unknown_sources(self):
        manifest = {"schema_version": 2,
                    "sources": [{"video_id": "example", "url": "https://www.youtube.com/watch?v=example"}],
                    "clips": [{"clip_id": "clip", "video_id": "example", "start_ms": 100, "end_ms": 50}]}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "manifest.json"
            for start, end in [(100, 50), (None, 100), (-1, 100), (True, 100)]:
                manifest["clips"][0].update(start_ms=start, end_ms=end)
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_manifest(path)
            manifest["clips"][0].update(video_id="unknown", start_ms=0, end_ms=100)
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unknown clip source"):
                load_manifest(path)

    def test_downloads_video_urls_with_metadata_and_resume_archive(self):
        urls = ["https://youtu.be/example", "https://www.youtube.com/watch?v=another&list=playlist"]
        fake_module = MagicMock()
        downloader = fake_module.YoutubeDL.return_value.__enter__.return_value
        downloader.download.return_value = 0
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules, {"yt_dlp": fake_module}):
            output = download_videos(urls, Path(root) / "raw")
            self.assertTrue(output.is_dir())
            options = fake_module.YoutubeDL.call_args.args[0]
            self.assertEqual(options["paths"]["home"], str(output))
            self.assertEqual(options["download_archive"], str(output / "downloaded.txt"))
            self.assertTrue(options["writeinfojson"])
            self.assertTrue(options["noplaylist"])
            self.assertIn("bestvideo", options["format"])
            self.assertIn("node", options["js_runtimes"])
            self.assertTrue(options["ignoreerrors"])
            self.assertFalse(options["overwrites"])
            downloader.download.assert_called_once_with(urls)

    def test_rejects_non_video_urls_before_writing(self):
        urls = ["https://example.com/video", "https://youtube.com/playlist?list=123",
                "https://youtube.com/@channel", "https://youtube.com/watch", "https://youtu.be/",
                "ytsearch:sit-to-stand", "file:///video.mp4"]
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "raw"
            for url in urls:
                with self.subTest(url=url), self.assertRaisesRegex(ValueError, "YouTube video URL"):
                    download_videos([url], output)
            self.assertFalse(output.exists())
        with self.assertRaisesRegex(ValueError, "at least one"):
            download_videos([])

    def test_download_error_returns_nonzero(self):
        fake_module = MagicMock()
        fake_module.YoutubeDL.return_value.__enter__.return_value.download.return_value = 1
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules, {"yt_dlp": fake_module}), \
                self.assertLogs("movemint.youtube", level="ERROR"):
            self.assertEqual(main(["https://youtu.be/example", "--output", root]), 1)

    def test_missing_dependency_returns_actionable_error(self):
        with patch.dict(sys.modules, {"yt_dlp": None}), self.assertLogs("movemint.youtube", level="ERROR") as logs:
            self.assertEqual(main(["https://youtu.be/example"]), 1)
        self.assertIn("pip install -r requirements.txt", " ".join(logs.output))

    def test_url_download_uses_flat_output_and_shared_archive(self):
        fake_module = MagicMock()
        fake_module.YoutubeDL.return_value.__enter__.return_value.download.return_value = 0
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules, {"yt_dlp": fake_module}):
            self.assertEqual(main(["https://youtu.be/example", "--output", root]), 0)
            folder = Path(root)
            self.assertTrue(folder.is_dir())
            options = fake_module.YoutubeDL.call_args.args[0]
            self.assertEqual(options["paths"]["home"], str(folder.resolve()))
            self.assertEqual(options["download_archive"], str(folder.resolve() / "downloaded.txt"))


if __name__ == "__main__":
    unittest.main()
