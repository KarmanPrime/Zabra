#!/usr/bin/env python3
"""Sandbox tests for source-colour-aware --encopts.

Run: py -3 tests/test_color_tags.py
Only synthetic scan output and the local fake-CLI stub are used.
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra as mc
import hb_backend as hb

SB = ROOT / "test_sandbox"
CFG_PATH = SB / "config.test.json"
STUB = SB / "stub_dist" / "fake_cli" / "fake_cli.exe"
CLIP = SB / "Regress.2024.mkv"
EXPECTED_LP = {"low": 3, "medium": 6, "high": 9, "max": 12}


def scan_text(color, extra=None):
    """Minimal HandBrakeCLI 1.11.2 --scan --json stdout."""
    title = {"Color": color, "Container": "matroska,webm"}
    if extra:
        title.update(extra)
    return ('Version: {"VersionString": "1.11.2"}\n'
            'JSON Title Set: ' + json.dumps({"TitleList": [title]}) + '\n'
            '[00:00:01] scan: 1 previews, color profile: 1-1-1\n')


class ScanParsingTests(unittest.TestCase):
    def test_parses_sdr_colour_from_scan(self):
        info = hb.parse_scan_color(scan_text(
            {"Primary": 1, "Transfer": 1, "Matrix": 1, "BitDepth": 8}))
        self.assertEqual(info, {"primary": 1, "transfer": 1,
                                "matrix": 1, "hdr": False})

    def test_parses_hdr_scan_flags(self):
        info = hb.parse_scan_color(scan_text(
            {"Primary": 9, "Transfer": 16, "Matrix": 9}, {"Hdr10": True}))
        self.assertEqual(info["primary"], 9)
        self.assertEqual(info["transfer"], 16)
        self.assertTrue(info["hdr"])

    def test_malformed_or_missing_scan_is_empty(self):
        with self.assertLogs("zabra", level="WARNING"):
            self.assertEqual(hb.parse_scan_color("not a scan"), {})
            self.assertEqual(hb.parse_scan_color(
                "JSON Title Set: {broken"), {})


class ColorEncoptsTests(unittest.TestCase):
    def test_sdr_bt709_gets_tag_and_logs_path(self):
        with self.assertLogs("zabra", level="INFO") as cm:
            got = hb.color_encopts({"primary": 1, "transfer": 1, "matrix": 1})
        self.assertEqual(got, "matrix-coefficients=1")
        self.assertIn("SDR: tagging BT.709", "\n".join(cm.output))

    def test_hdr10_pq_bt2020_gets_no_tag(self):
        with self.assertLogs("zabra", level="INFO") as cm:
            got = hb.color_encopts({"primary": 9, "transfer": 16,
                                    "matrix": 9, "hdr": False})
        self.assertEqual(got, "")
        self.assertIn("HDR/BT.2020: passing source colour through",
                      "\n".join(cm.output))

    def test_hlg_gets_no_tag(self):
        self.assertEqual(hb.color_encopts(
            {"primary": 9, "transfer": 18, "matrix": 9}), "")

    def test_bt2020_primaries_alone_gets_no_tag(self):
        self.assertEqual(hb.color_encopts(
            {"primary": 9, "transfer": 1, "matrix": 1}), "")

    def test_explicit_hdr_flag_gets_no_tag(self):
        self.assertEqual(hb.color_encopts({"hdr": True}), "")

    def test_string_codes_are_understood(self):
        self.assertEqual(hb.color_encopts(
            {"primary": "bt2020", "transfer": "pq", "matrix": "9"}), "")
        self.assertEqual(hb.color_encopts(
            {"primary": "1", "transfer": "1", "matrix": "1"}),
            "matrix-coefficients=1")

    def test_unknown_or_untagged_source_uses_sdr_fallback(self):
        for info in ({}, {"primary": None, "transfer": None, "matrix": None},
                     {"primary": 6, "transfer": 1, "matrix": 6}, None):
            with self.subTest(info=info):
                self.assertEqual(hb.color_encopts(info),
                                 "matrix-coefficients=1")


class ScanFailureTests(unittest.TestCase):
    def test_scan_command_is_hidden_and_parses_output(self):
        result = Mock(returncode=0, stdout=scan_text(
            {"Primary": 1, "Transfer": 1, "Matrix": 1}))
        with patch.object(hb.subprocess, "run", return_value=result) as run:
            info = hb.scan_source_color("cli.exe", "movie.mkv")
        self.assertEqual(info["transfer"], 1)
        args, kw = run.call_args
        self.assertEqual(args[0], ["cli.exe", "--scan", "--json",
                                   "-i", "movie.mkv"])
        self.assertEqual(kw["creationflags"], hb.CREATE_NO_WINDOW)

    def test_scan_failure_returns_empty_and_warns(self):
        with patch.object(hb.subprocess, "run", side_effect=OSError("boom")):
            with self.assertLogs("zabra", level="WARNING") as cm:
                self.assertEqual(hb.scan_source_color("cli.exe", "movie.mkv"), {})
        self.assertIn("source scan failed", "\n".join(cm.output))
        self.assertEqual(hb.color_encopts({}), "matrix-coefficients=1")

    def test_nonzero_scan_exit_falls_back(self):
        with patch.object(hb.subprocess, "run",
                          return_value=Mock(returncode=3, stdout="")):
            with self.assertLogs("zabra", level="WARNING"):
                self.assertEqual(hb.scan_source_color("cli.exe", "movie.mkv"), {})

    def test_encode_never_fails_because_of_scan(self):
        """A broken scan leaves the SDR command intact with all 4 lp values."""
        cfg = dict(mc.DEFAULT_CONFIG)
        with patch.object(hb.os, "cpu_count", return_value=12), \
                patch.object(hb, "scan_source_color", side_effect=OSError("x")):
            for level in hb.CPU_LEVELS:
                cfg["cpu_usage"] = level
                cmd = hb.build_command("cli.exe", "src.mkv",
                                       "dst.mkv", cfg)
                encopts = cmd[cmd.index("--encopts") + 1]
                self.assertEqual(encopts,
                                 f"lp={EXPECTED_LP[level]}:matrix-coefficients=1")


class CommandCompositionTests(unittest.TestCase):
    def test_sdr_and_hdr_commands_for_every_cpu_level(self):
        cfg = dict(mc.DEFAULT_CONFIG)
        with patch.object(hb.os, "cpu_count", return_value=12):
            for level in hb.CPU_LEVELS:
                cfg["cpu_usage"] = level
                sdr = hb.build_command(
                    "cli.exe", "src.mkv", "dst.mkv", cfg,
                    color_extra=hb.color_encopts(
                        {"primary": 1, "transfer": 1, "matrix": 1}))
                hdr = hb.build_command(
                    "cli.exe", "src.mkv", "dst.mkv", cfg,
                    color_extra=hb.color_encopts(
                        {"primary": 9, "transfer": 16, "matrix": 9}))
                self.assertIn(f"lp={EXPECTED_LP[level]}:matrix-coefficients=1", sdr)
                self.assertEqual(hdr[hdr.index("--encopts") + 1],
                                 f"lp={EXPECTED_LP[level]}")
                self.assertIn(f"lp={EXPECTED_LP[level]}", hdr)
                self.assertNotIn("matrix-coefficients", " ".join(hdr))

    def test_cpu_profile_has_no_colour_tag(self):
        for level in hb.CPU_LEVELS:
            self.assertEqual(hb.cpu_profile(level, cores=12)["encopts"],
                             f"lp={EXPECTED_LP[level]}")


@unittest.skipUnless(STUB.exists() and CLIP.exists(),
                     "local fake-CLI sandbox fixtures not present")
class EncodeIntegrationTests(unittest.TestCase):
    """Full encode() through the stub: scan result drives the real argv."""

    def setUp(self):
        hb._CAPS_CACHE.clear()
        self._require_patch = patch.object(hb, "require_cli", return_value=str(STUB))
        self._require_patch.start()
        self.cfg = mc.load_config(CFG_PATH)
        self.paths = mc.Paths(CFG_PATH, self.cfg)
        self.work = SB / "color_work"
        self.work.mkdir(exist_ok=True)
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
        for key in ("FAKE_CLI_ARGV_FILE", "FAKE_CLI_FIXTURE", "FAKE_CLI_DELAY",
                    "FAKE_CLI_FAIL_EXIT", "FAKE_CLI_HOLD"):
            os.environ.pop(key, None)

    def _encode_with(self, level, info):
        cfg = dict(self.cfg)
        cfg["cpu_usage"] = level
        dst = self.work / (self._testMethodName + "_" + level + ".mkv")
        if dst.exists():
            dst.unlink()
        source = {"color": info, "audio": [], "subtitles": [], "ok": True}
        with patch.object(hb, "scan_source", return_value=source):
            ok, _tail, log = mc.encode(
                CLIP, dst, self.paths, cfg, "Color " + level)
        self.assertTrue(ok)
        argv = [a for a in json.loads(
            self.argv_file.read_text(encoding="utf-8").splitlines()[-1])
            if a != "--help"]
        text = Path(log).read_text(encoding="utf-8")
        section = text.split("\n===== ")[-1]  # only this encode's appended block
        lines = section.splitlines()
        log_cmd = lines[1] if len(lines) > 1 and "=====" in lines[0] else lines[0]
        return argv[argv.index("--encopts") + 1], log_cmd

    def test_hdr_encode_keeps_lp_and_drops_matrix(self):
        with patch.object(hb.os, "cpu_count", return_value=12):
            for level in hb.CPU_LEVELS:
                with self.subTest(level=level):
                    encopts, log = self._encode_with(
                        level, {"primary": 9, "transfer": 16,
                                "matrix": 9, "hdr": False})
                    self.assertEqual(encopts, f"lp={EXPECTED_LP[level]}")
                    self.assertIn(f"--encopts lp={EXPECTED_LP[level]}", log)
                    self.assertNotIn("matrix-coefficients", log)

    def test_sdr_encode_keeps_bt709_tag(self):
        with patch.object(hb.os, "cpu_count", return_value=12):
            encopts, log = self._encode_with(
                "medium", {"primary": 1, "transfer": 1, "matrix": 1})
            self.assertEqual(encopts, "lp=6:matrix-coefficients=1")
            self.assertIn("--encopts lp=6:matrix-coefficients=1", log)


if __name__ == "__main__":
    unittest.main(verbosity=2)
