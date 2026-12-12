#!/usr/bin/env python3
"""All-time saved counter: header placement, backfill and persistence."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import savings  # noqa: E402
import zabra  # noqa: E402
from pyside6_gui import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])

GB = 1024 ** 3
BUTTON_NAMES = ("pause_btn", "btn_pause_now", "watch_btn",
                "btn_scan_now", "more_btn", "btn_settings_")


def rect_in_central(central, widget):
    return QRect(widget.mapTo(central, QPoint(0, 0)), widget.size())


class AllTimeSavedTests(unittest.TestCase):
    def setUp(self):
        self._temps = []
        self._windows = []

    def tearDown(self):
        for window in reversed(self._windows):
            window.close()
        app.processEvents()
        for window in self._windows:
            window.deleteLater()
        app.processEvents()
        for temp in self._temps:
            temp.cleanup()

    def _make_paths(self):
        temp = tempfile.TemporaryDirectory()
        self._temps.append(temp)
        root = Path(temp.name)
        cfg_path = root / "config.json"
        cfg_path.write_text(json.dumps({}), encoding="utf-8")
        cfg = zabra.load_config(cfg_path)
        return root, cfg, zabra.Paths(cfg_path, cfg)

    def _make_window(self, paths, cfg):
        window = MainWindow(paths, cfg, zabra)
        self._windows.append(window)
        window.show()
        app.processEvents()
        return window

    def _set_width(self, window, width):
        window.resize(width, 780)
        app.processEvents()
        window._place_header_logo()
        app.processEvents()

    def _assert_no_button_overlap(self, window, rect):
        central = window.centralWidget()
        for name in BUTTON_NAMES:
            button_rect = rect_in_central(central, getattr(window, name))
            self.assertFalse(rect.intersects(button_rect),
                             f"counter overlaps {name}: {rect} vs {button_rect}")

    def test_zero_visible_right_of_logo_and_clear_of_buttons(self):
        _root, cfg, paths = self._make_paths()
        self.assertFalse(paths.savings_path.exists())
        self.assertFalse(paths.events_path.exists())
        window = self._make_window(paths, cfg)
        self.assertIn("0.0 GB", window.saved_lbl.text())
        central = window.centralWidget()
        for width in (1024, 1280, 1920):
            with self.subTest(width=width):
                self._set_width(window, width)
                saved = window.saved_lbl
                logo = window.header_logo
                self.assertTrue(saved.isVisible())
                self.assertTrue(logo.isVisible())
                saved_rect = rect_in_central(central, saved)
                logo_rect = rect_in_central(central, logo)
                self.assertGreaterEqual(saved_rect.left(), logo_rect.right())
                self._assert_no_button_overlap(window, saved_rect)

    def test_preseeded_savings_shows_gb(self):
        _root, cfg, paths = self._make_paths()
        paths.savings_path.write_text(
            json.dumps({"version": 1, "total_bytes": 13312000000}),
            encoding="utf-8")
        window = self._make_window(paths, cfg)
        self.assertIn("12.4 GB", window.saved_lbl.text())

    def test_backfill_from_events(self):
        _root, cfg, paths = self._make_paths()
        records = [
            {"event": "KEPT_ENCODE", "note": "",
             "size_src": 3 * GB, "size_dst": GB},
            {"event": "KEPT_ENCODE", "note": "",
             "size_src": 2 * GB, "size_dst": GB},
            {"event": "KEPT_ENCODE", "note": "source removal failed; source kept",
             "size_src": 10 * GB, "size_dst": 0},
            {"event": "KEPT_SOURCE", "note": "",
             "size_src": 10 * GB, "size_dst": 0},
        ]
        paths.events_path.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n",
            encoding="utf-8")
        window = self._make_window(paths, cfg)
        self.assertIn("3.0 GB", window.saved_lbl.text())
        self.assertTrue(paths.savings_path.is_file())
        self.assertEqual(
            json.loads(paths.savings_path.read_text(encoding="utf-8")),
            {"version": 1, "total_bytes": 3 * GB})

    def test_live_saved_total_event_updates_label(self):
        _root, cfg, paths = self._make_paths()
        paths.savings_path.write_text(
            json.dumps({"version": 1, "total_bytes": 0}), encoding="utf-8")
        window = self._make_window(paths, cfg)
        self.assertIn("0.0 GB", window.saved_lbl.text())
        window.handle_event(("saved_total", 5 * GB + GB // 2))
        app.processEvents()
        self.assertIn("5.5 GB", window.saved_lbl.text())

    def test_persistence_across_restarts(self):
        _root, cfg, paths = self._make_paths()
        first = self._make_window(paths, cfg)
        self.assertIn("0.0 GB", first.saved_lbl.text())
        first.close()
        app.processEvents()
        total = savings.add_saved(paths.savings_path, paths.events_path,
                                  10 * GB, 4 * GB)
        self.assertEqual(total, 6 * GB)
        second = self._make_window(paths, cfg)
        self.assertIn("6.0 GB", second.saved_lbl.text())

    def test_minimum_width_counter_hidden_or_clear(self):
        _root, cfg, paths = self._make_paths()
        window = self._make_window(paths, cfg)
        self._set_width(window, 960)
        saved = window.saved_lbl
        if not saved.isVisible():
            return
        central = window.centralWidget()
        rect = rect_in_central(central, saved)
        self.assertGreaterEqual(rect.left(), 0)
        self.assertGreaterEqual(rect.top(), 0)
        self.assertLess(rect.right(), central.width())
        self.assertLess(rect.bottom(), central.height())
        self._assert_no_button_overlap(window, rect)


if __name__ == "__main__":
    unittest.main()
