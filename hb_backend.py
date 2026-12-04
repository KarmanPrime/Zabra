#!/usr/bin/env python3
"""HandBrake backend boundary for Zabra (product plan Task 1.3).

Owns CLI discovery, pinned-preset validation, the encode subprocess lifecycle,
progress parsing, and termination of the owned child — plus the shared basics
the backend needs (APP_DIR, time/json helpers, filename sanitizing).

Standard library only. Must NOT import zabra (no circular imports):
paths/cfg/log are injected or shared by name. zabra.py re-exports every
public name here so existing call sites (pipeline, GUI, selftest) keep working.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------- basics
if getattr(sys, "frozen", False):
    # PyInstaller exe: app dir is the exe's folder, not the temp extraction dir
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

if getattr(sys, "frozen", False):
    # PyInstaller 6 onedir: bundled datas live in <exe folder>/_internal
    # (sys._MEIPASS); onefile: the temp extraction dir. Source mode: APP_DIR.
    DATA_DIR = Path(getattr(sys, "_MEIPASS", str(APP_DIR)))
else:
    DATA_DIR = APP_DIR

IS_WIN = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0


def app_asset(relative):
    """Resolve a bundled asset in source, onedir or onefile layouts."""
    rel = Path(relative)
    for base in (DATA_DIR, APP_DIR):
        candidate = base / rel
        if candidate.is_file():
            return candidate
    return DATA_DIR / rel

PRESET_NAME = "Zabra Standard"
EXPECTED_CLI_VERSION = "HandBrake 1.11.2"
ENCODER_EXE = "ZabraEncoder.exe"
LEGACY_ENCODER_EXE = "HandBrakeCLI.exe"
ENCODER_NAMES = (ENCODER_EXE, LEGACY_ENCODER_EXE, "HandBrakeCLI")
ENCODER_FILE_DESCRIPTION = "Zabra Encoder"
CLI_MISSING_ERROR = (
    "Zabra's built-in encoder is missing or damaged. "
    "Please reinstall Zabra.")
_PRESET_FILE = "zabra-standard.json"
DEFAULT_PRESET = DATA_DIR / "presets" / _PRESET_FILE
PINNED_PRESET = DEFAULT_PRESET  # compat alias (historical name)

log = logging.getLogger("zabra")

# ---------------------------------------------------------------- CPU usage
# ONE mapping from a user-facing level to encoder + process settings.
# Everything that needs "how much CPU" asks cpu_profile(); the GUI only stores
# the level string, never encoder numbers.
CPU_LEVELS = ("low", "medium", "high", "max")
DEFAULT_CPU_USAGE = "medium"
_CPU_FRACTION = {"low": 0.25, "medium": 0.50, "high": 0.75, "max": 1.00}
_CPU_PRIORITY_NAME = {"low": "below_normal", "medium": "below_normal",
                      "high": "normal", "max": "normal"}
CPU_DESCRIPTIONS = {
    "low": "About a quarter of your CPU. PC stays responsive; slowest encodes.",
    "medium": "About half your CPU. Good balance of speed and a responsive PC.",
    "high": "About three quarters of your CPU. Faster; PC may slow down a bit.",
    "max": "All your CPU. Fastest encodes; other apps may feel slow.",
}
# BT.709 matrix tag: SVT-AV1 mis-tags 4:2:0 as identity (matrix 0), which is
# invalid for SDR sources. HDR/BT.2020 sources must NOT be tagged: their
# colour info has to pass through untouched. --encopts replaces the preset's
# VideoOptionExtra, so the tag is composed here, never in the factory preset.
_MATRIX_TAG = "matrix-coefficients=1"
_HDR_TRANSFER = {16, 18}  # SMPTE ST 2084 (PQ), ITU-R BT.2100 HLG
_BT2020 = 9               # ITU-R BT.2020 primaries / matrix
# Windows priority classes for subprocess creationflags (stdlib only).
_WIN_PRIORITY = {"below_normal": 0x00004000, "normal": 0x00000020}


def normalize_cpu_usage(level):
    """Invalid/missing levels load as the factory default (medium)."""
    return level if level in CPU_LEVELS else DEFAULT_CPU_USAGE


def cpu_profile(level, cores=None):
    """Return encopts + subprocess flags for one CPU level.

    SVT-AV1's ``lp`` (level of parallelism) is the knob HandBrakeCLI 1.11.2
    honours through --encopts; HandBrake's generic --threads does not govern
    SVT-AV1's frame-level parallelism.  Scaling lp from os.cpu_count() keeps
    each step meaningful on 4-core and 32-core machines alike.  lp is always
    >= 1 and never above the logical core count.
    """
    lvl = normalize_cpu_usage(level)
    try:
        n = int(cores) if cores is not None else int(os.cpu_count() or 1)
    except (TypeError, ValueError):
        n = int(os.cpu_count() or 1)
    n = max(1, n)
    lp = max(1, min(n, int(n * _CPU_FRACTION[lvl] + 0.5)))
    pname = _CPU_PRIORITY_NAME[lvl]
    priority = _WIN_PRIORITY[pname] if IS_WIN else 0
    return {
        "level": lvl,
        "label": lvl.capitalize(),
        "lp": lp,
        "cores": n,
        "encopts": f"lp={lp}",
        "priority_name": pname,
        "priority": priority,
        "creationflags": CREATE_NO_WINDOW | priority,
    }


def _color_value(value):
    """Normalise a scan colour field to an int code or lowercase string."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        text = value.strip().lower()
        try:
            return int(text)
        except ValueError:
            return text
    return None


