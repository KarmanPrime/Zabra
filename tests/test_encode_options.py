#!/usr/bin/env python3
"""Unit tests for encode-option -> HandBrakeCLI argument mapping."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra as mc
import hb_backend as hb

EXPECTED_LP = {"low": 3, "medium": 6, "high": 9, "max": 12}


class DefaultsAndFallbackTests(unittest.TestCase):
    def _load(self, values):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            path.write_text(json.dumps(values), encoding="utf-8")
            return mc.load_config(path)

    def test_fresh_config_has_all_defaults(self):
        cfg = self._load({})
        for key, value in hb.ENCODE_OPTION_DEFAULTS.items():
            self.assertEqual(cfg[key], value, key)

    def test_old_config_without_keys_loads_defaults(self):
        old = dict(mc.DEFAULT_CONFIG)
        for key in hb.ENCODE_OPTION_DEFAULTS:
            old.pop(key, None)
        cfg = self._load(old)
        for key, value in hb.ENCODE_OPTION_DEFAULTS.items():
            self.assertEqual(cfg[key], value, key)

    def test_invalid_values_fall_back(self):
        bad = {
            "max_resolution": "1440", "quality": "ultra", "speed_preset": "slow",
            "audio_mode": "flac", "audio_bitrate": 999, "subtitle_mode": "burn",
            "container": "avi", "deinterlace": "maybe",
        }
        cfg = self._load(bad)
        for key, value in hb.ENCODE_OPTION_DEFAULTS.items():
            self.assertEqual(cfg[key], value, key)
        self.assertEqual(cfg["audio_languages"], "all")
        self.assertEqual(cfg["subtitle_languages"], [])

    def test_unknown_keys_are_ignored(self):
        cfg = self._load({"unknown_option": "whatever", "quality": "higher"})
        self.assertEqual(cfg["quality"], "higher")
        self.assertNotIn("unknown_option", hb.normalize_encode_options(cfg))

    def test_factory_config_defaults(self):
        cfg = json.loads((ROOT / "config.default.json").read_text(encoding="utf-8"))
        for key, value in hb.ENCODE_OPTION_DEFAULTS.items():
            self.assertEqual(cfg[key], value, key)
        self.assertNotIn("VideoOptionExtra",
                         (ROOT / "presets" / "zabra-standard.json").read_text(
                             encoding="utf-8"))


class OptionMappingTests(unittest.TestCase):
    def args(self, **overrides):
        cfg = dict(mc.DEFAULT_CONFIG)
        cfg.update(overrides)
        return hb.encode_options_args(cfg)

    def test_resolution_mapping_and_no_upscale(self):
        self.assertNotIn("--maxWidth", self.args(max_resolution="source"))
        self.assertNotIn("--maxHeight", self.args(max_resolution="source"))
        for value, dims in (("2160", ("3840", "2160")),
                            ("1080", ("1920", "1080")),
                            ("720", ("1280", "720"))):
            with self.subTest(value=value):
                args = self.args(max_resolution=value)
                self.assertEqual(args[args.index("--maxWidth") + 1], dims[0])
                self.assertEqual(args[args.index("--maxHeight") + 1], dims[1])

    def test_quality_rf_values(self):
        for value, rf in (("smaller", "34"), ("balanced", "30"),
                          ("higher", "26")):
            args = self.args(quality=value)
            self.assertEqual(args[args.index("--quality") + 1], rf)

    def test_speed_preset_values(self):
        for value, preset in (("faster", "8"), ("balanced", "6"),
                              ("smaller", "4")):
            args = self.args(speed_preset=value)
            self.assertEqual(args[args.index("--encoder-preset") + 1], preset)

    def test_audio_modes(self):
        original = self.args(audio_mode="original")
        self.assertEqual(original[original.index("--aencoder") + 1], "copy")
        self.assertIn("--audio-fallback", original)
        self.assertIn("ac3", original[original.index("--audio-copy-mask") + 1])
        stereo = self.args(audio_mode="stereo_aac", audio_bitrate=256)
        self.assertEqual(stereo[stereo.index("--aencoder") + 1], "av_aac")
        self.assertEqual(stereo[stereo.index("--ab") + 1], "256")
        self.assertEqual(stereo[stereo.index("--mixdown") + 1], "stereo")
        for bitrate in (128, 160, 192, 256):
            args = self.args(audio_mode="stereo_aac", audio_bitrate=bitrate)
            self.assertEqual(args[args.index("--ab") + 1], str(bitrate))

    def test_audio_language_filters(self):
        args = self.args(audio_languages=["eng", "por"])
        self.assertEqual(args[args.index("--audio-lang-list") + 1], "eng,por")
        self.assertNotIn("--audio-lang-list", self.args(audio_languages="all"))
        self.assertNotIn("--audio-lang-list", self.args(audio_languages="english"))
        self.assertEqual(hb.normalize_encode_options(
            {"audio_languages": "SPA, ENG, nonsense"})["audio_languages"],
            ["eng", "spa"])

    def test_subtitle_modes_and_language_filter(self):
        self.assertEqual(self.args(subtitle_mode="none")[
            self.args(subtitle_mode="none").index("--subtitle") + 1], "none")
        self.assertIn("--all-subtitles", self.args(subtitle_mode="all"))
        forced = self.args(subtitle_mode="forced_only")
        self.assertIn("--subtitle-forced", forced)
        self.assertNotIn("--subtitle-burned", forced)
        langs = self.args(subtitle_mode="languages",
                          subtitle_languages=["por", "spa"])
        self.assertEqual(langs[langs.index("--subtitle-lang-list") + 1],
                         "por,spa")
        self.assertNotIn("--subtitle-lang-list",
                         self.args(subtitle_mode="all",
                                   subtitle_languages=["eng"]))
        self.assertEqual(hb.normalize_encode_options(
            {"subtitle_languages": ["ENG", "xx", "por"]})["subtitle_languages"],
            ["eng", "por"])

    def test_container_deinterlace_and_always_on(self):
        mp4 = self.args(container="mp4", deinterlace="off")
        self.assertEqual(mp4[mp4.index("-f") + 1], "av_mp4")
        self.assertIn("--no-multi-pass", mp4)
        self.assertNotIn("--multi-pass", mp4)
        self.assertIn("--no-decomb", mp4)
        self.assertIn("--no-deinterlace", mp4)
        for flag in ("--markers", "--keep-metadata", "--hdr-dynamic-metadata"):
            self.assertIn(flag, mp4)
        mkv = self.args()
        self.assertEqual(mkv[mkv.index("-f") + 1], "av_mkv")
        self.assertIn("--no-multi-pass", mkv)
        self.assertIn("--decomb", mkv)

    def test_extension_and_summary(self):
        self.assertEqual(hb.output_extension({}), ".mkv")
        self.assertEqual(hb.output_extension({"container": "mp4"}), ".mp4")
        text = hb.encode_options_summary({})
        self.assertIn("Source resolution", text)
        self.assertIn("Balanced quality", text)
        self.assertIn("Original audio", text)
        self.assertIn("All subtitles", text)
        custom = hb.encode_options_summary({"max_resolution": "1080",
                                            "subtitle_languages": ["eng", "por"],
                                            "subtitle_mode": "languages"})
        self.assertIn("1080p max", custom)
        self.assertIn("eng,por", custom)

    def test_all_args_are_strings(self):
        for value in hb.ENCODE_OPTION_CHOICES["quality"]:
            self.assertTrue(all(isinstance(a, str) for a in self.args(quality=value)))


class CombinedCommandTests(unittest.TestCase):
    def test_every_cpu_level_with_sdr_and_hdr(self):
        cfg = dict(mc.DEFAULT_CONFIG)
        with patch.object(hb.os, "cpu_count", return_value=12):
            for level in hb.CPU_LEVELS:
                cfg["cpu_usage"] = level
                profile = hb.cpu_profile(level)
                options = hb.encode_options_args(cfg)
                for label, info, has_matrix in (
                        ("sdr", {"primary": 1, "transfer": 1, "matrix": 1}, True),
                        ("hdr", {"primary": 9, "transfer": 16, "matrix": 9}, False)):
                    cmd = hb.build_command("cli.exe", "in.mkv", "out.mkv", cfg,
                                           profile, hb.color_encopts(info), options)
                    self.assertEqual(cmd.count("--encopts"), 1)
                    expected = f"lp={EXPECTED_LP[level]}"
                    if has_matrix:
                        expected += ":matrix-coefficients=1"
                    self.assertEqual(cmd[cmd.index("--encopts") + 1], expected)
                    self.assertIn("--quality", cmd)
                    self.assertIn("--all-subtitles", cmd)


class SourceAwareMappingTests(unittest.TestCase):
    def args(self, cfg=None, source=None):
        base = dict(mc.DEFAULT_CONFIG)
        base.update(cfg or {})
        return hb.encode_options_args(base, source)

    def test_factory_preset_never_caps_source(self):
        data = json.loads((ROOT / "presets" / "zabra-standard.json").read_text(
            encoding="utf-8"))
        preset = data["PresetList"][0]
        for key in ("PictureWidth", "PictureHeight", "PictureDARWidth"):
            self.assertEqual(preset[key], 0, key)
        self.assertFalse(preset["PictureAllowUpscaling"])
        with tempfile.TemporaryDirectory() as td:
            cfg = {"preset_file": str(Path(td) / "legacy-preset.json"),
                   "preset_name": "Legacy preset"}
            self.assertTrue(hb.preset_path(cfg).is_file())
            self.assertTrue(str(hb.preset_path(cfg)).endswith("zabra-standard.json"))
            self.assertTrue(hb.preset_exists(cfg))

    def test_old_preset_keys_are_ignored_by_load_config(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            path.write_text(json.dumps({"preset_file": "no.json",
                                        "preset_name": "Legacy preset"}),
                            encoding="utf-8")
            cfg = mc.load_config(path)
        self.assertNotIn("preset_file", cfg)
        self.assertNotIn("preset_name", cfg)
        self.assertTrue(hb.preset_exists(cfg))

    def test_source_resolution_has_no_size_flags(self):
        args = self.args({"max_resolution": "source"})
        self.assertNotIn("--maxWidth", args)
        self.assertNotIn("--maxHeight", args)
        self.assertNotIn("two_pass", hb.ENCODE_OPTION_DEFAULTS)

    def test_forced_only_uses_foreign_scan_not_all_subtitles(self):
        args = self.args({"subtitle_mode": "forced_only"})
        self.assertIn("--subtitle", args)
        self.assertEqual(args[args.index("--subtitle") + 1], "scan")
        self.assertIn("--subtitle-forced", args)
        self.assertNotIn("--all-subtitles", args)
        self.assertNotIn("--subtitle-burned", args)

    def test_forced_only_uses_explicit_indexes_when_scanned(self):
        source = {"subtitles": [
            {"track": 1, "language": "eng", "format": "text", "forced": False},
            {"track": 2, "language": "por", "format": "text", "forced": False},
            {"track": 3, "language": "eng", "format": "text", "forced": True}]}
        args = self.args({"subtitle_mode": "forced_only"}, source)
        self.assertEqual(args[args.index("-s") + 1], "3")
        self.assertIn("--subtitle-forced", args)
        self.assertNotIn("--all-subtitles", args)

    def test_unmatched_audio_language_keeps_first_track(self):
        source = {"audio": [{"track": 1, "language": "eng", "codec": "aac"},
                            {"track": 2, "language": "por", "codec": "flac"}]}
        no_match = self.args({"audio_languages": ["zzz"]}, source)
        self.assertEqual(no_match[no_match.index("-a") + 1], "1")
        self.assertNotIn("--all-audio", no_match)
        matched = self.args({"audio_languages": ["por"]}, source)
        self.assertEqual(matched[matched.index("-a") + 1], "2")
        fallback = self.args({"audio_languages": ["zzz"]})
        self.assertIn("--first-audio", fallback)
        self.assertNotIn("--all-audio", fallback)

    def test_subtitle_languages_use_explicit_indexes(self):
        source = {"subtitles": [
            {"track": 1, "language": "eng", "format": "text", "forced": False},
            {"track": 2, "language": "por", "format": "text", "forced": False}]}
        args = self.args({"subtitle_mode": "languages",
                          "subtitle_languages": ["por"]}, source)
        self.assertEqual(args[args.index("-s") + 1], "2")
        self.assertNotIn("--all-subtitles", args)

    def test_mp4_audio_mask_and_subtitle_filter(self):
        source = {"subtitles": [
            {"track": 1, "language": "eng", "format": "text", "forced": False},
            {"track": 2, "language": "por", "format": "pgs", "forced": False}]}
        mp4 = self.args({"container": "mp4"}, source)
        mask = mp4[mp4.index("--audio-copy-mask") + 1]
        self.assertEqual(set(mask.split(",")), {"aac", "ac3", "eac3", "mp3"})
        self.assertNotIn("flac", mask)
        self.assertEqual(mp4[mp4.index("-s") + 1], "1")  # PGS dropped
        mkv = self.args({"container": "mkv"}, source)
        self.assertEqual(mkv[mkv.index("-s") + 1], "1,2")  # both tracks kept
        self.assertIn("flac", mkv[mkv.index("--audio-copy-mask") + 1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
