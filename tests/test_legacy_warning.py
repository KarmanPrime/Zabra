#!/usr/bin/env python3
"""Legacy-app conflict: one visible warning, exit code 3 (offscreen tests)."""
import os
import subprocess
import sys
import tempfile
import time
import ctypes
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import platform_ops  # noqa: E402
import zabra  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
app = QApplication.instance() or QApplication([])


class _FakeMutexK32:
    """Real legacy check, but a fresh Zabra mutex handle for each test."""

    def __init__(self, real):
        self.real = real

    def OpenMutexW(self, *args):
        return self.real.OpenMutexW(*args)

    def CloseHandle(self, *args):
        return self.real.CloseHandle(*args)

    def CreateMutexW(self, *args):
        ctypes.set_last_error(0)
        return 1

HOLDER_CODE = (
    "import ctypes,pathlib,sys,time\n"
    "k=ctypes.windll.kernel32\n"
    "h=k.CreateMutexW(None, False, 'MovieCanon_SingleInstance')\n"
    "assert h\n"
    "pathlib.Path(sys.argv[1]).write_text('ready', encoding='utf-8')\n"
    "time.sleep(30)\n"
)


class LegacyWarningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cfg = self.root / "config.json"
        self.cfg.write_text("{}", encoding="utf-8")
        self.holder = None

    def tearDown(self):
        if self.holder is not None:
            self.holder.terminate()
            self.holder.wait(timeout=5)
        for handler in list(zabra.log.handlers):
            handler.close()
            zabra.log.removeHandler(handler)
        self.temp.cleanup()

    def _hold_legacy_mutex(self):
        marker = self.root / "ready"
        self.holder = subprocess.Popen(
            [sys.executable, "-c", HOLDER_CODE, str(marker)],
            creationflags=NO_WINDOW, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        deadline = time.time() + 10
        while time.time() < deadline:
            if marker.exists():
                return
            time.sleep(0.1)
        self.fail("legacy mutex holder did not start")

    def _run_main(self, autostart=False):
        argv = ["zabra.py", "--config", str(self.cfg)]
        if autostart:
            argv.append("--autostart")
        code = None
        fake_k32 = _FakeMutexK32(zabra._mutex_kernel32())
        with patch.object(sys, "argv", argv), \
                patch.object(zabra, "_mutex_kernel32",
                             return_value=fake_k32), \
                patch.object(zabra, "set_app_user_model_id"), \
                patch.object(zabra, "migrate_legacy_appdata",
                             return_value=False), \
                patch.object(platform_ops, "migrate_legacy_autostart",
                             return_value=False), \
                patch.object(QMessageBox, "warning",
                             return_value=QMessageBox.StandardButton.Ok) as warn, \
                patch.object(zabra, "build_gui") as build:
            ctypes.set_last_error(0)
            try:
                zabra.main()
            except SystemExit as exc:
                code = exc.code
        return code, warn, build

    def test_warning_once_and_exit_3(self):
        self._hold_legacy_mutex()
        code, warn, build = self._run_main()
        self.assertEqual(code, 3)
        self.assertEqual(warn.call_count, 1)
        self.assertIn("MovieCanon is still running", warn.call_args[0][2])
        build.assert_not_called()

    def test_autostart_exits_3_without_dialog(self):
        self._hold_legacy_mutex()
        code, warn, build = self._run_main(autostart=True)
        self.assertEqual(code, 3)
        warn.assert_not_called()
        build.assert_not_called()

    def test_no_legacy_mutex_has_no_warning(self):
        code, warn, build = self._run_main()
        self.assertIsNone(code)
        warn.assert_not_called()
        build.assert_called_once()


if __name__ == "__main__":
    unittest.main()