def _find_color(node):
    """First colour dict in a parsed HandBrake scan (depth-first)."""
    if isinstance(node, dict):
        color = node.get("Color")
        if isinstance(color, dict) and any(
                key in color for key in ("Matrix", "Primary", "Transfer")):
            return color
        for value in node.values():
            found = _find_color(value)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_color(value)
            if found is not None:
                return found
    return None


def _hdr_flag(node):
    """Detect explicit HDR/Dolby-Vision flags or strings in a parsed scan."""
    if isinstance(node, dict):
        for key, value in node.items():
            name = str(key).lower().replace("_", "").replace("-", "")
            if any(word in name for word in ("hdr", "hlg", "dolbyvision")) \
                    and value not in (None, False, 0, ""):
                return True
            if _hdr_flag(value):
                return True
    elif isinstance(node, list):
        for value in node:
            if _hdr_flag(value):
                return True
    elif isinstance(node, str):
        text = node.lower()
        if any(word in text for word in
               ("hdr10", "dolby vision", "hlg", "smpte2084", "pq10")):
            return True
    return False


def _scan_title_obj(text):
    """Read the `JSON Title Set:` object, ignoring leading/trailing CLI chatter."""
    marker = "JSON Title Set: "
    if marker not in (text or ""):
        log.warning("source scan: no JSON title set found")
        return {}
    payload = (text.split(marker, 1)[1]).lstrip()
    try:
        obj, _ = json.JSONDecoder().raw_decode(payload)
    except Exception as exc:
        log.warning("source scan: could not parse JSON (%s)", exc)
        return {}
    return obj if isinstance(obj, dict) else {}


def _color_from_obj(obj):
    if not obj:
        return {}
    color = _find_color(obj) or {}
    if not color:
        log.warning("source scan: no video colour information found")
    info = {key: _color_value(color.get(src_key))
            for key, src_key in (("primary", "Primary"),
                                 ("transfer", "Transfer"),
                                 ("matrix", "Matrix"))}
    info["hdr"] = _hdr_flag(obj)
    return info


def _tracks_from_obj(obj):
    titles = obj.get("TitleList") or []
    title = titles[0] if titles and isinstance(titles[0], dict) else {}
    audio = []
    for t in title.get("AudioList") or []:
        try:
            audio.append({"track": int(t.get("TrackNumber") or 0),
                          "language": str(t.get("LanguageCode") or "").lower(),
                          "codec": str(t.get("CodecName") or "").lower()})
        except (TypeError, ValueError):
            continue
    subs = []
    for t in title.get("SubtitleList") or []:
        try:
            subs.append({
                "track": int(t.get("TrackNumber") or 0),
                "language": str(t.get("LanguageCode") or "").lower(),
                "format": str(t.get("Format") or "").lower(),
                "forced": bool((t.get("Attributes") or {}).get("Forced")),
            })
        except (TypeError, ValueError):
            continue
    duration = title.get("Duration") or {}
    try:
        seconds = (int(duration.get("Hours") or 0) * 3600
                   + int(duration.get("Minutes") or 0) * 60
                   + int(duration.get("Seconds") or 0)
                   + float(duration.get("Ticks") or 0) / 10_000_000)
    except (TypeError, ValueError):
        seconds = 0.0
    video = 1 if str(title.get("VideoCodec") or "").strip() else 0
    return {"audio": audio, "subtitles": subs,
            "duration": float(seconds), "video": video}


