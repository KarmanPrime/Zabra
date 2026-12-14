#!/usr/bin/env python3
"""All-time saved counter: Activity bar placement, backfill and persistence."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QAbstractAnimation, QPoint, QRect  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import savings  # noqa: E402
import zabra  # noqa: E402
from pyside6_gui import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])

GB = 1024 ** 3
WIDTHS = (960, 1024, 1280, 1920)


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

    def _assert_counter_in_activity_bar(self, window):
        saved = window.saved_lbl
        bar = window.activity_header
        logo = window.header_logo
        self.assertIs(saved.parent(), window.activity_header)
        self.assertTrue(saved.isVisible())
        saved_rect = saved.geometry()
        bar_rect = QRect(0, 0, bar.width(), bar.height())
        self.assertGreaterEqual(saved_rect.left(), bar_rect.left(),
                                f"counter {saved_rect} left of Activity bar {bar_rect}")
        self.assertGreaterEqual(saved_rect.top(), bar_rect.top(),
                                f"counter {saved_rect} above Activity bar {bar_rect}")
        self.assertLessEqual(saved_rect.right(), bar_rect.right(),
                             f"counter {saved_rect} right of Activity bar {bar_rect}")
        self.assertLessEqual(saved_rect.bottom(), bar_rect.bottom(),
                             f"counter {saved_rect} below Activity bar {bar_rect}")
        self.assertLessEqual(bar_rect.right() - saved_rect.right(), 16,
                             f"counter right edge {saved_rect.right()} not within "
                             f"16 px of Activity bar right edge {bar_rect.right()}")
        self.assertLessEqual(
            abs(saved_rect.center().y() - bar.height() / 2), 2,
            f"counter centre y {saved_rect.center().y()} not centred in "
            f"Activity bar height {bar.height()}")
        saved_top = saved.mapToGlobal(QPoint(0, 0)).y()
        logo_bottom = logo.mapToGlobal(QPoint(0, 0)).y() + logo.height()
        self.assertGreaterEqual(
            saved_top, logo_bottom,
            f"counter global top {saved_top} is not below header logo "
            f"global bottom {logo_bottom}")

    def _wait_for_log_animation(self, window):
        for _ in range(100):
            QTest.qWait(10)
            app.processEvents()
            anim = window._log_anim
            if anim is None or anim.state() == QAbstractAnimation.State.Stopped:
                break
        app.processEvents()

    def test_counter_parent_is_activity_header(self):
        _root, cfg, paths = self._make_paths()
        self.assertFalse(paths.savings_path.exists())
        self.assertFalse(paths.events_path.exists())
        window = self._make_window(paths, cfg)
        self.assertIn("0.0 GB", window.saved_lbl.text())
        self.assertIs(window.saved_lbl.parent(), window.activity_header)

    def test_counter_in_activity_bar_at_widths(self):
        _root, cfg, paths = self._make_paths()
        window = self._make_window(paths, cfg)
        self.assertFalse(window._log_open)
        for width in WIDTHS:
            with self.subTest(width=width):
                self._set_width(window, width)
                self._assert_counter_in_activity_bar(window)

    def test_counter_in_activity_bar_when_expanded_and_collapsed_again(self):
        _root, cfg, paths = self._make_paths()
        window = self._make_window(paths, cfg)
        self.assertFalse(window._log_open)
        window._toggle_activity()
        self._wait_for_log_animation(window)
        self.assertTrue(window._log_open)
        for width in WIDTHS:
            with self.subTest(width=width, activity="expanded"):
                self._set_width(window, width)
                self._assert_counter_in_activity_bar(window)
        window._toggle_activity()
        self._wait_for_log_animation(window)
        self.assertFalse(window._log_open)
        for width in WIDTHS:
            with self.subTest(width=width, activity="collapsed"):
                self._set_width(window, width)
                self._assert_counter_in_activity_bar(window)

    def test_long_preview_reserves_space_for_counter(self):
        _root, cfg, paths = self._make_paths()
        window = self._make_window(paths, cfg)
        window._append_log("Encoding a very long file name " * 12)
        app.processEvents()
        window._sync_activity_header()
        self.assertGreater(len(window._last_log), 96)
        self.assertGreaterEqual(window.activity_header._right_reserved,
                                window.saved_lbl.width())

    def test_large_value_fully_inside_activity_bar_at_960(self):
        _root, cfg, paths = self._make_paths()
        window = self._make_window(paths, cfg)
        self._set_width(window, 960)
        window.set_saved_total(1523000000000)
        app.processEvents()
        self.assertIn(savings.format_gb(1523000000000), window.saved_lbl.text())
        self._assert_counter_in_activity_bar(window)

    def test_header_has_no_counter_and_logo_is_centred(self):
        _root, cfg, paths = self._make_paths()
        window = self._make_window(paths, cfg)
        central = window.centralWidget()
        counter_value = savings.format_gb(window._saved_total_bytes)
        for width in (1024, 1280, 1920):
            with self.subTest(width=width):
                self._set_width(window, width)
                logo = window.header_logo
                self.assertTrue(logo.isVisible())
                self.assertLessEqual(
                    abs(logo.geometry().center().x() - central.width() / 2), 2,
                    f"logo centre x {logo.geometry().center().x()} != "
                    f"central width/2 {central.width() / 2}")
                header_rect = (window._header_row.geometry()
                               .united(window._btns_row.geometry())
                               .united(logo.geometry()))
                self.assertFalse(
                    rect_in_central(central, window.saved_lbl).intersects(header_rect),
                    "counter is in the header area")
                for widget in central.findChildren(QWidget):
                    if widget is window.saved_lbl:
                        continue
                    if not rect_in_central(central, widget).intersects(header_rect):
                        continue
                    self.assertNotEqual(widget.accessibleName(), "All-time saved")
                    text_method = getattr(widget, "text", None)
                    text = text_method() if callable(text_method) else ""
                    self.assertNotIn("ALL-TIME SAVED", text.upper())
                    self.assertNotIn(counter_value, text)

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


if __name__ == "__main__":
    unittest.main()
