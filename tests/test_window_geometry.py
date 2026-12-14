#!/usr/bin/env python3
"""Window geometry persistence, restoration and off-screen safety."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra  # noqa: E402
from pyside6_gui import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeScreen:
    """The offscreen platform is only 800x800; tests use a normal desktop."""

    def geometry(self):
        return QRect(0, 0, 1920, 1080)

    def availableGeometry(self):
        return QRect(0, 0, 1920, 1080)


class WindowGeometryTests(unittest.TestCase):
    def setUp(self):
        # Keep Qt's internal screen clamping out of the persistence checks.
        screen = FakeScreen()
        for name, value in (("primaryScreen", screen), ("screens", [screen])):
            patcher = patch.object(QGuiApplication, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        min_patcher = patch.object(MainWindow, "setMinimumSize", autospec=True)
        min_patcher.start()
        self.addCleanup(min_patcher.stop)

        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cfg_path = self.root / "config.json"
        self.cfg = dict(zabra.DEFAULT_CONFIG)
        self.cfg["state_path"] = str(self.root / "state.json")
        self.cfg_path.write_text(json.dumps(self.cfg), encoding="utf-8")
        self.paths = zabra.Paths(self.cfg_path, self.cfg)
        self.state_file = self.paths.state_path.parent / "window_state.json"
        self.window = None

    def tearDown(self):
        if self.window is not None:
            self.window._geometry_timer.stop()
            self.window.close()
            app.processEvents()
        self.temp.cleanup()

    def _make_window(self):
        self.window = MainWindow(self.paths, self.cfg, zabra)
        self.window.show()
        app.processEvents()
        return self.window

    def test_first_run_is_centred_and_writes_no_file(self):
        window = self._make_window()
        self.assertFalse(self.state_file.exists())
        area = QGuiApplication.primaryScreen().availableGeometry()
        centre = window.geometry().center()
        self.assertLessEqual(abs(centre.x() - area.center().x()), 2)
        self.assertLessEqual(abs(centre.y() - area.center().y()), 2)

    def test_save_restore_geometry(self):
        window = self._make_window()
        target = QRect(3, 140, 848, 500)
        window.setGeometry(target)
        app.processEvents()
        window._save_window_state()
        before = window.geometry().getRect()
        window._geometry_timer.stop()
        window.close()
        app.processEvents()
        restored = self._make_window()
        self.assertEqual(restored.geometry().getRect(), before)
        self.assertEqual(before, target.getRect())

    def test_maximized_flag_round_trips_with_normal_geometry(self):
        window = self._make_window()
        normal = QRect(20, 140, 798, 400)
        window.setGeometry(normal)
        app.processEvents()
        window.showMaximized()
        app.processEvents()
        window._save_window_state()
        data = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertTrue(data["maximized"])
        window._geometry_timer.stop()
        window.close()
        app.processEvents()
        again = self._make_window()
        self.assertTrue(again.isMaximized())
        again.showNormal()
        app.processEvents()
        self.assertEqual(again.geometry().width(), normal.width())
        self.assertEqual(again.geometry().height(), normal.height())

    def test_offscreen_rectangle_is_centred_on_primary(self):
        window = self._make_window()
        window.setGeometry(QRect(5000, 5000, 1040, 500))
        app.processEvents()
        window._clamp_geometry()
        app.processEvents()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.assertTrue(area.intersects(window.geometry()))
        self.assertTrue(window._geometry_ok_on_screen(window.geometry()))
        self.assertLessEqual(
            abs(window.geometry().center().x() - area.center().x()), 2)

    def test_corrupt_state_is_ignored(self):
        self.state_file.write_text("{bad json", encoding="utf-8")
        window = self._make_window()
        self.assertFalse(window.isMaximized())
        self.assertEqual(window.geometry().width(), 1180)

    def test_debounced_save_after_move(self):
        window = self._make_window()
        window.setGeometry(QRect(10, 220, 1040, 500))
        app.processEvents()
        deadline = time.time() + 2.0
        while time.time() < deadline and not self.state_file.exists():
            app.processEvents()
            time.sleep(0.05)
        self.assertTrue(self.state_file.exists(), "no debounced save")


if __name__ == "__main__":
    unittest.main()