def parse_scan_color(text):
    """Parse HandBrakeCLI --scan --json stdout into a small colour dict."""
    return _color_from_obj(_scan_title_obj(text))


def scan_source(cli, src, timeout=30):
    """One hidden --scan --json call: colour + audio/subtitle track info.

    Any failure returns empty parts; callers use SDR/first-track fallbacks.
    """
    cmd = [cli, "--scan", "--json", "-i", str(src)]
    empty = {"color": {}, "audio": [], "subtitles": [],
             "duration": 0.0, "video": 0, "ok": False}
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, creationflags=CREATE_NO_WINDOW)
        if r.returncode != 0:
            log.warning("source scan failed (rc=%s); using safe fallbacks", r.returncode)
            return empty
        obj = _scan_title_obj(r.stdout or "")
        if not obj:
            return empty
        result = {"color": _color_from_obj(obj), **_tracks_from_obj(obj), "ok": True}
        return result
    except Exception as exc:
        log.warning("source scan failed (%s); using safe fallbacks", exc)
        return empty


def scan_source_color(cli, src, timeout=30):
    """Compatibility wrapper: just the colour part of scan_source()."""
    return scan_source(cli, src, timeout)["color"]


def _is_hdr_or_bt2020(info):
    if not isinstance(info, dict):
        return False
    if info.get("hdr"):
        return True
    for key in ("transfer", "primary", "matrix"):
        value = _color_value(info.get(key))
        if isinstance(value, int):
            if key == "transfer" and value in _HDR_TRANSFER:
                return True
            if value == _BT2020:
                return True
        elif isinstance(value, str):
            text = value.lower()
            if key == "transfer" and any(
                    word in text for word in ("pq", "hlg", "2084")):
                return True
            if any(word in text for word in ("2020", "hdr")):
                return True
    return False


def color_encopts(source_info):
    """Tag BT.709 for SDR/unknown sources; pass HDR/BT.2020 colour through."""
    if _is_hdr_or_bt2020(source_info):
        log.info("HDR/BT.2020: passing source colour through")
        return ""
    log.info("SDR: tagging BT.709")
    return _MATRIX_TAG


# ------------------------------------------------------------ encode options
# User choices are CLI overrides on top of the (untouched) factory preset.
# ONE function maps config -> argv: encode_options_args(). Nothing else in the
# app builds HandBrake arguments; the GUI only stores these config keys.
ENCODE_OPTION_DEFAULTS = {
    "max_resolution": "source",
    "quality": "balanced",
    "speed_preset": "balanced",
    "audio_mode": "original",
    "audio_bitrate": 160,
    "audio_languages": "all",
    "subtitle_mode": "all",
    "subtitle_languages": [],
    "container": "mkv",
    "deinterlace": "auto",
}
ENCODE_OPTION_CHOICES = {
    "max_resolution": ("source", "2160", "1080", "720"),
    "quality": ("smaller", "balanced", "higher"),
    "speed_preset": ("faster", "balanced", "smaller"),
    "audio_mode": ("original", "stereo_aac"),
    "audio_bitrate": (128, 160, 192, 256),
    "subtitle_mode": ("none", "all", "languages", "forced_only"),
    "container": ("mkv", "mp4"),
    "deinterlace": ("auto", "off"),
}
ENCODE_OPTION_LABELS = {
    "max_resolution": {"source": "Source resolution", "2160": "2160p max",
                       "1080": "1080p max", "720": "720p max"},
    "quality": {"smaller": "Smaller", "balanced": "Balanced", "higher": "Higher"},
    "speed_preset": {"faster": "Faster", "balanced": "Balanced",
                     "smaller": "Smaller files"},
    "audio_mode": {"original": "Original audio", "stereo_aac": "Stereo AAC"},
    "subtitle_mode": {"none": "No subtitles", "all": "All subtitles",
                      "languages": "Selected languages",
                      "forced_only": "Forced only"},
    "container": {"mkv": "MKV", "mp4": "MP4"},
    "deinterlace": {"auto": "Auto (decomb)", "off": "Off"},
}
ENCODE_OPTION_DESCRIPTIONS = {
    "max_resolution": "Largest video size. Source keeps the original size; never upscales.",
    "quality": "Smaller saves space, Balanced is the default, Higher keeps more detail.",
    "speed_preset": "Faster encodes quickest; Smaller files compress harder. Independent of CPU usage.",
    "audio_mode": "Original copies source tracks where possible; Stereo AAC re-encodes one stereo track.",
    "audio_bitrate": "Bitrate for Stereo AAC. Higher is clearer but uses more space.",
    "audio_languages": "Comma-separated ISO 639-2 codes (e.g. eng, por). All tracks kept if blank.",
    "subtitle_mode": "Keep embedded subtitles as separate tracks; subtitles are never burned in.",
    "subtitle_languages": "Comma-separated ISO 639-2 codes used when Selected languages is chosen.",
    "container": "MP4 is friendlier to some players but may drop some subtitle/audio formats.",
    "deinterlace": "Auto removes interlacing from TV captures; Off leaves the picture untouched.",
}
_RESOLUTION_DIMS = {"2160": (3840, 2160), "1080": (1920, 1080),
                    "720": (1280, 720)}
