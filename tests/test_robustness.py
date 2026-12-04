#!/usr/bin/env python3
"""Robustness checks: ctypes paths, tool paths, selftest isolation,
legacy autostart swap and legacy single-instance detection."""
import contextlib
import ctypes
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import platform_ops
import hb_backend as hb
import zabra

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BUNDLED_CLI_MISSING = "bundled encoder binary not present (local build only)"
BUNDLED_CLI_PRESENT = bool(hb.bundled_cli())


class VolumeGuidTests(unittest.TestCase):
    def test_real_system_drive_guid_is_stable_over_200_calls(self):
        if not platform_ops.IS_WIN:
            self.skipTest("Windows only")
        root = os.environ.get("SystemDrive", "C:") + os.sep
        values = {platform_ops._volume_guid(root) for _ in range(200)}
        self.assertEqual(len(values), 1, f"unstable GUID: {values}")
        self.assertTrue(values.pop().startswith("{"), "GUID was empty")

    def test_mock_sees_three_arguments(self):
        fake = MagicMock()
        fn = fake.GetVolumeNameForVolumeMountPointW

        def answer(mount, buf, size):
            buf.value = r"\\?\Volume{12345678-1234-1234-1234-123456789012}\\"
            return 1

        fn.side_effect = answer
        with patch.object(platform_ops, "_kernel32", return_value=fake):
            got = platform_ops._volume_guid("C:\\")
        self.assertEqual(got, "{12345678-1234-1234-1234-123456789012}")
        args = fn.call_args[0]
        self.assertEqual(len(args), 3)
        self.assertEqual(args[0], "C:\\")
        self.assertEqual(args[2], 1024)


class ToolPathTests(unittest.TestCase):
    def test_full_paths_survive_empty_path(self):
        with patch.dict(os.environ, {"PATH": r"C:\Windows",
                                     "SystemRoot": r"C:\Windows"}):
            ps = platform_ops.powershell_path()
            tasklist = platform_ops.tasklist_path()
        self.assertTrue(os.path.isfile(ps), ps)
        self.assertTrue(os.path.isfile(tasklist), tasklist)
        self.assertIn("System32", ps)
        self.assertIn("System32", tasklist)

    def test_handbrake_running_checks_both_encoder_names(self):
        names = []

        def fake_run(argv, **kwargs):
            names.append(argv[2].split()[-1])
            return subprocess.CompletedProcess(argv, 0, "", "")

        with patch.object(subprocess, "run", fake_run):
            self.assertFalse(zabra.handbrake_running())
        self.assertEqual(names, [hb.ENCODER_EXE, hb.LEGACY_ENCODER_EXE])

        for found in (hb.ENCODER_EXE, hb.LEGACY_ENCODER_EXE):
            def found_run(argv, found=found, **kwargs):
                return subprocess.CompletedProcess(
                    argv, 0, "Image Name                     PID\n"
                    f"{found}                   1234\n", "")
            with patch.object(subprocess, "run", found_run):
                self.assertTrue(zabra.handbrake_running())


class SelftestConfigTests(unittest.TestCase):
    @unittest.skipUnless(BUNDLED_CLI_PRESENT, BUNDLED_CLI_MISSING)
    def test_selftest_ignores_user_tidy_settings(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = {
                "rename_and_tidy": False,
                "remove_original": False,
                "state_path": str(root / "state.json"),
                "log_dir": str(root / "logs"),
                "queue_path": str(root / "queue.json"),
                "events_path": str(root / "events.jsonl"),
                "paused_flag": str(root / "paused.flag"),
            }
            paths = zabra.Paths(root / "config.json", cfg)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                fails = zabra.selftest(paths, cfg)
            self.assertEqual(fails, 0, out.getvalue()[-2000:])

    @unittest.skipUnless(BUNDLED_CLI_PRESENT, BUNDLED_CLI_MISSING)
    def test_cli_selftest_with_tidy_off(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps({"rename_and_tidy": False,
                                            "remove_original": False}),
                                encoding="utf-8")
            env = os.environ.copy()
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["APPDATA"] = str(root / "appdata")
            env["LOCALAPPDATA"] = str(root / "localappdata")
            r = subprocess.run(
                [sys.executable, str(ROOT / "zabra.py"),
                 "--config", str(cfg_path), "--selftest"],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                creationflags=NO_WINDOW, timeout=180)
            self.assertEqual(r.returncode, 0, (r.stdout or "")[-2000:])


class LegacyAutostartTests(unittest.TestCase):
    def test_install_failure_keeps_legacy_shortcut(self):
        with tempfile.TemporaryDirectory() as td:
            legacy = Path(td) / "MovieCanon.lnk"
            legacy.write_text("old", encoding="utf-8")
            with patch.object(platform_ops, "IS_WIN", True), \
                    patch.object(platform_ops, "LEGACY_STARTUP_LINK", legacy), \
                    patch.object(platform_ops, "install_autostart",
                                 return_value=(False, "failed")), \
                    patch.object(platform_ops, "_remove_legacy_link",
                                 side_effect=AssertionError("must not recycle")):
                self.assertFalse(platform_ops.migrate_legacy_autostart())
            self.assertTrue(legacy.exists())

    def test_recycle_failure_keeps_file_without_unlink(self):
        with tempfile.TemporaryDirectory() as td:
            legacy = Path(td) / "MovieCanon.lnk"
            legacy.write_text("old", encoding="utf-8")
            old_hook = platform_ops._RECYCLE_HOOK

            def fail(_path):
                raise RuntimeError("recycle failed")

            try:
                platform_ops._RECYCLE_HOOK = fail
                with patch.object(platform_ops, "IS_WIN", True), \
                        patch.object(platform_ops, "LEGACY_STARTUP_LINK", legacy), \
                        patch.object(platform_ops, "install_autostart",
                                     return_value=(True, "ok")):
                    self.assertFalse(platform_ops.migrate_legacy_autostart())
            finally:
                platform_ops._RECYCLE_HOOK = old_hook
            self.assertTrue(legacy.exists())

    def test_success_swaps_shortcuts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "MovieCanon.lnk"
            legacy.write_text("old", encoding="utf-8")
            bin_dir = root / "bin"
            bin_dir.mkdir()

            def hook(path):
                (bin_dir / ("000_" + Path(path).name)).write_text(
                    Path(path).read_text(encoding="utf-8"), encoding="utf-8")
                Path(path).unlink()  # simulate Windows moving it to the Bin

            old_hook = platform_ops._RECYCLE_HOOK
            try:
                platform_ops._RECYCLE_HOOK = hook
                with patch.object(platform_ops, "IS_WIN", True), \
                        patch.object(platform_ops, "LEGACY_STARTUP_LINK", legacy), \
                        patch.object(platform_ops, "install_autostart",
                                     return_value=(True, "ok")):
                    self.assertTrue(platform_ops.migrate_legacy_autostart())
            finally:
                platform_ops._RECYCLE_HOOK = old_hook
            self.assertFalse(legacy.exists())
            self.assertEqual(len(list(bin_dir.iterdir())), 1)


class LegacyMutexTests(unittest.TestCase):
    def test_held_legacy_mutex_is_reported(self):
        if not zabra.IS_WIN:
            self.skipTest("Windows only")
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                     ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.CreateMutexW(None, False, "MovieCanon_SingleInstance")
        self.assertTrue(handle)
        try:
            self.assertTrue(zabra.legacy_app_running())
        finally:
            k32.CloseHandle(handle)
        self.assertFalse(zabra.legacy_app_running())


if __name__ == "__main__":
    unittest.main()
