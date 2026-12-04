#!/usr/bin/env python3
"""Tests: bundled-only HandBrakeCLI resolution and missing-encoder refusal."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra as mc
import hb_backend as hb

BUNDLED_CLI_MISSING = "bundled encoder binary not present (local build only)"
BUNDLED_CLI_PRESENT = bool(hb.bundled_cli())


class BundledCliTests(unittest.TestCase):
    @unittest.skipUnless(BUNDLED_CLI_PRESENT, BUNDLED_CLI_MISSING)
    def test_old_custom_path_in_config_is_ignored(self):
        bogus = r"C:\Somewhere Else\HandBrakeCLI.exe"
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg_path.write_text('{"handbrake_cli": "' + bogus + '"}',
                                encoding="utf-8")
            cfg = mc.load_config(cfg_path)
            self.assertNotIn("handbrake_cli", cfg)
            self.assertNotIn("handbrake_cli", mc.DEFAULT_CONFIG)
        cli = hb.bundled_cli()
        self.assertTrue(cli and Path(cli).is_file(), cli)
        self.assertNotEqual(cli, bogus)
        self.assertIn(Path(cli).name, hb.ENCODER_NAMES)

    def test_new_encoder_name_wins_and_old_name_is_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            app = base / "app"
            data = base / "app" / "_internal"
            onedir_new = data / "backend" / hb.ENCODER_EXE
            onedir_old = data / "backend" / hb.LEGACY_ENCODER_EXE
            dev_new = app / "tools" / hb.ENCODER_EXE
            dev_old = app / "tools" / hb.LEGACY_ENCODER_EXE
            outside = base / "PATH" / hb.LEGACY_ENCODER_EXE
            for p in (onedir_new, onedir_old, dev_new, dev_old, outside):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("fake", encoding="utf-8")
            with patch.object(hb, "APP_DIR", app), \
                 patch.object(hb, "DATA_DIR", data), \
                 patch.dict(os.environ, {"PATH": str(outside.parent)}):
                self.assertEqual(hb.bundled_cli(), str(onedir_new))
                onedir_new.unlink()
                self.assertEqual(hb.bundled_cli(), str(dev_new))
                dev_new.unlink()
                self.assertEqual(hb.bundled_cli(), str(onedir_old))
                onedir_old.unlink()
                self.assertEqual(hb.bundled_cli(), str(dev_old))
                dev_old.unlink()
                self.assertEqual(hb.bundled_cli(), "")

    @unittest.skipUnless(BUNDLED_CLI_PRESENT, BUNDLED_CLI_MISSING)
    def test_require_cli_accepts_bundled_1_11_2(self):
        real = hb.bundled_cli()
        self.assertTrue(real and Path(real).is_file())
        self.assertEqual(hb.require_cli(), real)
        self.assertEqual(hb.cli_version(real), hb.EXPECTED_CLI_VERSION)

    def test_missing_bundled_cli_refuses_with_clear_error(self):
        with patch.object(hb, "bundled_cli", return_value=""):
            with patch.object(hb.subprocess, "run") as run:
                with self.assertRaises(hb.EncodeRefused) as ctx:
                    hb.require_cli()
                run.assert_not_called()
        self.assertEqual(str(ctx.exception), hb.CLI_MISSING_ERROR)
        self.assertEqual(str(ctx.exception),
                         "Zabra's built-in encoder is missing or damaged. "
                         "Please reinstall Zabra.")

    def test_failed_version_check_refuses(self):
        with tempfile.TemporaryDirectory() as td:
            damaged = Path(td) / "HandBrakeCLI.exe"
            damaged.write_text("not a real binary", encoding="utf-8")
            for ver in ("", "HandBrake 0.0.0"):
                with self.subTest(version=ver):
                    with patch.object(hb, "bundled_cli", return_value=str(damaged)), \
                         patch.object(hb, "cli_version", return_value=ver):
                        with self.assertRaises(hb.EncodeRefused) as ctx:
                            hb.require_cli()
                        self.assertEqual(str(ctx.exception), hb.CLI_MISSING_ERROR)

    def test_encode_refuses_before_running_anything(self):
        paths = SimpleNamespace(handbrake_log_dir=Path(tempfile.gettempdir()))
        with patch.object(hb, "require_cli",
                          side_effect=hb.EncodeRefused(hb.CLI_MISSING_ERROR)):
            with patch.object(hb.subprocess, "Popen") as popen:
                with self.assertRaises(hb.EncodeRefused) as ctx:
                    hb.encode("src.mkv", "dst.mkv", paths, {}, "name")
                popen.assert_not_called()
        self.assertEqual(str(ctx.exception), hb.CLI_MISSING_ERROR)


if __name__ == "__main__":
    unittest.main(verbosity=2)