_QUALITY_RF = {"smaller": 34, "balanced": 30, "higher": 26}
_SPEED_PRESET = {"faster": 8, "balanced": 6, "smaller": 4}
_AUDIO_COPY_MASK = ("aac,ac3,eac3,truehd,dts,dtshd,mp2,mp3,"
                    "opus,vorbis,flac,alac,pcm")
_MP4_AUDIO_COPY_MASK = "aac,ac3,eac3,mp3"  # widely playable in MP4
_MP4_SUB_FORMATS = ("text", "subrip", "utf", "ssa", "ass", "tx3g")


def _mp4_subtitle_ok(fmt):
    text = (fmt or "").lower()
    return any(word in text for word in _MP4_SUB_FORMATS) and not any(
        bad in text for bad in ("pgs", "vobsub", "dvd", "blu-ray", "picture"))


def _norm_languages(value, allow_all=False):
    """Normalise an ISO 639-2 language spec: 'all' or a list of 3-letter codes."""
    if allow_all and isinstance(value, str) and value.strip().lower() == "all":
        return "all"
    if isinstance(value, str):
        parts = re.split(r"[,;\s]+", value.strip().lower())
    elif isinstance(value, (list, tuple)):
        parts = [str(x).strip().lower() for x in value]
    else:
        parts = []
    codes = sorted({p for p in parts if re.fullmatch(r"[a-z]{3}", p)})
    if allow_all and not codes:
        return "all"
    return codes


def normalize_encode_options(cfg):
    """Validate every encode option; bad/missing values use factory defaults."""
    cfg = cfg or {}
    out = {}
    for key, default in ENCODE_OPTION_DEFAULTS.items():
        value = cfg.get(key, default)
        choices = ENCODE_OPTION_CHOICES.get(key)
        if choices:
            out[key] = value if value in choices else default
        elif key == "audio_languages":
            out[key] = _norm_languages(value, allow_all=True)
        elif key == "subtitle_languages":
            out[key] = _norm_languages(value)
        else:
            out[key] = value
    return out


