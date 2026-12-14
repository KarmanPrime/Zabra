#!/usr/bin/env python3
"""Backend tests for Runner.add_folder."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra


def make_runner(root):
    cfg_path = root / "config.json"
    cfg = zabra.load_config(cfg_path)
    cfg.update({
        "output_dir": str(root / "out"),
        "incomplete_dir": str(root / "incomplete"),
        "state_path": str(root / "state.json"),
        "log_dir": str(root / "logs"),
        "events_path": str(root / "events.jsonl"),
        "queue_path": str(root / "queue.json"),
        "paused_flag": str(root / "paused.flag"),
    })
    paths = zabra.Paths(cfg_path, cfg)
    events = []
    runner = zabra.Runner(paths, cfg, emit=lambda *args: events.append(args))
    return runner, events


def log_messages(events):
    return [args[1] for args in events if args and args[0] == "log"]


class AddFolderBackendTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.env_patch = patch.dict(os.environ, {
            "APPDATA": str(self.root / "appdata"),
            "LOCALAPPDATA": str(self.root / "localappdata"),
        })
        self.env_patch.start()
        self.runner, self.events = make_runner(self.root)

    def tearDown(self):
        self.env_patch.stop()
        self.td.cleanup()

    def _touch(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 64)
        return path

    def test_recursion_and_extension_filtering(self):
        src = self.root / "library"
        v1 = self._touch(src / "Alpha.2020.mkv")
        v2 = self._touch(src / "nested" / "deep" / "Beta.2021.MP4")
        self._touch(src / "notes.txt")
        self._touch(src / "nested" / "info.nfo")
        self._touch(src / "nested" / "deep" / "subs.srt")

        added = self.runner.add_folder(src)
        self.assertEqual(added, 2)
        queued = {Path(item["src"]) for item in self.runner.items}
        self.assertEqual(queued, {v1, v2})
        logs = log_messages(self.events)
        self.assertTrue(any(f"Added 2 files from {src}" in m for m in logs), logs)

    def test_incomplete_directories_skipped_at_any_depth(self):
        src = self.root / "media"
        good = self._touch(src / "Good.2022.mkv")
        self._touch(src / "Incomplete" / "SkipTop.2022.mkv")
        self._touch(src / "sub" / "incomplete" / "SkipDeep.2022.mp4")
        self._touch(src / "sub" / "INCOMPLETE" / "nested" / "SkipDeeper.2022.mkv")

        seen = []
        orig = self.runner.add_manual

        def spy(path):
            seen.append(Path(path))
            return orig(path)

        with patch.object(self.runner, "add_manual", side_effect=spy):
            added = self.runner.add_folder(src)

        self.assertEqual(added, 1)
        self.assertEqual(seen, [good])
        logs = log_messages(self.events)
        self.assertTrue(any(f"Added 1 file from {src}" in m for m in logs), logs)

    def test_refuses_incomplete_folder_itself(self):
        inc = self.root / "Incomplete"
        self._touch(inc / "Movie.2022.mkv")
        added = self.runner.add_folder(inc)
        self.assertEqual(added, 0)
        self.assertEqual(self.runner.items, [])
        logs = log_messages(self.events)
        self.assertTrue(any("refusing Incomplete path:" in m for m in logs), logs)

    def test_dedupe_and_second_run_adds_zero(self):
        src = self.root / "batch"
        self._touch(src / "First.2020.mkv")
        self._touch(src / "Second.2021.mp4")

        first = self.runner.add_folder(src)
        self.assertEqual(first, 2)

        self.events.clear()
        second = self.runner.add_folder(src)
        self.assertEqual(second, 0)
        logs = log_messages(self.events)
        self.assertTrue(
            any(f"No new video files in {src} (2 already queued or done)" in m
                for m in logs),
            logs,
        )

    def test_rejected_file_not_counted(self):
        src = self.root / "mixed"
        ok = self._touch(src / "Valid.2023.mkv")
        bad = self._touch(src / "Rejected.2023.mkv")

        orig = self.runner.add_manual

        def selective(path):
            if Path(path) == bad:
                return False
            return orig(path)

        with patch.object(self.runner, "add_manual", side_effect=selective):
            added = self.runner.add_folder(src)

        self.assertEqual(added, 1)
        self.assertEqual([Path(i["src"]) for i in self.runner.items], [ok])
        logs = log_messages(self.events)
        self.assertTrue(any(f"Added 1 file from {src}" in m for m in logs), logs)

    def test_empty_folder_logs_no_video_files(self):
        src = self.root / "empty"
        src.mkdir()
        self._touch(src / "readme.txt")

        added = self.runner.add_folder(src)
        self.assertEqual(added, 0)
        logs = log_messages(self.events)
        self.assertTrue(any(f"No video files found in {src}" in m for m in logs), logs)

    def test_nonexistent_folder_returns_zero(self):
        missing = self.root / "does-not-exist"
        added = self.runner.add_folder(missing)
        self.assertEqual(added, 0)
        logs = log_messages(self.events)
        self.assertTrue(any(f"not a folder: {missing}" in m for m in logs), logs)

    def test_add_manual_exception_does_not_stop_others(self):
        src = self.root / "errors"
        a = self._touch(src / "A.2020.mkv")
        b = self._touch(src / "B.2021.mkv")
        c = self._touch(src / "C.2022.mkv")

        orig = self.runner.add_manual

        def flaky(path):
            if Path(path) == b:
                raise RuntimeError("boom")
            return orig(path)

        with patch.object(self.runner, "add_manual", side_effect=flaky):
            added = self.runner.add_folder(src)

        self.assertEqual(added, 2)
        queued = {Path(i["src"]) for i in self.runner.items}
        self.assertEqual(queued, {a, c})
        logs = log_messages(self.events)
        self.assertTrue(any(f"Added 2 files from {src}" in m for m in logs), logs)


if __name__ == "__main__":
    unittest.main()
