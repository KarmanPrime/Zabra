#!/usr/bin/env python3
"""Branding checks: app-wide icon and bundled logo pixmaps (offscreen)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra  # noqa: E402
import pyside6_gui as gui  # noqa: E402
import wizard  # noqa: E402

app = QApplication.instance() or QApplication([])


class LogoTests(unittest.TestCase):
    def test_logo_pixmap_follows_device_pixel_ratio(self):
        class Api:
            def __init__(self):
                self.names = []

            def app_asset(self, name):
                self.names.append(name)
                return ROOT / name

        api = Api()
        screen = SimpleNamespace(devicePixelRatio=lambda: 2.0)
        with patch.object(gui.QGuiApplication, "primaryScreen",
                          return_value=screen):
            pix = gui.logo_pixmap(api, 80)
        self.assertEqual(pix.devicePixelRatio(), 2.0)
        self.assertEqual((pix.width(), pix.height()), (160, 160))
        self.assertEqual(api.names, ["assets/zabra-logo-256.png"])

        api1 = Api()
        screen = SimpleNamespace(devicePixelRatio=lambda: 1.0)
        with patch.object(gui.QGuiApplication, "primaryScreen",
                          return_value=screen):
            pix = gui.logo_pixmap(api1, 80)
        self.assertEqual(pix.devicePixelRatio(), 1.0)
        self.assertEqual((pix.width(), pix.height()), (80, 80))
        self.assertEqual(api1.names, ["assets/zabra-logo-128.png"])

    def test_assets_resolve_from_source(self):
        self.assertTrue(zabra.app_asset("icon.ico").is_file())
        self.assertTrue(
            zabra.app_asset("assets/zabra-logo-128.png").is_file())
        self.assertEqual(
            zabra.app_asset("assets/zabra-logo-1024.png").read_bytes()[:8],
            Path(ROOT / "icon_preview.png").read_bytes()[:8])

    def test_app_wide_window_icon(self):
        self.assertTrue(gui.set_app_icon(app, zabra))
        self.assertFalse(app.windowIcon().isNull())

    def test_logo_pixmap_loads_and_scales(self):
        pix = gui.logo_pixmap(zabra, 80)
        self.assertFalse(pix.isNull())
        self.assertEqual((pix.width(), pix.height()), (80, 80))

    def test_about_and_wizard_show_logo(self):
        about = gui.LicensesDialog(None, zabra)
        try:
            about_logo = [w for w in about.findChildren(QLabel)
                          if w.pixmap() is not None and not w.pixmap().isNull()]
            self.assertTrue(about_logo, "About dialog has no logo pixmap")
        finally:
            about.close()
            about.deleteLater()

        with tempfile.TemporaryDirectory() as td:
            wiz = wizard.ZabraWizard(Path(td) / "config.json", zabra)
            try:
                wiz_logo = [w for w in wiz.findChildren(QLabel)
                            if w.pixmap() is not None and not w.pixmap().isNull()]
                self.assertTrue(wiz_logo, "Wizard welcome has no logo pixmap")
            finally:
                wiz.close()
                wiz.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