def encode_options_args(cfg, source=None):
    """One mapping: config (+ optional scan info) -> CLI override args.

    Track selection needs the source scan for language filters, forced-only
    subtitles and MP4 subtitle safety. Without a scan the same config still
    maps to safe best-effort flags (used by pure unit tests).
    """
    o = normalize_encode_options(cfg)
    source = source or {}
    audio_tracks = source.get("audio") or []
    sub_tracks = source.get("subtitles") or []
    args = []
    if o["max_resolution"] in _RESOLUTION_DIMS:
        width, height = _RESOLUTION_DIMS[o["max_resolution"]]
        args += ["--maxWidth", str(width), "--maxHeight", str(height)]
    args += ["--quality", str(_QUALITY_RF[o["quality"]]),
             "--encoder-preset", str(_SPEED_PRESET[o["speed_preset"]])]
    mp4 = o["container"] == "mp4"
    if o["audio_mode"] == "original":
        copy_mask = _MP4_AUDIO_COPY_MASK if mp4 else _AUDIO_COPY_MASK
        args += ["--aencoder", "copy", "--audio-copy-mask", copy_mask,
                 "--audio-fallback", "av_aac"]
    else:
        args += ["--aencoder", "av_aac", "--ab", str(o["audio_bitrate"]),
                 "--mixdown", "stereo"]
    if o["audio_languages"] == "all":
        args.append("--all-audio")
    else:
        codes = set(o["audio_languages"])
        if audio_tracks:
            matches = [t for t in audio_tracks if t.get("language") in codes]
            chosen = matches or audio_tracks[:1]  # no match -> first track
            args += ["-a", ",".join(str(t["track"]) for t in chosen)]
        else:
            args += ["--audio-lang-list", ",".join(o["audio_languages"]),
                     "--first-audio"]
    mode = o["subtitle_mode"]
    if mode == "none":
        args += ["--subtitle", "none"]
    elif mode == "forced_only":
        forced = [t for t in sub_tracks if t.get("forced")]
        if forced:
            # Explicit indexes are more reliable than the foreign-audio scan
            # when the source flags its forced tracks (scan reported them).
            args += ["-s", ",".join(str(t["track"]) for t in forced),
                     "--subtitle-forced"]
        else:
            # Foreign-audio scan: no --all-subtitles, never burn in.
            args += ["--subtitle", "scan", "--subtitle-forced"]
    else:
        tracks = sub_tracks
        if mp4 and tracks:
            tracks = [t for t in tracks if _mp4_subtitle_ok(t.get("format"))]
        if mode == "languages":
            codes = set(o["subtitle_languages"])
            if tracks:
                tracks = [t for t in tracks if t.get("language") in codes]
            if tracks:
                args += ["-s", ",".join(str(t["track"]) for t in tracks)]
            elif o["subtitle_languages"]:
                args += ["--subtitle-lang-list",
                         ",".join(o["subtitle_languages"]), "--all-subtitles"]
            else:
                args += ["--subtitle", "none"]
        elif tracks:
            args += ["-s", ",".join(str(t["track"]) for t in tracks)]
        else:
            args.append("--all-subtitles")
    args += ["-f", "av_mp4" if mp4 else "av_mkv"]
    # SVT-AV1 constant-RF ignores multi-pass; never request a second pass.
    args.append("--no-multi-pass")
    args += (["--no-decomb", "--no-deinterlace"] if o["deinterlace"] == "off"
             else ["--decomb"])
    # Always on, never exposed in the UI.
    args += ["--markers", "--keep-metadata", "--hdr-dynamic-metadata", "all"]
    return args


def output_extension(cfg):
    """.mp4 only when the user chose the MP4 container; MKV otherwise."""
    return ".mp4" if normalize_encode_options(cfg)["container"] == "mp4" else ".mkv"


def encode_options_summary(cfg):
    """One-line Activity summary of the encode options."""
    o = normalize_encode_options(cfg)
    def label(key, value):
        return ENCODE_OPTION_LABELS[key].get(value, str(value))
    audio = label("audio_mode", o["audio_mode"])
    if o["audio_languages"] != "all":
        audio += " (" + ",".join(o["audio_languages"]) + ")"
    subs = label("subtitle_mode", o["subtitle_mode"])
    if o["subtitle_mode"] == "languages" and o["subtitle_languages"]:
        subs += " (" + ",".join(o["subtitle_languages"]) + ")"
    return (f"{label('max_resolution', o['max_resolution'])} · "
            f"{label('quality', o['quality'])} quality · {audio} · {subs}")


def build_command(cli, src, dst, cfg, profile=None, color_extra=None,
                  option_args=None):
    """Build the HandBrakeCLI argv for an encode (pure; fully unit-testable).

    ``color_extra`` comes from color_encopts(); option_args from
    encode_options_args(). Both are optional so older callers keep the SDR
    fallback and preset-only behaviour.
    """
    profile = profile or cpu_profile(cfg.get("cpu_usage"))
    if color_extra is None:
        color_extra = color_encopts({})
    encopts = ":".join(part for part in (profile["encopts"], color_extra) if part)
    cmd = [cli, "-i", str(src), "-o", str(dst),
           "--preset-import-file", str(preset_path()),
           "--preset", PRESET_NAME]
    if option_args:
        cmd += list(option_args)
    cmd += ["--encopts", encopts]
    return cmd


