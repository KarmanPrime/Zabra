#!/usr/bin/env python3
"""Ship-safety tests: tidy, cleanup, verification, removal, recycle, space."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra as mc
import hb_backend as hb
import platform_ops

FIXTURE = ROOT / "test_sandbox" / "fixtures" / "fixture_clip.mkv"


def make_pipeline(td):
    cfg_path = Path(td) / "config.json"
    cfg = mc.load_config(cfg_path)
    cfg.update({
        "output_dir": str(Path(td) / "out"),
        "incomplete_dir": str(Path(td) / "incomplete"),
        "state_path": str(Path(td) / "state.json"),
        "log_dir": str(Path(td) / "logs"),
        "events_path": str(Path(td) / "events.jsonl"),
        "queue_path": str(Path(td) / "queue.json"),
        "paused_flag": str(Path(td) / "paused.flag"),
    })
    return api_paths(cfg_path, cfg), cfg


def api_paths(cfg_path, cfg):
    return mc.Paths(cfg_path, cfg)


def old(path):
    t = 1_600_000_000
    os.utime(path, (t, t))


class TidyTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.paths, self.cfg = make_pipeline(self.root)
        self.pipe = mc.Runner(self.paths, self.cfg, emit=lambda *a: None)
        self.recycled = []
        self.old_hook = platform_ops._RECYCLE_HOOK
        def hook(path):
            self.recycled.append(path)
            Path(path).unlink()
        platform_ops._RECYCLE_HOOK = hook

    def tearDown(self):
        platform_ops._RECYCLE_HOOK = self.old_hook
        self.td.cleanup()

    def test_phone_backup_files_are_not_removed(self):
        watch = self.root / "watch"
        sub = watch / "Phone Backup"
        sub.mkdir(parents=True)
        files = [sub / n for n in
                 ("IMG_1234.mp4", "beach.jpg", "taxes-2023.xlsx", "movie.srt")]
        for f in files:
            f.write_bytes(b"x" * 32)
            old(f)
        with patch.object(mc, "modified_recently", return_value=False), \
             patch.object(mc, "file_locked_for_write", return_value=False):
            self.pipe._cleanup_folder(sub, watch)
        self.assertEqual(self.recycled, [])
        self.assertTrue(all(f.exists() for f in files))

    def test_only_release_leftovers_are_cleaned(self):
        watch = self.root / "watch"
        sub = watch / "Release.2011"
        sub.mkdir(parents=True)
        files = [sub / n for n in
                 ("Release.2011.nfo", "Release.2011.txt", "sample.mkv")]
        for f in files:
            f.write_bytes(b"x" * 32)
            old(f)
        with patch.object(mc, "modified_recently", return_value=False), \
             patch.object(mc, "file_locked_for_write", return_value=False):
            self.pipe._cleanup_folder(sub, watch)
        self.assertEqual(sorted(p.name for p in self.recycled),
                         sorted(f.name for f in files))
        self.assertFalse(sub.exists())

    def test_symlink_folder_is_left_alone(self):
        watch = self.root / "watch"
        target = self.root / "outside"
        target.mkdir()
        (target / "note.txt").write_bytes(b"x")
        link = watch / "Linked"
        watch.mkdir(exist_ok=True)
        try:
            link.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        self.pipe._cleanup_folder(link, watch)
        self.assertEqual(self.recycled, [])
        self.assertTrue((target / "note.txt").exists())

    def _make_junction(self, target, link):
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, OSError) as exc:
            self.skipTest(f"junctions unavailable: {exc}")

    def test_junction_inside_release_folder_is_not_followed(self):
        watch = self.root / "watch"
        top = watch / "Junc.Movie.2020.1080p"
        top.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        video = top / "Junc.Movie.2020.1080p.mkv"
        nfo = top / "a.nfo"
        precious = outside / "precious.txt"
        for f in (video, nfo, precious):
            f.write_bytes(b"x" * 32)
            old(f)
        link = top / "extras"
        self._make_junction(outside, link)
        try:
            with patch.object(mc, "modified_recently", return_value=False), \
                 patch.object(mc, "file_locked_for_write", return_value=False):
                self.pipe._cleanup_folder(top, watch)
            self.assertTrue(precious.exists())
            self.assertEqual(self.recycled, [])
        finally:
            os.rmdir(link)

    def test_scan_does_not_follow_junction(self):
        watch = self.root / "watch"
        watch.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        outside_video = outside / "Outside.Movie.2020.mkv"
        outside_video.write_bytes(b"x" * 64)
        old(outside_video)
        link = watch / "Linked"
        self._make_junction(outside, link)
        try:
            runner = mc.Runner(self.paths, self.cfg, emit=lambda *a: None)
            runner._scan_folders()
            self.assertTrue(outside_video.exists())
            self.assertEqual(list(watch.glob("*.mkv")), [])
        finally:
            os.rmdir(link)

    def test_rename_toggle_off_leaves_watch_file_untouched(self):
        self.cfg["rename_and_tidy"] = False
        watch = self.root / "watch"
        watch.mkdir()
        src = watch / "Some.Movie.2011.1080p.WEB-DL-GRP.mkv"
        src.write_bytes(b"x" * 32)
        prepared, reason = self.pipe._prepare_source(src, watch, "Some Movie 2011")
        self.assertEqual(prepared, src)
        self.assertIsNone(reason)
        self.assertTrue(src.exists())
        self.assertEqual(self.recycled, [])


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.paths, cfg = make_pipeline(self.root)
        self.cfg = cfg
        self.src = self.root / "Some Movie 2024.mkv"
        self.src.write_bytes(b"x" * 4096)
        self.item = {"key": "file:test", "src": str(self.src),
                     "clean": "Some Movie 2024", "attempts": 0, "retry_after": 0}
        self.recycled = []
        self.old_hook = platform_ops._RECYCLE_HOOK
        platform_ops._RECYCLE_HOOK = self.recycled.append
        self.patches = [
            patch.object(mc, "require_cli", return_value="bundled.exe"),
            patch.object(mc, "scan_source", return_value={
                "color": {}, "audio": [], "subtitles": [],
                "duration": 2.0, "video": 1, "ok": True}),
            patch.object(mc, "verify_output", return_value=True),
            patch.object(mc, "wait_until_exclusive", return_value=True),
        ]
        for p in self.patches:
            p.start()

        def fake_encode(src, dst, paths, cfg, clean, **kw):
            Path(dst).write_bytes(b"y" * 128)
            return True, [], str(self.root / "logs" / "fake.log")

        self.encode_patch = patch.object(mc, "encode", side_effect=fake_encode)
        self.fake_encode = self.encode_patch.start()

    def tearDown(self):
        self.encode_patch.stop()
        for p in reversed(self.patches):
            p.stop()
        platform_ops._RECYCLE_HOOK = self.old_hook
        self.td.cleanup()

    def run_process(self):
        pipe = mc.Pipeline(self.paths, self.cfg, emit=lambda *a: None)
        return pipe.process(dict(self.item))

    def test_original_kept_when_checkbox_off(self):
        self.cfg["remove_original"] = False
        self.assertEqual(self.run_process(), "success")
        self.assertTrue(self.src.exists())
        self.assertEqual(self.recycled, [])
        self.assertTrue((self.root / "out" / "Some Movie 2024.mkv").exists())

    def test_original_recycled_by_default(self):
        def hook(p):
            self.recycled.append(p)
            Path(p).unlink()
        platform_ops._RECYCLE_HOOK = hook
        self.assertEqual(self.run_process(), "success")
        self.assertFalse(self.src.exists())
        self.assertEqual(len(self.recycled), 1)

    def test_original_moved_to_chosen_folder_with_collision(self):
        folder = self.root / "removed"
        folder.mkdir()
        (folder / self.src.name).write_bytes(b"existing")
        self.cfg["remove_destination"] = "folder"
        self.cfg["removed_folder"] = str(folder)
        self.assertEqual(self.run_process(), "success")
        self.assertFalse(self.src.exists())
        self.assertTrue((folder / "Some Movie 2024 (2).mkv").exists())
        self.assertEqual(self.recycled, [])

    def test_failed_verification_deletes_output_and_keeps_original(self):
        with patch.object(mc, "verify_output", return_value=False):
            result = self.run_process()
        self.assertEqual(result, "retry")
        self.assertTrue(self.src.exists())
        self.assertFalse((self.root / "out" / "Some Movie 2024.mkv").exists())
        state = mc.load_json(self.paths.state_path, {})
        self.assertEqual(state[self.item["key"]]["reason"],
                         "output failed verification")

    def test_blank_folder_destination_keeps_original(self):
        self.cfg["remove_destination"] = "folder"
        self.cfg["removed_folder"] = ""
        self.assertEqual(self.run_process(), "success")
        self.assertTrue(self.src.exists())
        self.assertEqual(self.recycled, [])

    def test_low_disk_space_waits_without_using_attempt(self):
        usage = Mock(free=1024)
        with patch.object(mc.shutil, "disk_usage", return_value=usage):
            result = self.run_process()
        self.assertEqual(result, "retry")
        self.fake_encode.assert_not_called()
        self.assertTrue(self.src.exists())
        state = mc.load_json(self.paths.state_path, {})
        self.assertNotIn(self.item["key"], state)  # waiting is not a failure


class RecycleSafetyTests(unittest.TestCase):
    def test_recycle_refuses_when_precheck_fails(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "file.txt"
            f.write_bytes(b"x")
            old_hook = platform_ops._RECYCLE_HOOK
            platform_ops._RECYCLE_HOOK = None
            try:
                with patch.object(platform_ops, "_can_recycle",
                                  return_value=(False, "network path")):
                    with self.assertRaises(RuntimeError) as ctx:
                        platform_ops.recycle(f)
                self.assertIn("can't safely go to the Recycle Bin", str(ctx.exception))
                self.assertTrue(f.exists())
            finally:
                platform_ops._RECYCLE_HOOK = old_hook

    def test_precheck_reasons(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "file.txt"
            f.write_bytes(b"x")
            # MaxCapacity is in MB; sizes are sparse-truncated, not written.
            cases = (
                (4, (0, 50), 1, "not a fixed"),
                (2, (0, 50), 1, "not a fixed"),
                (3, (None, None), 1, "unknown"),
                (3, (1, 50), 1, "disabled"),
                (3, (0, 50), 60, "exceeds"),
            )
            for kind, limits, size_mb, expected in cases:
                with self.subTest(expected=expected):
                    with f.open("wb") as fh:
                        fh.truncate(size_mb * 1024 * 1024)
                    with patch.object(platform_ops, "_drive_kind_and_root",
                                      return_value=(kind, "C:\\")), \
                         patch.object(platform_ops, "_volume_guid",
                                      return_value="{G}"), \
                         patch.object(platform_ops, "_bin_limits",
                                      return_value=limits):
                        passed, reason = platform_ops._can_recycle(f)
                    self.assertFalse(passed)
                    self.assertIn(expected, reason)

    def test_precheck_accepts_1mb_with_50mb_capacity(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "file.txt"
            with f.open("wb") as fh:
                fh.truncate(1024 * 1024)  # sparse 1 MB file
            with patch.object(platform_ops, "_drive_kind_and_root",
                              return_value=(3, "C:\\")), \
                 patch.object(platform_ops, "_volume_guid", return_value="{G}"), \
                 patch.object(platform_ops, "_bin_limits", return_value=(0, 50)):
                passed, reason = platform_ops._can_recycle(f)
            self.assertTrue(passed, reason)

    def test_real_bin_limits_accepts_1mb_file(self):
        with tempfile.TemporaryDirectory() as td:
            kind, root = platform_ops._drive_kind_and_root(Path(td))
            if kind != platform_ops._DRIVE_FIXED:
                self.skipTest("temp folder is not on a fixed drive")
            guid = platform_ops._volume_guid(root)
            nuke, cap = platform_ops._bin_limits(guid)
            if nuke is None or cap is None or nuke:
                self.skipTest("real Recycle Bin settings unavailable/disabled")
            if cap <= 1:
                self.skipTest("real Recycle Bin capacity is under 1 MB")
            f = Path(td) / "one.bin"
            with f.open("wb") as fh:
                fh.truncate(1024 * 1024)
            passed, reason = platform_ops._can_recycle(f)
            self.assertTrue(passed, reason)




class RealEncodeTests(unittest.TestCase):
    def test_real_short_encode_passes_verification(self):
        if not FIXTURE.is_file():
            self.skipTest("fixture missing")
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "Sample 2024.mkv"
            shutil.copyfile(FIXTURE, src)
            cfg_path = Path(td) / "config.json"
            cfg = mc.load_config(cfg_path)
            cfg["state_path"] = str(Path(td) / "state.json")
            cfg["log_dir"] = str(Path(td) / "logs")
            cfg["events_path"] = str(Path(td) / "events.jsonl")
            cfg["queue_path"] = str(Path(td) / "queue.json")
            cfg["paused_flag"] = str(Path(td) / "paused")
            paths = mc.Paths(cfg_path, cfg)
            dst = Path(td) / "out.mkv"
            cli = hb.bundled_cli()
            source_info = hb.scan_source(cli, src)
            ok, _tail, _log = hb.encode(src, dst, paths, cfg, "Real verify")
            self.assertTrue(ok)
            self.assertTrue(hb.verify_output(cli, source_info, dst))


if __name__ == "__main__":
    unittest.main(verbosity=2)
