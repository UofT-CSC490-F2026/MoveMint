"""YouTube command checks without network access or real downloads."""

from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from a2.pipelines.youtube import download_videos, load_manifest, sync_metadata, main, PROJECT_ROOT


class YouTubeTests(unittest.TestCase):
    def test_curated_manifest_downloads_each_source_once_per_exercise(self):
        path = PROJECT_ROOT / "a2/data/sample-raw-data/youtube/manifest.json"
        manifest = load_manifest(path)
        self.assertEqual(len(manifest["sources"]), 13)
        self.assertEqual(len(manifest["clips"]), 26)
        self.assertNotIn("repetitions", manifest)
        self.assertEqual(sum(len(clip["repetitions"]) for clip in manifest["clips"]), 13)
        with patch("a2.pipelines.youtube.download_videos") as download, \
                patch("a2.pipelines.youtube.sync_metadata") as sync:
            self.assertEqual(main(["--manifest", str(path)]), 0)
            all_urls = set()
            destinations = set()
            for call in download.call_args_list:
                urls, destination = call.args
                self.assertEqual(len(urls), len(set(urls)))
                all_urls.update(urls)
                destinations.add(destination.name)
            self.assertEqual(len(all_urls), 13)
            self.assertEqual(destinations, {clip["exercise_id"] for clip in manifest["clips"]})
            sync.assert_called_once()
        with patch("a2.pipelines.youtube.download_videos") as download:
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
            (output / "sit_to_stand").mkdir()
            path = output / "sit_to_stand" / "example.info.json"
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
        path = PROJECT_ROOT / "a2/data/sample-raw-data/youtube/manifest.json"
        with patch("a2.pipelines.youtube.download_videos") as download, \
                patch("a2.pipelines.youtube.sync_metadata") as sync:
            self.assertEqual(main(["--manifest", str(path), "--sync-metadata"]), 0)
            download.assert_not_called()
            sync.assert_called_once()

    def test_shared_source_metadata_is_scoped_to_each_exercise_folder(self):
        manifest = {"schema_version": 2, "sources": [{"video_id": "example"}],
                    "clips": [{"clip_id": exercise, "video_id": "example", "exercise_id": exercise,
                               "start_ms": 0, "end_ms": 1000, "repetitions": []}
                              for exercise in ("sit_to_stand", "chair_squat")]}
        with tempfile.TemporaryDirectory() as root:
            output = Path(root)
            legacy = output / "example.info.json"
            legacy.write_text('{"id":"example","title":"legacy"}', encoding="utf-8")
            for clip in manifest["clips"]:
                folder = output / clip["exercise_id"]
                folder.mkdir()
                (folder / "example.info.json").write_text('{"id":"example"}', encoding="utf-8")
            self.assertEqual(sync_metadata(manifest, output), 2)
            for clip in manifest["clips"]:
                info = json.loads((output / clip["exercise_id"] / "example.info.json").read_text())
                self.assertEqual(info["movemint"]["clips"], [clip])
            self.assertEqual(json.loads(legacy.read_text()), {"id": "example", "title": "legacy"})

    def test_manifest_rejects_invalid_repetitions(self):
        source = PROJECT_ROOT / "a2/data/sample-raw-data/youtube/manifest.json"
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
            self.assertEqual(main(["https://youtu.be/example", "--exercise", "sit_to_stand", "--output", root]), 1)

    def test_missing_dependency_returns_actionable_error(self):
        with patch.dict(sys.modules, {"yt_dlp": None}), self.assertLogs("movemint.youtube", level="ERROR") as logs:
            self.assertEqual(main(["https://youtu.be/example", "--exercise", "sit_to_stand"]), 1)
        self.assertIn("pip install -r requirements.txt", " ".join(logs.output))

    def test_url_download_creates_exercise_directory_and_keeps_archive_inside_it(self):
        fake_module = MagicMock()
        fake_module.YoutubeDL.return_value.__enter__.return_value.download.return_value = 0
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules, {"yt_dlp": fake_module}):
            self.assertEqual(main(["https://youtu.be/example", "--exercise", "sit_to_stand", "--output", root]), 0)
            folder = Path(root) / "sit_to_stand"
            self.assertTrue(folder.is_dir())
            options = fake_module.YoutubeDL.call_args.args[0]
            self.assertEqual(options["paths"]["home"], str(folder.resolve()))
            self.assertEqual(options["download_archive"], str(folder.resolve() / "downloaded.txt"))

    def test_invalid_exercise_names_do_not_write_or_download(self):
        with tempfile.TemporaryDirectory() as root, patch("a2.pipelines.youtube.download_videos") as download:
            for exercise in ["../outside", "C:/outside", "CON", "sit/stand", ""]:
                with self.subTest(exercise=exercise), self.assertLogs("movemint.youtube", level="ERROR"):
                    self.assertEqual(main(["https://youtu.be/example", "--exercise", exercise, "--output", root]), 1)
            download.assert_not_called()
            self.assertEqual(list(Path(root).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