# ---------------------------------------------------------------- time/json
def now():
    """Local wall-clock time, with a test-only fake-clock override."""
    fake = os.environ.get("ZABRA_FAKE_NOW")
    if fake:
        try:
            return dt.datetime.fromisoformat(fake.strip().replace("Z", ""))
        except ValueError:
            pass
    return dt.datetime.now()


def iso_now():
    return now().isoformat(timespec="seconds")


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def sanitize_filename(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(s))
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:180].rstrip(" .")


# ---------------------------------------------------------------- HandBrake
class EncodeRefused(Exception):
    pass


class EncodeInterrupted(Exception):
    pass


SHUTDOWN_CODES = {1073807364, -1073741205, -1073741510, 3221225786,
                  3221226091, 3221225788}


def is_shutdown_code(rc):
    if rc is None:
        return False
    return rc in SHUTDOWN_CODES or (rc & 0xFFFFFFFF) in SHUTDOWN_CODES


def bundled_cli():
    """Resolve ONLY Zabra's bundled HandBrakeCLI; no config/PATH fallback.

    Frozen onedir: <exe>/_internal/backend (DATA_DIR). Frozen onefile dev exe:
    <exe>/tools/HandBrakeCLI. Source mode: the repo's tools/HandBrakeCLI or
    bundled backend folder. Returns '' when the bundled copy is absent.
    """
    names = ENCODER_NAMES
    bases = (
        DATA_DIR / "backend",
        APP_DIR / "backend",
        APP_DIR / "tools" / "HandBrakeCLI",
        DATA_DIR / "tools" / "HandBrakeCLI",
        APP_DIR / "tools",
        DATA_DIR / "tools",
        APP_DIR,
        DATA_DIR,
    )
    for name in names:
        for base in bases:
            candidate = base / name
            if candidate.is_file():
                return str(candidate)
    return ""


def encoder_file_description(path):
    """FileDescription from the Windows version resource ("" if absent)."""
    if not IS_WIN or not path or not Path(path).is_file():
        return ""
    try:
        ps = (Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"
              / "WindowsPowerShell" / "v1.0" / "powershell.exe")
        exe = str(ps) if ps.is_file() else "powershell"
        script = ("& { $f=[System.Diagnostics.FileVersionInfo]::GetVersionInfo($args[0]); "
                  "$f.FileDescription }")
        r = subprocess.run([exe, "-NoProfile", "-Command", script, str(path)],
                           capture_output=True, text=True, timeout=20,
                           creationflags=CREATE_NO_WINDOW)
        return (r.stdout or "").strip()
    except Exception:
        return ""
    return ""


def preset_path(cfg=None):
    """Always the factory preset, resolved in source/onefile/onedir layouts.

    Dev onefile keeps presets next to the exe; source mode and the product
    onedir package keep them in DATA_DIR (or _internal). Config overrides are
    never honoured.
    """
    for base in (DATA_DIR, APP_DIR, APP_DIR / "_internal"):
        candidate = base / "presets" / _PRESET_FILE
        if candidate.is_file():
            return candidate
    return DATA_DIR / "presets" / _PRESET_FILE


def preset_names(path=None):
    path = Path(path or preset_path())
    try:
        data = load_json(path, {})
    except Exception:
        return []
    names = []

    def walk(node):
        if isinstance(node, dict):
            if "PresetName" in node:
                names.append(node["PresetName"])
            for ch in node.get("ChildrenArray", []) or []:
                walk(ch)
        elif isinstance(node, list):
            for ch in node:
                walk(ch)

    walk(data.get("PresetList", []))
    return names


def preset_exists(cfg=None):
    path = preset_path()
    return path.is_file() and PRESET_NAME in preset_names(path)


def preset_error(cfg=None):
    path = preset_path()
    name = PRESET_NAME
    if not path.is_file():
        return f"preset missing, encode refused: {path}"
    if name not in preset_names(path):
        return (f"preset {name!r} not found, encode refused: {path}")
    return ""


