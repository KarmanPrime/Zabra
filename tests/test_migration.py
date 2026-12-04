#!/usr/bin/env python3
"""Migration checks: legacy settings, preset filename and autostart shortcut."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra
import platform_ops


class MigrationTests(unittest.TestCase):
    def test_appdata_copy_is_once_and_non_destructive(self):
        with tempfile.TemporaryDirectory() as td:
            appdata = Path(td)
            old = appdata / "MovieCanon"
            (old / "logs").mkdir(parents=True)
            (old / "config.json").write_text('{"cpu_usage": "high"}',
                                             encoding="utf-8")
            (old / "state.json").write_text("{}", encoding="utf-8")
            (old / "logs" / "pipeline.log").write_text("old log",
                                                       encoding="utf-8")
            with patch.dict(os.environ, {"APPDATA": str(appdata)}):
                self.assertTrue(zabra.migrate_legacy_appdata())
                new = appdata / "Zabra"
                self.assertEqual(
                    (new / "config.json").read_text(encoding="utf-8"),
                    '{"cpu_usage": "high"}')
                self.assertTrue((new / "state.json").is_file())
                self.assertTrue((new / "logs" / "pipeline.log").is_file())
                self.assertTrue((old / "config.json").is_file())
                self.assertFalse(zabra.migrate_legacy_appdata())
                (new / "config.json").write_text("MINE", encoding="utf-8")
                self.assertFalse(zabra.migrate_legacy_appdata())
                self.assertEqual(
                    (new / "config.json").read_text(encoding="utf-8"), "MINE")

    def test_legacy_preset_filename_still_loads(self):
        self.assertEqual(zabra.map_legacy_preset_value(
            "moviecanon-standard.json"), "zabra-standard.json")
        self.assertEqual(zabra.map_legacy_preset_value(
            "C:\\presets\\moviecanon-standard.json"),
            "C:\\presets\\zabra-standard.json")
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg_path.write_text(
                '{"preset_file": "moviecanon-standard.json", '
                '"note": "uses moviecanon-standard.json"}', encoding="utf-8")
            cfg = zabra.load_config(cfg_path)
            self.assertNotIn("preset_file", cfg)
            self.assertEqual(cfg["note"], "uses zabra-standard.json")

    def test_legacy_autostart_is_replaced(self):
        with tempfile.TemporaryDirectory() as td:
            legacy = Path(td) / "MovieCanon.lnk"
            legacy.write_text("old shortcut", encoding="utf-8")
            calls = []

            def remove(link):
                calls.append("remove")
                return True

            def install():
                calls.append("install")
                return True, "ok"

            with patch.object(platform_ops, "IS_WIN", True), \
                    patch.object(platform_ops, "LEGACY_STARTUP_LINK", legacy), \
                    patch.object(platform_ops, "_remove_legacy_link", remove), \
                    patch.object(platform_ops, "install_autostart", install):
                self.assertTrue(platform_ops.migrate_legacy_autostart())
            self.assertEqual(calls, ["install", "remove"])


if __name__ == "__main__":
    unittest.main()
