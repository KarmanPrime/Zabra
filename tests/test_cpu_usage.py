#!/usr/bin/env python3
"""Sandbox unit tests for the CPU-usage slider mapping.

Run: python -m pytest tests/test_cpu_usage.py
Never touches a real media library; encode tests use the fake CLI stub.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra as mc
import hb_backend as hb

SB = ROOT / "test_sandbox"
CFG_PATH = SB / "config.test.json"
STUB = SB / "stub_dist" / "fake_cli" / "fake_cli.exe"
CLIP = SB / "Regress.2024.mkv"

# lp = round-half-up(cores * fraction), clamped to [1, cores].
EXPECTED_LP = {
    4:  {"low": 1, "medium": 2, "high": 3,  "max": 4},
    6:  {"low": 2, "medium": 3, "high": 5,  "max": 6},
    12: {"low": 3, "medium": 6, "high": 9,  "max": 12},
    16: {"low": 4, "medium": 8, "high": 12, "max": 16},
}
ENV_KEYS = ("FAKE_CLI_ARGV_FILE", "FAKE_CLI_FIXTURE", "FAKE_CLI_DELAY",
            "FAKE_CLI_FAIL_EXIT", "FAKE_CLI_HOLD")


class CpuProfileTests(unittest.TestCase):
    def test_level_scales_to_logical_cores(self):
        for cores, expected in EXPECTED_LP.items():
            for level in hb.CPU_LEVELS:
                with self.subTest(cores=cores, level=level):
                    p = hb.cpu_profile(level, cores=cores)
                    self.assertEqual(p["lp"], expected[level])
                    self.assertGreaterEqual(p["lp"], 1)
                    self.assertLessEqual(p["lp"], cores)
                    self.assertEqual(p["cores"], cores)
                    self.assertEqual(p["encopts"], f"lp={expected[level]}")

    def test_uses_os_cpu_count_when_not_given(self):
        with patch.object(hb.os, "cpu_count", return_value=12):
            for level in hb.CPU_LEVELS:
                self.assertEqual(hb.cpu_profile(level)["lp"], EXPECTED_LP[12][level])
        with patch.object(hb.os, "cpu_count", return_value=None):
            self.assertEqual(hb.cpu_profile("low")["lp"], 1)

    def test_process_priority_per_level(self):
        for level in ("low", "medium"):
            p = hb.cpu_profile(level, cores=12)
            self.assertEqual(p["priority_name"], "below_normal")
        for level in ("high", "max"):
            p = hb.cpu_profile(level, cores=12)
            self.assertEqual(p["priority_name"], "normal")
        if hb.IS_WIN:
            self.assertEqual(hb.cpu_profile("low", 12)["priority"], 0x00004000)
            self.assertEqual(hb.cpu_profile("max", 12)["priority"], 0x00000020)
            self.assertNotEqual(
                hb.cpu_profile("low", 12)["creationflags"],
                hb.cpu_profile("max", 12)["creationflags"])
        else:
            self.assertEqual(hb.cpu_profile("low", 12)["creationflags"], 0)

    def test_invalid_or_missing_level_is_medium(self):
        for bad in ("turbo", "", None, 0, 5, "MEDIUM"):
            with self.subTest(bad=bad):
                self.assertEqual(hb.normalize_cpu_usage(bad), "medium")
                self.assertEqual(hb.cpu_profile(bad, 12)["lp"], 6)
        for good in hb.CPU_LEVELS:
            self.assertEqual(hb.normalize_cpu_usage(good), good)

    def test_each_level_builds_a_different_command(self):
        cfg = dict(mc.DEFAULT_CONFIG)
        commands = set()
        with patch.object(hb.os, "cpu_count", return_value=12):
            for level in hb.CPU_LEVELS:
                cfg["cpu_usage"] = level
                cmd = hb.build_command("HandBrakeCLI.exe", "src.mkv", "dst.mkv", cfg)
                self.assertEqual(
                    cmd[cmd.index("--encopts") + 1],
                    f"lp={EXPECTED_LP[12][level]}:matrix-coefficients=1")
                self.assertEqual(
                    hb.cpu_profile(level, cores=12)["encopts"],
                    f"lp={EXPECTED_LP[12][level]}")
                commands.add(tuple(cmd))
        self.assertEqual(len(commands), 4)


class ConfigFallbackTests(unittest.TestCase):
    def _load(self, values):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            path.write_text(json.dumps(values), encoding="utf-8")
            return mc.load_config(path)

    def test_new_install_defaults_to_medium(self):
        self.assertEqual(mc.DEFAULT_CONFIG["cpu_usage"], "medium")
        self.assertEqual(self._load({})["cpu_usage"], "medium")

    def test_old_config_without_key_loads_as_medium(self):
        old = dict(mc.DEFAULT_CONFIG)
        old.pop("cpu_usage")
        self.assertEqual(self._load(old)["cpu_usage"], "medium")

    def test_invalid_value_falls_back_to_medium(self):
        for bad in ("turbo", "", None, 3):
            with self.subTest(bad=bad):
                self.assertEqual(self._load({"cpu_usage": bad})["cpu_usage"], "medium")

    def test_valid_value_is_preserved(self):
        for level in hb.CPU_LEVELS:
            self.assertEqual(self._load({"cpu_usage": level})["cpu_usage"], level)


@unittest.skipUnless(
    (SB / "stub_dist" / "fake_cli" / "fake_cli.exe").exists()
    and (SB / "Regress.2024.mkv").exists(),
    "local fake-CLI sandbox fixtures not present")
class EncodeCommandTests(unittest.TestCase):
    """Real encode() calls through the stub: argv and full command log."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = mc.load_config(CFG_PATH)
        cls.paths = mc.Paths(CFG_PATH, cls.cfg)
        cls.work = SB / "cpu_work"
        cls.work.mkdir(exist_ok=True)

    def setUp(self):
        hb._CAPS_CACHE.clear()
        self._require_patch = patch.object(hb, "require_cli", return_value=str(STUB))
        self._require_patch.start()
        self.argv_file = self.work / ("argv_" + self._testMethodName + ".jsonl")
        if self.argv_file.exists():
            self.argv_file.unlink()
        os.environ["FAKE_CLI_ARGV_FILE"] = str(self.argv_file)
        os.environ["FAKE_CLI_FIXTURE"] = str(SB / "fixtures" / "progress_text.log")
        os.environ["FAKE_CLI_DELAY"] = "0"
        for key in ("FAKE_CLI_FAIL_EXIT", "FAKE_CLI_HOLD"):
            os.environ.pop(key, None)

    def tearDown(self):
        self._require_patch.stop()
        for key in ENV_KEYS:
            os.environ.pop(key, None)

    def test_full_command_is_logged_and_differs_per_level(self):
        seen = set()
        with patch.object(hb.os, "cpu_count", return_value=12):
            for level in hb.CPU_LEVELS:
                with self.subTest(level=level):
                    cfg = dict(self.cfg)
                    cfg["cpu_usage"] = level
                    dst = self.work / (self._testMethodName + "_" + level + ".mkv")
                    if dst.exists():
                        dst.unlink()
                    ok, _, log = mc.encode(
                        CLIP, dst, self.paths, cfg, "CPU " + level)
                    self.assertTrue(ok)
                    argv = [a for a in json.loads(
                        self.argv_file.read_text(encoding="utf-8").splitlines()[-1])
                        if a != "--help"]
                    encopts = argv[argv.index("--encopts") + 1]
                    expected = f"lp={EXPECTED_LP[12][level]}:matrix-coefficients=1"
                    self.assertEqual(encopts, expected)
                    self.assertIn(expected, Path(log).read_text(encoding="utf-8"))
                    seen.add(encopts)
        self.assertEqual(len(seen), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