def terminate_proc(proc):
    """Terminate only the HandBrakeCLI Popen handle Zabra owns."""
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    except Exception as e:
        log.warning("could not stop owned HandBrakeCLI: %s", e)


def terminate_proc_fast(proc):
    """Stop only our own child, without the long waits used on normal close."""
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception as e:
        log.warning("could not fast-stop owned HandBrakeCLI: %s", e)


_VERSION_CACHE = {}


def verify_output(cli, source_info, dst, timeout=30):
    """Require a real video track and a matching duration after encoding."""
    src_seconds = float((source_info or {}).get("duration") or 0)
    out = scan_source(cli, dst, timeout)
    seconds = float(out.get("duration") or 0)
    if (not out.get("ok") or not out.get("video")
            or src_seconds <= 0 or seconds <= 0):
        log.warning("output failed verification: missing video or duration "
                    "(source=%.3f, output=%.3f)", src_seconds, seconds)
        return False
    tolerance = max(2.0, src_seconds * 0.01)
    if abs(seconds - src_seconds) > tolerance:
        log.warning("output failed verification: duration %.3f vs source %.3f "
                    "(tolerance %.3f)", seconds, src_seconds, tolerance)
        return False
    return True


def cli_version(cli):
    """'HandBrake x.y.z' from --version, cached per path; '' on failure."""
    key = str(cli)
    if key in _VERSION_CACHE:
        return _VERSION_CACHE[key]
    ver = ""
    try:
        r = subprocess.run([cli, "--version"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30,
                           creationflags=CREATE_NO_WINDOW)
        for line in (r.stdout + r.stderr).splitlines():
            if line.strip().startswith("HandBrake "):
                ver = line.strip()
                break
    except Exception:
        pass
    _VERSION_CACHE[key] = ver
    return ver


def require_cli():
    """Return the verified bundled CLI path, or refuse with a clear error."""
    cli = bundled_cli()
    ver = cli_version(cli) if cli else ""
    if not cli or not ver.startswith(EXPECTED_CLI_VERSION):
        log.error("built-in encoder unavailable: path=%r version=%r", cli, ver)
        raise EncodeRefused(CLI_MISSING_ERROR)
    return cli


_CAPS_CACHE = {}


def capabilities(cli):
    """Probe CLI features once per path (cached). --json => structured progress."""
    key = str(cli)
    if key in _CAPS_CACHE:
        return _CAPS_CACHE[key]
    caps = {"json_progress": False}
    try:
        r = subprocess.run([cli, "--help"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30,
                           creationflags=CREATE_NO_WINDOW)
        caps["json_progress"] = "--json" in (r.stdout + r.stderr)
    except Exception:
        pass
    _CAPS_CACHE[key] = caps
    return caps


class ProgressParser:
    """Map HandBrakeCLI output lines to overall-percent events.

    Text mode:  'Encoding: task X of Y, Z %'
    JSON mode:  multi-line 'Progress: {...}' blocks; Working.Progress is a
                0..1 fraction with Pass/PassCount for multi-pass jobs.
                MUXING/WORKDONE blocks carry no Working dict -> no event.
    Schema verified against recorded HandBrakeCLI 1.11.2 output.
    """
    _TEXT = re.compile(r"Encoding: task (\d+) of (\d+),\s*(\d+(?:\.\d+)?)\s*%")
    _BLOCK = re.compile(r"^Progress:\s*\{\s*$")

    def __init__(self):
        self._buf = None
        self._depth = 0

    def feed(self, line):
        out = []
        m = self._TEXT.search(line)
        if m:
            t, n, p = int(m.group(1)), int(m.group(2)), float(m.group(3))
            out.append(((t - 1) + p / 100.0) / max(1, n) * 100.0)
        if self._buf is not None:
            self._buf.append(line)
            self._depth += line.count("{") - line.count("}")
            if self._depth <= 0 or len(self._buf) > 200:
                block = "\n".join(self._buf)
                self._buf = None
                self._depth = 0
                try:
                    d = json.loads(block)
                except Exception:
                    d = None
                if isinstance(d, dict) and isinstance(d.get("Working"), dict):
                    w = d["Working"]
                    try:
                        prog = float(w["Progress"])
                        pc = max(1, int(w.get("PassCount", 1)))
                        pas = max(1, int(w.get("Pass", 1)))
                        out.append(((pas - 1) + prog) / pc * 100.0)
                    except (KeyError, TypeError, ValueError):
                        pass
        elif self._BLOCK.match(line):
            self._buf = ["{"]  # strip the "Progress: " prefix; JSON starts here
            self._depth = 1
        return out


def encode(src, dst, paths, cfg, clean_name, progress_cb=None,
           stop_event=None, pause_event=None, on_proc=None):
    """Run the bundled HandBrakeCLI with the pinned preset.

    Returns (ok, tail_lines, per_file_log). Raises EncodeRefused when the
    built-in encoder or preset is missing, and EncodeInterrupted when stopped.
    """
    cli = require_cli()
    if not preset_exists(cfg):
        raise EncodeRefused(preset_error(cfg))
    if stop_event is not None and stop_event.is_set():
        raise EncodeInterrupted("stopped before encode started")
    if pause_event is not None and pause_event.is_set():
        raise EncodeInterrupted("paused before encode started")
    profile = cpu_profile(cfg.get("cpu_usage"))
    source_info = scan_source(cli, src)
    cmd = build_command(cli, src, dst, cfg, profile,
                        color_encopts(source_info["color"]),
                        encode_options_args(cfg, source_info))
    # D2 (approved 2026-11-20): --json changes LOGGING only (structured progress);
    # preset + encopts are untouched. Text-regex fallback covers older CLIs.
    if cfg.get("hb_json_progress", True) and capabilities(cli).get("json_progress"):
        cmd.append("--json")
    log.info("encode: %s", subprocess.list2cmdline(cmd))
    paths.handbrake_log_dir.mkdir(parents=True, exist_ok=True)
    hb_log = paths.handbrake_log_dir / (sanitize_filename(clean_name) + ".log")
    hb = None
    try:
        hb = open(hb_log, "a", encoding="utf-8")
        hb.write(f"\n===== {iso_now()} =====\n")
        hb.write(subprocess.list2cmdline(cmd) + "\n")
        hb.flush()
    except Exception as e:
        log.warning("could not open per-file HandBrake log: %s", e)
        hb = None

    proc = None
    tail = []
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=profile["creationflags"])
        if on_proc:
            on_proc(proc)
        if stop_event is not None and stop_event.is_set():
            terminate_proc(proc)
            raise EncodeInterrupted("stopped by Zabra")
        if pause_event is not None and pause_event.is_set():
            terminate_proc(proc)
            raise EncodeInterrupted("paused by Zabra")
        parser = ProgressParser()
        last_pct = -1.0
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            if line:
                tail.append(line)
                if len(tail) > 200:
                    tail.pop(0)
                if hb:
                    hb.write(line + "\n")
                    hb.flush()
            for overall in parser.feed(line):
                if progress_cb and overall - last_pct >= 0.5:
                    last_pct = overall
                    progress_cb(overall)
            if stop_event is not None and stop_event.is_set():
                terminate_proc(proc)
                raise EncodeInterrupted("stopped by Zabra")
            if pause_event is not None and pause_event.is_set():
                terminate_proc(proc)
                raise EncodeInterrupted("paused by Zabra")
        rc = proc.wait()
        if progress_cb:
            progress_cb(100.0)
        if rc == 0 and Path(dst).is_file() and Path(dst).stat().st_size > 0:
            return True, tail, hb_log
        if stop_event is not None and stop_event.is_set():
            raise EncodeInterrupted("stopped by Zabra")
        if pause_event is not None and pause_event.is_set():
            raise EncodeInterrupted("paused by Zabra")
        if is_shutdown_code(rc):
            raise EncodeInterrupted(f"shutdown/logoff exit code {rc}")
        log.error("encode failed rc=%s; full log: %s", rc, hb_log)
        return False, tail, hb_log
    except EncodeInterrupted:
        raise
    except Exception:
        if proc is not None:
            terminate_proc(proc)
        raise
    finally:
        if on_proc:
            on_proc(None)
        if proc is not None and proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if hb:
            try:
                hb.close()
            except Exception:
                pass
