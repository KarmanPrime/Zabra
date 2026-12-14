#!/usr/bin/env python3
"""Status pill: in the right button row, left of Scan now, offscreen."""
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
import zabra  # noqa: E402
from pyside6_gui import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


class StatusPillPositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.cfg_path = cls.root / "config.json"
        cls.cfg_path.write_text(json.dumps({}), encoding="utf-8")
        cls.cfg = zabra.load_config(cls.cfg_path)
        cls.paths = zabra.Paths(cls.cfg_path, cls.cfg)
        cls.window = MainWindow(cls.paths, cls.cfg, zabra)
        cls.window.show()
        app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.window.close()
        cls.temp.cleanup()

    def setUp(self):
        self.window._apply_pause(False)
        app.processEvents()

    def _rect(self, widget):
        central = self.window.centralWidget()
        return QRect(widget.mapTo(central, QPoint(0, 0)), widget.size())

    def _set_width(self, width):
        self.window.resize(width, 780)
        app.processEvents()
        self.window._place_header_logo()
        app.processEvents()

    def _assert_no_overlaps(self, rects):
        names = list(rects)
        for index, name in enumerate(names):
            for other in names[index + 1:]:
                self.assertFalse(
                    rects[name].intersects(rects[other]),
                    f"{name} {rects[name]} overlaps {other} {rects[other]}")

    def _right_row_rects(self):
        window = self.window
        return {
            "pill": self._rect(window.state_lbl),
            "scan_now": self._rect(window.btn_scan_now),
            "more": self._rect(window.more_btn),
            "settings": self._rect(window.btn_settings_),
        }

    def _assert_pill_left_of_scan(self):
        rects = self._right_row_rects()
        pill = rects["pill"]
        scan = rects["scan_now"]
        self.assertLess(pill.right(), scan.left(),
                        f"pill {pill} is not left of Scan now {scan}")
        pill_gap = scan.left() - pill.right()
        scan_gap = rects["more"].left() - scan.right()
        self.assertLessEqual(
            abs(pill_gap - scan_gap), 1,
            f"pill-Scan gap {pill_gap} != Scan-More gap {scan_gap}")
        self.assertLessEqual(
            abs(pill.center().y() - scan.center().y()), 2,
            f"pill centre y {pill.center().y()} != "
            f"Scan now centre y {scan.center().y()}")
        self._assert_no_overlaps(rects)
        logo = self.window.header_logo
        if logo.isVisible():
            self.assertFalse(pill.intersects(self._rect(logo)),
                             f"pill {pill} overlaps logo {self._rect(logo)}")

    def test_pill_left_of_scan_now_at_widths_in_both_states(self):
        for width in (960, 1024, 1280, 1920):
            for paused in (False, True):
                with self.subTest(width=width, paused=paused):
                    self.window._apply_pause(paused)
                    app.processEvents()
                    self._set_width(width)
                    self._assert_pill_left_of_scan()

    def test_pill_is_not_in_top_left(self):
        self._set_width(1280)
        pill = self._rect(self.window.state_lbl)
        watch = self._rect(self.window.watch_btn)
        scan = self._rect(self.window.btn_scan_now)
        self.assertGreater(pill.left(), watch.right(),
                           f"pill {pill} is not right of Watching {watch}")
        self.assertLessEqual(pill.top(), scan.bottom(),
                             f"pill {pill} is not in Scan now row {scan}")
        self.assertLessEqual(scan.top(), pill.bottom(),
                             f"pill {pill} is not in Scan now row {scan}")

    def test_longest_pill_text_has_no_overlap_at_960(self):
        self.window._apply_pause(True)
        app.processEvents()
        self._set_width(960)
        self.assertEqual(self.window.state_lbl.text(), "Paused")
        self._assert_no_overlaps(self._right_row_rects())
        self.assertFalse(
            self._rect(self.window.state_lbl).intersects(
                self._rect(self.window.watch_btn)),
            "Paused pill overlaps Watching at 960")

        self.window.state_lbl.setText("Paused (waiting)")
        app.processEvents()
        self.window._place_header_logo()
        app.processEvents()
        self._assert_no_overlaps(self._right_row_rects())
        self.assertFalse(
            self._rect(self.window.state_lbl).intersects(
                self._rect(self.window.watch_btn)),
            "long pill text overlaps Watching at 960")
        logo = self.window.header_logo
        if logo.isVisible():
            self.assertFalse(
                self._rect(self.window.state_lbl).intersects(self._rect(logo)),
                "long pill text overlaps logo at 960")
        self.window._apply_pause(False)
        app.processEvents()

    def test_logo_still_centred_and_clear_of_header_buttons(self):
        central = self.window.centralWidget()
        logo = self.window.header_logo
        for width in (1024, 1280, 1920):
            with self.subTest(width=width):
                self._set_width(width)
                if not logo.isVisible():
                    continue
                logo_rect = self._rect(logo)
                buttons = {
                    "pause": self._rect(self.window.pause_btn),
                    "pause_now": self._rect(self.window.btn_pause_now),
                    "watching": self._rect(self.window.watch_btn),
                    "pill": self._rect(self.window.state_lbl),
                    "scan_now": self._rect(self.window.btn_scan_now),
                    "more": self._rect(self.window.more_btn),
                    "settings": self._rect(self.window.btn_settings_),
                }
                self.assertLessEqual(
                    abs(logo_rect.center().x() - central.width() / 2), 2,
                    f"logo centre x {logo_rect.center().x()} != "
                    f"central width/2 {central.width() / 2}")
                for name, rect in buttons.items():
                    self.assertFalse(
                        logo_rect.intersects(rect),
                        f"logo {logo_rect} overlaps {name} {rect}")

    def test_pill_state_updates_still_work(self):
        self.window._apply_pause(True)
        app.processEvents()
        self.assertEqual(self.window.state_lbl.text(), "Paused")
        self.assertEqual(self.window.state_lbl.objectName(), "pillWarn")
        self.window._apply_pause(False)
        app.processEvents()
        self.assertEqual(self.window.state_lbl.text(), "Active")
        self.assertEqual(self.window.state_lbl.objectName(), "pillOk")

    def test_left_buttons_keep_their_positions(self):
        self._set_width(1280)
        pause = self._rect(self.window.pause_btn)
        pause_now = self._rect(self.window.btn_pause_now)
        watching = self._rect(self.window.watch_btn)
        self.assertEqual(pause.left(), 16,
                         f"Pause left edge {pause.left()} != content margin 16")
        self.assertLess(pause.left(), pause_now.left(),
                        f"Pause {pause} is not left of Pause now {pause_now}")
        self.assertLess(pause_now.left(), watching.left(),
                        f"Pause now {pause_now} is not left of Watching {watching}")


if __name__ == "__main__":
    unittest.main()
