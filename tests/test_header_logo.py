#!/usr/bin/env python3
"""Header logo: centred, decorative, non-overlapping, offscreen render."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "2")  # exercise high-DPI logo path

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra  # noqa: E402
from pyside6_gui import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])
TEMP_DIR = Path(os.environ.get("TEMP") or tempfile.gettempdir())


class HeaderLogoTests(unittest.TestCase):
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

    def _set_width(self, width):
        self.window.resize(width, 780)
        app.processEvents()
        self.window._place_header_logo()
        app.processEvents()

    def test_logo_exists_and_is_centred(self):
        logo = self.window.header_logo
        self.assertIsNotNone(logo)
        self.assertEqual(logo.accessibleName(), "Zabra logo")
        self.assertFalse(logo.pixmap().isNull())
        for width in (1024, 1280, 1920):
            with self.subTest(width=width):
                self._set_width(width)
                self.assertTrue(logo.isVisible())
                centre = logo.geometry().center().x()
                target = self.window.centralWidget().width() / 2
                self.assertLessEqual(abs(centre - target), 2,
                                     f"logo centre {centre}, window {target}")

    def test_minimum_width_has_no_button_overlap(self):
        self.window.resize(self.window.minimumWidth(), 620)
        app.processEvents()
        self.window._place_header_logo()
        app.processEvents()
        logo = self.window.header_logo
        if logo.isVisible():
            rect = logo.geometry()
            for name in ("pause_btn", "btn_pause_now", "watch_btn",
                         "btn_scan_now", "more_btn", "btn_settings_"):
                button = getattr(self.window, name)
                self.assertFalse(
                    rect.intersects(button.geometry()),
                    f"logo overlaps {name}")

    def test_title_label_removed(self):
        app.processEvents()
        self.window.show()
        app.processEvents()

        central = self.window.centralWidget()
        labels = central.findChildren(QLabel)
        for lbl in labels:
            self.assertNotEqual(lbl.text(), "Zabra",
                                "a QLabel with text 'Zabra' remains in the central widget")
            self.assertNotEqual(lbl.objectName(), "title",
                                "a QLabel with objectName 'title' remains")

        self.assertTrue(hasattr(self.window, "state_lbl"))
        badge = self.window.state_lbl
        self.assertTrue(badge.isVisible())
        self.assertIn(badge.text(), ("Active", "Paused"))

        self._set_width(1024)
        central = self.window.centralWidget()
        badge_rect = QRect(badge.mapTo(central, QPoint(0, 0)), badge.size())
        scan_rect = QRect(self.window.btn_scan_now.mapTo(central, QPoint(0, 0)),
                          self.window.btn_scan_now.size())
        more_rect = QRect(self.window.more_btn.mapTo(central, QPoint(0, 0)),
                          self.window.more_btn.size())
        logo_rect = QRect(self.window.header_logo.mapTo(central, QPoint(0, 0)),
                          self.window.header_logo.size())
        self.assertLess(badge_rect.right(), scan_rect.left(),
                        f"badge {badge_rect} is not left of Scan now {scan_rect}")
        badge_gap = scan_rect.left() - badge_rect.right()
        scan_gap = more_rect.left() - scan_rect.right()
        self.assertLessEqual(
            abs(badge_gap - scan_gap), 1,
            f"badge-Scan gap {badge_gap} != Scan-More gap {scan_gap}")
        self.assertLessEqual(
            abs(badge_rect.center().y() - scan_rect.center().y()), 2,
            f"badge centre y {badge_rect.center().y()} != "
            f"Scan now centre y {scan_rect.center().y()}")
        self.assertGreater(badge_rect.left(), logo_rect.right(),
                           f"badge {badge_rect} is not right of logo {logo_rect}")

        self.assertEqual(self.window.windowTitle(), "Zabra")

    def test_logo_size_is_fifteen_percent_larger(self):
        self._set_width(1024)
        logo = self.window.header_logo
        self.assertTrue(logo.isVisible())
        self.assertEqual(logo.width(), 69)
        self.assertEqual(logo.height(), 69)
        pix = logo.pixmap()
        self.assertFalse(pix.isNull())
        dpr = pix.devicePixelRatio() or 1.0
        self.assertEqual(round(pix.width() / dpr), 69)
        self.assertEqual(round(pix.height() / dpr), 69)

    def test_offscreen_render(self):
        self._set_width(1024)
        path = TEMP_DIR / "zabra_header_1024_dpr2.png"
        self.assertTrue(self.window.grab().save(str(path)))
        self.assertTrue(path.is_file())
        dpr = self.window.devicePixelRatioF()
        print("RENDER:", path, "dpr:", dpr)
        # Standalone this module sets QT_SCALE_FACTOR=2 before Qt starts, so
        # the high-DPI path is exercised. In a shared pytest process the
        # QApplication already exists, so only require a valid render.
        self.assertGreaterEqual(dpr, 1.0)


if __name__ == "__main__":
    unittest.main()
