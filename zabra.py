#!/usr/bin/env python3
"""
Zabra - a finished-download pipeline:

  watch folders
      -> clean "Title Year" / "Title Year S01E05" names
      -> move the video to the scan root and tidy the source folder
      -> HandBrakeCLI with the bundled factory preset (CLI overrides only)
      -> compare sizes, keep the smaller file (Recycle Bin for the loser)

Python standard library plus PySide6 for the GUI.  Usage:
  python zabra.py                     # GUI
  python zabra.py --selftest          # headless checks
  python zabra.py --once FILE         # one file, no GUI
  python zabra.py --config PATH       # alternate config (sandbox)
  python zabra.py --install-autostart # Startup-folder logon shortcut (no admin)
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import datetime as dt
import json
import logging
import logging.handlers
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

# ---------------------------------------------------------------- basics
# HandBrake backend boundary + shared basics live in hb_backend.py (plan Task 1.3).
# Re-exported so every existing call site (pipeline, GUI, selftest) keeps working.
from hb_backend import (
    APP_DIR, IS_WIN, CREATE_NO_WINDOW,
    DEFAULT_CPU_USAGE, normalize_cpu_usage, cpu_profile,
    normalize_encode_options, encode_options_summary, output_extension,
    now, iso_now, load_json, sanitize_filename,
    EncodeRefused, EncodeInterrupted,
    preset_path, preset_exists, preset_error,
    terminate_proc, terminate_proc_fast, encode,
)
# Public boundary re-exports: unused inside zabra.py itself, but GUI /
# selftests / external tools reference them via this module. Explicit attribute
# assignments keep pyflakes clean (it flags unused from-imports, not assignments).
import hb_backend
PRESET_NAME = hb_backend.PRESET_NAME
DEFAULT_PRESET = hb_backend.DEFAULT_PRESET
CPU_LEVELS = hb_backend.CPU_LEVELS
scan_source = hb_backend.scan_source
verify_output = hb_backend.verify_output
bundled_cli = hb_backend.bundled_cli
require_cli = hb_backend.require_cli
CLI_MISSING_ERROR = hb_backend.CLI_MISSING_ERROR
EXPECTED_CLI_VERSION = hb_backend.EXPECTED_CLI_VERSION
CPU_DESCRIPTIONS = hb_backend.CPU_DESCRIPTIONS
build_command = hb_backend.build_command
ENCODE_OPTION_DEFAULTS = hb_backend.ENCODE_OPTION_DEFAULTS
ENCODE_OPTION_CHOICES = hb_backend.ENCODE_OPTION_CHOICES
ENCODE_OPTION_LABELS = hb_backend.ENCODE_OPTION_LABELS
ENCODE_OPTION_DESCRIPTIONS = hb_backend.ENCODE_OPTION_DESCRIPTIONS
encode_options_args = hb_backend.encode_options_args
PINNED_PRESET = hb_backend.PINNED_PRESET
DATA_DIR = hb_backend.DATA_DIR
app_asset = hb_backend.app_asset
cli_version = hb_backend.cli_version
SHUTDOWN_CODES = hb_backend.SHUTDOWN_CODES
is_shutdown_code = hb_backend.is_shutdown_code
preset_names = hb_backend.preset_names

# Platform operations (Windows impls; see platform_ops.py). Re-exported so the
# pipeline, GUI and selftest keep calling zabra.<name> unchanged.
import platform_ops
from platform_ops import (
    recycle, install_autostart, remove_autostart,
)
# GUI-facing re-exports (used via the module object, not inside zabra):
STARTUP_DIR = platform_ops.STARTUP_DIR
STARTUP_LINK = platform_ops.STARTUP_LINK
autostart_parts = platform_ops.autostart_parts
autostart_target = platform_ops.autostart_target
autostart_status = platform_ops.autostart_status
autostart_installed = platform_ops.autostart_installed

import savings

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".wmv", ".flv",
              ".webm", ".mpg", ".mpeg", ".m2ts"}

EBOOK_EXTS = [".epub", ".pdf", ".mobi", ".azw", ".azw3", ".kfx", ".djvu",
              ".cbz", ".cbr", ".fb2", ".lit", ".doc", ".docx", ".rtf"]

DEFAULT_CONFIG = {
    "watch_interval_s": 30,
    "active_start": "08:00",
    "active_end": "23:00",
    "min_video_mb": 0,
    "retry_delay_s": 120,
    "output_dir": str(Path.home() / "Videos" / "Zabra"),
    "rename_and_tidy": True,
    "remove_original": True,
    "remove_destination": "recycle",
    "removed_folder": "",
    "hb_json_progress": True,
    "cpu_usage": DEFAULT_CPU_USAGE,
    # Encode options are CLI overrides; the preset file itself is untouched.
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
    "auto_watch": True,
    "scan_folders": [str(Path.home() / "Downloads")],
    "incomplete_dir": str(Path.home() / "Downloads" / "Incomplete"),
    "ebook_exts": list(EBOOK_EXTS),
    # Optional path overrides; blank means "next to the config file".
    "state_path": "",
    "log_dir": "",
    "queue_path": "",
    "events_path": "",
    "paused_flag": "",
}

log = logging.getLogger("zabra")
APPDATA_FOLDER = "Zabra"
LEGACY_APPDATA_FOLDER = "MovieCanon"  # migration only
LEGACY_PRESET_FILENAME = "moviecanon-standard.json"  # migration only

_event_lock = threading.Lock()


# ---------------------------------------------------------------- time/json


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def migrate_legacy_appdata():
    r"""Copy legacy %APPDATA%\MovieCanon into %APPDATA%\Zabra once.

    The old folder is never moved or deleted; existing Zabra data wins.
    """
    root = os.environ.get("APPDATA", "")
    if not root:
        return False
    old = Path(root) / LEGACY_APPDATA_FOLDER
    new = Path(root) / APPDATA_FOLDER
    if not old.is_dir() or new.exists():
        return False
    try:
        shutil.copytree(old, new, symlinks=True)
    except OSError:
        return False
    return True


def map_legacy_preset_value(value):
    """Map the old factory preset filename in any config value (migration only)."""
    if isinstance(value, str) and LEGACY_PRESET_FILENAME in value:
        return value.replace(LEGACY_PRESET_FILENAME, "zabra-standard.json")
    return value


def runtime_base(config_path):
    r"""Where runtime state lives. Installed mode (frozen, no portable.flag, no
    pre-existing next-to-config state) uses %APPDATA%\Zabra; portable and
    source/dev mode keep everything next to the config. Existing state always
    wins, so current installs never migrate silently."""
    base = Path(config_path).resolve().parent
    if not getattr(sys, "frozen", False):
        return base
    if (APP_DIR / "portable.flag").exists():
        return base
    if (base / "state.json").exists() or (base / "queue.json").exists():
        return base
    appdata = Path(os.environ.get("APPDATA", "")) / "Zabra"
    try:
        appdata.mkdir(parents=True, exist_ok=True)
        return appdata
    except OSError:
        return base


class Paths:
    """All runtime locations, derived from the selected config file."""

    def __init__(self, config_path, cfg):
        self.config_path = Path(config_path).resolve()
        base = runtime_base(self.config_path)

        def pick(key, default_name):
            value = cfg.get(key)
            if value:
                return Path(value).expanduser().resolve()
            return (base / default_name).resolve()

        self.state_path = pick("state_path", "state.json")
        self.log_dir = pick("log_dir", "logs")
        self.queue_path = pick("queue_path", "queue.json")
        self.events_path = pick("events_path", "events.jsonl")
        self.savings_path = pick("savings_path", "savings.json")
        self.paused_flag = pick("paused_flag", "paused.flag")
        self.handbrake_log_dir = self.log_dir / "handbrake"

        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        self.handbrake_log_dir.mkdir(parents=True, exist_ok=True)


def setup_logging(paths):
    paths.log_dir.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.DEBUG)
    log.handlers.clear()
    fh = logging.handlers.RotatingFileHandler(
        paths.log_dir / "pipeline.log", maxBytes=5 * 1024 * 1024,
        backupCount=5, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(fh)
    if not getattr(sys, "frozen", False) and sys.stderr is not None:
        sh = logging.StreamHandler()
        sh.setLevel(logging.INFO)
        sh.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        log.addHandler(sh)
    log.propagate = False


def event(paths, kind, source=None, destination=None, size_src=None,
          size_dst=None, note=None):
    """Append one line to events.jsonl.  Never let logging break the pipeline."""
    rec = {
        "ts": iso_now(),
        "event": kind,
        "source": str(source) if source else "",
        "destination": str(destination) if destination else "",
        "size_src": int(size_src) if size_src is not None else None,
        "size_dst": int(size_dst) if size_dst is not None else None,
        "note": note or "",
    }
    try:
        with _event_lock:
            paths.events_path.parent.mkdir(parents=True, exist_ok=True)
            with open(paths.events_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:
        log.warning("could not write event %s: %s", kind, e)


# ---------------------------------------------------------------- name parsing
YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")
TV_EP_RE = re.compile(
    r"(?i)\bS(\d{1,2})E(\d{1,3})(?:E(\d{1,3}))?\b|\b(\d{1,2})x(\d{2,3})\b")
TV_RE = re.compile(
    r"(?i)\bs\d{1,2}e\d{1,3}\b|\b\d{1,2}x\d{2,3}\b|\bseason\s*\d|\bs\d{1,2}\b")
SEASON_FOLDER_RE = re.compile(r"(?i)\b(?:s\s*(\d{1,2})|season\s*(\d{1,2}))\b")
EPISODE_LABEL_RE = re.compile(r"(?i)^(?:e|ep|episode)\s*(\d{1,3})$")
BARE_EPISODE_RE = re.compile(r"^(\d{1,3})$")
SAMPLE_RE = re.compile(r"(?i)(?:^|[\s._\-\[\]()])samples?(?:$|[\s._\-\[\]()])")
SITE_RE = re.compile(r"(?i)\bwww\.[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}\b")
BRACKET_RE = re.compile(r"[\[\(\{]([^\[\]\(\)\{\}]*)[\]\)\}]")

JUNK_TOKENS = {
    "1080p", "1080i", "720p", "576p", "480p", "2160p", "4k", "8k", "uhd",
    "bluray", "blu-ray", "bdrip", "brrip", "bdrem", "remux", "dvd", "dvdrip",
    "dvdscr", "hdtv", "pdtv", "webrip", "web-dl", "webdl", "web", "hdrip",
    "hdcam", "camrip", "ts", "tc", "proper", "repack", "rerip",
    "extended", "unrated", "remastered", "criterion", "imax", "x264", "x265",
    "h264", "h265", "hevc", "avc", "av1", "svt_av1", "10bit", "8bit", "hdr",
    "hdr10", "hdr10plus", "dv", "dolby", "vision", "atmos", "truehd", "dts",
    "dts-hd", "ac3", "eac3", "aac", "mp3", "flac", "opus", "ddp", "dd",
    "5.1", "7.1", "2.0", "3d", "hsbs", "mkv", "mp4", "avi", "multi", "dual",
    "amzn", "nf", "dsnp", "hulu", "atvp", "pcok", "itunes", "stan", "crave",
    "crav", "pmtp", "roku", "sho", "tubi",
}

SMALL_WORDS = {"a", "an", "and", "as", "at", "but", "by", "for", "from",
               "in", "into", "nor", "of", "on", "or", "the", "to", "vs",
               "via", "with"}


def is_junk_token(token):
    t = str(token).lower().strip("[](){}.,;:!?'\"")
    t = t.strip("-")
    if not t:
        return False
    if t in JUNK_TOKENS:
        return True
    if YEAR_RE.fullmatch(t):
        return False
    if re.fullmatch(r"\d{3,4}[pi]", t):
        return True
    if re.fullmatch(r"(?:x|h)26[45]", t):
        return True
    if re.fullmatch(r"(?:ddp?|dts|aac|ac3|eac3|truehd|atmos|flac|opus|mp3)\d*(?:[.-]\d+)*", t):
        return True
    if re.fullmatch(r"(?:5|7)[ .]1|2[ .]0|6ch|8ch", t):
        return True
    if re.fullmatch(r"(?:blu-?ray|web-?dl|web-?rip|br-?rip|bd-?rip|dvd-?rip|hd-?rip|hd-?tv|pdtv|hdtv|remux)", t):
        return True
    return False


def smart_title(s):
    """Keep the original case; title-case only an all-lowercase name."""
    s = re.sub(r"\s+", " ", str(s)).strip()
    if not s:
        return s
    if s != s.lower():
        return s
    words = s.split()
    out = []
    for i, w in enumerate(words):
        if i and w in SMALL_WORDS:
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)




def strip_bracketed_tags(s):
    def repl(m):
        content = m.group(1).strip()
        if not content:
            return " "
        low = content.lower()
        if YEAR_RE.fullmatch(content):
            return f" {content} "
        if SITE_RE.search(content):
            return " "
        if re.search(r"(?i)(yts|yify|tgx|rarbg|eztv|ettv|sparks|flux|ntb|gprs|evo|fgt|ion10|psa|qxr)", low):
            return " "
        toks = [t for t in re.split(r"[\s._-]+", low) if t]
        if any(is_junk_token(t) for t in toks):
            return " "
        if "." in content and re.fullmatch(r"[A-Za-z0-9.-]{2,20}", content):
            return " "
        return f" {content} "
    return BRACKET_RE.sub(repl, s)


def normalize_name(raw):
    s = str(raw)
    suffix = Path(s).suffix.lower()
    if suffix in VIDEO_EXTS:
        s = Path(s).stem
    # trailing -GROUP after a year
    s = re.sub(r"(?<=[0-9])\s*-\s*[A-Z0-9]{2,15}\s*$", "", s)
    # site prefixes/suffixes such as www.UIndex.org - or www.1TamilMV.xxx -
    s = SITE_RE.sub(" ", s)
    s = re.sub(r"^\s*-\s*", "", s)
    # bracketed tags / domains / groups, but keep (2013) and [REC]
    s = strip_bracketed_tags(s)
    # unify codec/audio tokens that commonly lose their dot
    s = re.sub(r"(?i)\bH[ ._-]?264\b", "H264", s)
    s = re.sub(r"(?i)\bH[ ._-]?265\b", "H265", s)
    s = re.sub(r"(?i)\bDDP[ ._-]?5[ ._-]?1\b", "DDP5.1", s)
    s = re.sub(r"(?i)\bDD[ ._-]?5[ ._-]?1\b", "DD5.1", s)
    s = s.replace(".", " ").replace("_", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip(" -")


def tokenize_name(s):
    toks = []
    for t in s.split():
        t = t.strip(",;:'\"!?")
        if t and t not in {"-", "--"}:
            toks.append(t)
    return toks


def extract_part(tokens):
    """Remove Part N / Pt N / CDN from a token list; return (part, tokens)."""
    part = None
    out = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        m = re.fullmatch(r"(?i)(part|pt)\.?[ _-]*(\d{1,2})", t)
        m2 = re.fullmatch(r"(?i)cd[ _-]*(\d{1,2})", t)
        if m:
            part = int(m.group(2))
            i += 1
            continue
        if m2:
            part = int(m2.group(1))
            i += 1
            continue
        if t.lower().strip(".") in ("part", "pt") and i + 1 < len(tokens):
            if re.fullmatch(r"\d{1,2}", tokens[i + 1]):
                part = int(tokens[i + 1])
                i += 2
                continue
        out.append(t)
        i += 1
    return part, out


def parse_movie(raw):
    """Return (title, year|None, part|None) for a movie name."""
    s = normalize_name(raw)
    tokens = tokenize_name(s)
    if not tokens:
        return "", None, None

    junk_idx = len(tokens)
    for i, t in enumerate(tokens):
        if is_junk_token(t):
            junk_idx = i
            break

    best = None
    for i, t in enumerate(tokens[:junk_idx]):
        for m in YEAR_RE.finditer(t):
            best = (i, m.start(), m.end(), m.group())
    year = best[3] if best else None

    if best:
        i, a, b, _ = best
        before = tokens[i][:a].strip(" -")
        after = tokens[i][b:].strip(" -")
        if before and is_junk_token(before):
            before = ""
        if after and is_junk_token(after):
            after = ""
        if after and re.fullmatch(r"[A-Z0-9]{2,15}", after):
            after = ""
        mid = [x for x in (before, after) if x]
        title_tokens = tokens[:i] + mid + tokens[i + 1:junk_idx]
    else:
        title_tokens = tokens[:junk_idx]

    part, title_tokens = extract_part(title_tokens)
    if not title_tokens and year:
        # A name that is only a year (e.g. "1917.mkv" or "1923 S01E01")
        # is the title, not a release year.
        title_tokens = [year]
        year = None
    title = " ".join(title_tokens)
    title = re.sub(r"\s+-\s*[A-Za-z0-9]{2,15}$", "", title)
    title = re.sub(r"\s+", " ", title).strip(" -")
    return (smart_title(title) if title else ""), year, part


def parse_tv(raw):
    """Return (show, year|None, season, episode, episode2|None) or None."""
    s = normalize_name(raw)
    m = TV_EP_RE.search(s)
    if not m:
        return None
    if m.group(1) is not None:
        season, ep = int(m.group(1)), int(m.group(2))
        ep2 = int(m.group(3)) if m.group(3) else None
    else:
        season, ep, ep2 = int(m.group(4)), int(m.group(5)), None

    before_tokens = tokenize_name(s[:m.start()])
    junk_idx = len(before_tokens)
    for i, t in enumerate(before_tokens):
        if is_junk_token(t):
            junk_idx = i
            break

    best = None
    for i, t in enumerate(before_tokens[:junk_idx]):
        for mm in YEAR_RE.finditer(t):
            best = (i, mm.start(), mm.end(), mm.group())
    year = None
    if best:
        i, a, b, year = best
        before = before_tokens[i][:a].strip(" -")
        after = before_tokens[i][b:].strip(" -")
        if before and is_junk_token(before):
            before = ""
        if after and is_junk_token(after):
            after = ""
        if after and re.fullmatch(r"[A-Z0-9]{2,15}", after):
            after = ""
        mid = [x for x in (before, after) if x]
        title_tokens = before_tokens[:i] + mid + before_tokens[i + 1:junk_idx]
    else:
        title_tokens = before_tokens[:junk_idx]
        # The year may come after the episode tag, e.g. "Show S01E05 2024".
        after_tokens = tokenize_name(s[m.end():])
        after_junk = len(after_tokens)
        for i, t in enumerate(after_tokens):
            if is_junk_token(t):
                after_junk = i
                break
        for t in after_tokens[:after_junk]:
            ym = YEAR_RE.search(t)
            if ym:
                year = ym.group()
                break

    show = re.sub(r"\s+", " ", " ".join(title_tokens)).strip(" -")
    if not show and year:
        show, year = str(year), None
    if not show:
        return None
    return smart_title(show), year, season, ep, ep2


def parse_season_folder(name):
    """Return (show, year|None, season) for a folder like 'Show S02 ...'."""
    s = normalize_name(name)
    m = SEASON_FOLDER_RE.search(s)
    if not m:
        return None
    season = int(m.group(1) or m.group(2))
    prefix = s[:m.start()].strip(" -")
    if not prefix:
        return None
    title, year, _part = parse_movie(prefix)
    if not title:
        return None
    return smart_title(title), year, season


def movie_display_name(title, year, part=None):
    base = f"{title} {year}" if year else title
    if part:
        base = f"{base} Part {part}"
    return base.strip()


def tv_display_name(show, year, season, ep, ep2=None):
    base = f"{show} {year}" if year else show
    tag = f"S{season:02d}E{ep:02d}"
    if ep2:
        tag += f"E{ep2:02d}"
    return f"{base} {tag}".strip()


def clean_name_from_name(raw):
    tv = parse_tv(raw)
    if tv:
        return tv_display_name(*tv)
    title, year, part = parse_movie(raw)
    return movie_display_name(title, year, part)


def is_sample_path(path):
    for part in Path(path).parts:
        if SAMPLE_RE.search(part):
            return True
    return False


def clean_name_for(path, scan_root=None):
    """Best clean name for a file, with parent-folder fallback."""
    p = Path(path)
    tv = parse_tv(p.name)
    if tv and tv[0]:
        return tv_display_name(*tv)

    raw_title, _, _ = parse_movie(p.name)
    label = str(raw_title or "").strip()
    ep_match = EPISODE_LABEL_RE.fullmatch(label) or BARE_EPISODE_RE.fullmatch(label)
    season_info = None
    try:
        season_info = parse_season_folder(p.parent.name)
    except Exception:
        season_info = None
    if ep_match:
        if season_info:
            show, syear, season = season_info
            return tv_display_name(show, syear, season, int(ep_match.group(1)))
        return ""

    title, year, part = parse_movie(p.name)
    parent = p.parent
    parent_is_root = False
    if scan_root is not None:
        try:
            parent_is_root = os.path.normcase(str(parent.resolve())) == os.path.normcase(str(Path(scan_root).resolve()))
        except OSError:
            parent_is_root = False

    if not parent_is_root:
        p_tv = parse_tv(parent.name)
        if p_tv and p_tv[0]:
            generic = title.lower() in ("", "episode", "video", "movie", "mn",
                                        "sample", "part", "cd")
            if not title or not year or generic:
                return tv_display_name(*p_tv)

        p_title, p_year, p_part = parse_movie(parent.name)
        if p_title and (not title or not year):
            if p_year or not title:
                return movie_display_name(p_title, p_year, p_part)

    if not title:
        return ""
    return movie_display_name(title, year, part)


# ---------------------------------------------------------------- filesystem guards
def is_incomplete_path(path, cfg):
    """True for anything inside the configured Incomplete folder (never read)."""
    try:
        target = os.path.normcase(os.path.abspath(str(path)))
    except OSError:
        target = str(path).lower()
    inc = cfg.get("incomplete_dir") or ""
    if inc:
        try:
            inc_n = os.path.normcase(os.path.abspath(str(inc)))
            if target == inc_n or target.startswith(inc_n.rstrip("\\/") + os.sep):
                return True
        except OSError:
            pass
    for part in Path(path).parts:
        if part.lower() == "incomplete":
            return True
    return False


def ebook_exts(cfg):
    values = cfg.get("ebook_exts") or EBOOK_EXTS
    if isinstance(values, str):
        values = values.split(";")
    return {("." + v.strip().lstrip(".").lower()) if not v.strip().startswith(".")
            else v.strip().lower() for v in values if v and v.strip()}


def is_ebook_folder(folder, cfg, cache=None):
    """True if folder or any subfolder contains an ebook/document marker."""
    folder = Path(folder)
    try:
        key = os.path.normcase(os.path.abspath(str(folder)))
    except OSError:
        key = str(folder).lower()
    if cache is not None and key in cache:
        return cache[key]
    exts = ebook_exts(cfg)
    found = False
    try:
        for dirpath, dirnames, filenames in os.walk(folder):
            dp = Path(dirpath)
            dirnames[:] = [d for d in dirnames if not is_incomplete_path(dp / d, cfg)]
            for fn in filenames:
                if Path(fn).suffix.lower() in exts:
                    found = True
                    break
            if found:
                break
    except OSError:
        found = False
    if cache is not None:
        cache[key] = found
    return found


def modified_recently(path, seconds=120):
    try:
        return time.time() - Path(path).stat().st_mtime < seconds
    except OSError:
        return True


def file_locked_for_write(path):
    """Try to open for append. Failure means another process still holds it."""
    try:
        with open(path, "ab"):
            pass
        return False
    except OSError:
        return True


def _file_kernel32():
    """kernel32 with explicit prototypes for CreateFileW/CloseHandle."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


def can_open_exclusive(path):
    if not IS_WIN:
        return not file_locked_for_write(path)
    try:
        k32 = _file_kernel32()
        handle = k32.CreateFileW(str(path), 0x80000000 | 0x40000000, 0,
                                 None, 3, 0x80, None)
        if not handle or handle == wintypes.HANDLE(-1).value:
            return False
        k32.CloseHandle(handle)
        return True
    except Exception:
        return not file_locked_for_write(path)


def wait_until_exclusive(path, timeout=60):
    end = time.time() + max(0, timeout)
    while True:
        if can_open_exclusive(path):
            return True
        if time.time() >= end:
            return False
        time.sleep(2)


def is_link_path(path):
    """True for symlinks AND Windows junctions (is_symlink misses junctions)."""
    p = Path(path)
    if p.is_symlink():
        return True
    try:
        return bool(p.is_junction())
    except AttributeError:  # pragma: no cover - older Python
        return bool(os.path.isjunction(p))


def inside_watch_folder(folder, watches):
    """True when folder is a watch folder or lives under one."""
    if not folder:
        return False
    try:
        target = Path(folder).resolve()
    except OSError:
        return False
    for watch in watches or []:
        try:
            target.relative_to(Path(watch).resolve())
            return True
        except (OSError, ValueError):
            continue
    return False


def removed_target(folder, name):
    """Keep the original name, adding " (2)" etc. on collisions."""
    folder = Path(folder)
    name = Path(name).name
    candidate = folder / name
    if not candidate.exists():
        return candidate
    stem, suffix = Path(name).stem, Path(name).suffix
    for number in range(2, 10000):
        candidate = folder / f"{stem} ({number}){suffix}"
        if not candidate.exists():
            return candidate
    return folder / f"{stem} ({time.time():.0f}){suffix}"


def recycle_quiet(path, paths=None, note="", kind="RECYCLED"):
    try:
        recycle(path)
    except Exception as e:
        log.error("could not recycle %s: %s", path, e)
        return False
    log.info("RECYCLED %s%s", path, f" ({note})" if note else "")
    if paths is not None:
        event(paths, kind, source=path, note=note)
    return True


def rmdir_if_empty(folder):
    try:
        folder = Path(folder)
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            return True
    except OSError:
        pass
    return False


def handbrake_running():
    """Read-only check; used only to avoid touching another process's .part."""
    if not IS_WIN:
        return False
    try:
        for name in (hb_backend.ENCODER_EXE, hb_backend.LEGACY_ENCODER_EXE):
            r = subprocess.run(
                [platform_ops.tasklist_path(), "/FI",
                 f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=10,
                creationflags=CREATE_NO_WINDOW)
            if name.lower() in (r.stdout or "").lower():
                return True
        return False
    except Exception:
        return False


# ---------------------------------------------------------------- helpers
def mb(size):
    return 0.0 if size is None else size / 1048576.0


def size_action(orig_size, enc_size):
    """E. equal sizes keep the encode."""
    return "keep_encode" if enc_size <= orig_size else "keep_source"


def prune_handbrake_logs(paths, keep=200, days=30):
    """Keep newest 200 per-file logs, and nothing older than 30 days."""
    try:
        files = [p for p in paths.handbrake_log_dir.glob("*.log") if p.is_file()]
    except OSError:
        return
    cutoff = time.time() - days * 86400
    old = [p for p in files if p.stat().st_mtime < cutoff]
    for p in old:
        recycle_quiet(p, note="old encoder log")
    files = [p for p in files if p.exists()]
    if len(files) > keep:
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[keep:]:
            recycle_quiet(p, note="encoder log over limit")


def parse_hhmm(value, default):
    try:
        hh, mm = str(value).split(":", 1)
        h, m = int(hh), int(mm)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except Exception:
        pass
    return default


def in_active_window(cfg, when=None):
    start = parse_hhmm(cfg.get("active_start", "08:00"), 8 * 60)
    end = parse_hhmm(cfg.get("active_end", "23:00"), 23 * 60)
    t = when or now()
    minutes = t.hour * 60 + t.minute
    if start == end:
        return True
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end


def is_paused(paths):
    return paths.paused_flag.exists()


def norm_path(path):
    return os.path.normcase(os.path.abspath(str(path)))


def is_same_path(a, b):
    return norm_path(a) == norm_path(b)


class Pipeline:
    def __init__(self, paths, cfg, emit=None, stop_event=None):
        self.paths = paths
        self.cfg = cfg
        self.emit = emit or (lambda *a: None)
        self.stop = stop_event or threading.Event()
        self.state = load_json(paths.state_path, {})
        if not isinstance(self.state, dict):
            self.state = {}
        self.state_lock = threading.RLock()
        self.proc = None
        self.proc_lock = threading.Lock()
        self.pause_event = threading.Event()
        self._space_warned = set()

    def say(self, msg, level=logging.INFO):
        log.log(level, msg)
        self.emit("log", msg)

    def row(self, key, **fields):
        self.emit("row", key, fields)

    def emit_saved_total(self, total):
        self.emit("saved_total", total)

    def save_state(self):
        with self.state_lock:
            save_json(self.paths.state_path, self.state)

    def set_proc(self, proc):
        with self.proc_lock:
            self.proc = proc

    def stop_active(self):
        with self.proc_lock:
            proc = self.proc
        terminate_proc(proc)

    def attempts_for(self, key, item=None):
        try:
            if item and item.get("attempts") is not None:
                return int(item.get("attempts") or 0)
            return int(self.state.get(key, {}).get("attempts", 0) or 0)
        except Exception:
            return 0

    def fail_or_retry(self, key, item, src, attempts, reason, hb_log=""):
        src = Path(src)
        attempts += 1
        if attempts >= 2:
            self.state[key] = {
                "result": "failed", "reason": reason, "attempts": attempts,
                "src": str(src), "ts": time.time(),
            }
            self.save_state()
            event(self.paths, "ENCODE_FAILED", source=src,
                  note=f"{reason}; full log: {hb_log}")
            self.row(key, status=f"failed: {reason}")
            self.say(f"FAILED after {attempts} runs: {src.name} ({reason})",
                     logging.ERROR)
            return "failed"
        item["attempts"] = attempts
        item["retry_after"] = time.time() + float(
            self.cfg.get("retry_delay_s", 120) or 0)
        self.state[key] = {
            "result": "retry", "reason": reason, "attempts": attempts,
            "src": str(src), "ts": time.time(),
        }
        self.save_state()
        event(self.paths, "RETRY", source=src,
              note=f"failed run {attempts} of 2: {reason}")
        self.row(key, status=f"retry {attempts}/2: {reason}")
        self.say(f"RETRY {src.name}: failed run {attempts} of 2 ({reason})")
        return "retry"


    def _disk_space_wait(self, key, item, src, temp, outdir, orig_size):
        needed = int(orig_size) + 2 * 1024 ** 3
        for base in (outdir, temp.parent):
            try:
                free = shutil.disk_usage(str(base)).free
            except OSError:
                continue  # unknown space: do not block an encode
            if free >= needed:
                continue
            drive = os.path.splitdrive(str(base))[0] or str(base)
            status = f"waiting: not enough disk space on {drive}"
            self.row(key, status=status)
            if key not in self._space_warned:
                log.warning(status)
                self._space_warned.add(key)
            item["retry_after"] = time.time() + float(
                self.cfg.get("retry_delay_s", 120) or 0)
            return status
        return None

    def process(self, item):
        key = item["key"]
        src = Path(item["src"])
        clean = item.get("clean") or clean_name_for(src) or src.stem
        clean = sanitize_filename(clean)
        self.row(key, name=clean, status="starting")

        if not src.is_file():
            self.row(key, status="missing: source not found")
            event(self.paths, "MISSING", source=src, note="source not found")
            self.state[key] = {"result": "failed", "reason": "source missing",
                               "src": str(src), "ts": time.time()}
            self.save_state()
            self.say(f"MISSING: {src}", logging.ERROR)
            return "failed"

        if not preset_exists(self.cfg):
            msg = preset_error(self.cfg)
            self.row(key, status="refused: preset missing")
            self.say(msg, logging.ERROR)
            event(self.paths, "ENCODE_FAILED", source=src, note=msg)
            self.state[key] = {"result": "failed", "reason": "preset missing",
                               "src": str(src), "ts": time.time()}
            self.save_state()
            return "failed"

        outdir = Path(self.cfg["output_dir"])
        outdir.mkdir(parents=True, exist_ok=True)
        final = outdir / (clean + output_extension(self.cfg))
        temp = final.with_name(final.name + ".part")

        if final.exists():
            note = f"output already exists: {final}"
            self.row(key, status="clash: output exists")
            event(self.paths, "CLASH", source=src, destination=final, note=note)
            self.state[key] = {"result": "failed", "reason": "output exists",
                               "src": str(src), "output": str(final),
                               "ts": time.time()}
            self.save_state()
            self.say(f"CLASH: {note}", logging.WARNING)
            return "failed"

        if temp.exists():
            if not recycle_quiet(temp, self.paths, note="stale temp before encode"):
                self.row(key, status="retry: stale .part is locked")
                item["retry_after"] = time.time() + float(
                    self.cfg.get("retry_delay_s", 120) or 0)
                return "retry"

        try:
            orig_size = src.stat().st_size
        except OSError as e:
            self.row(key, status=f"missing: {e}")
            event(self.paths, "MISSING", source=src, note=str(e))
            self.state[key] = {"result": "failed", "reason": "source missing",
                               "src": str(src), "ts": time.time()}
            self.save_state()
            return "failed"

        attempts = self.attempts_for(key, item)
        if self._disk_space_wait(key, item, src, temp, outdir, orig_size):
            return "retry"
        src_scan = scan_source(require_cli(), src)
        # Activity line: show how much CPU this encode is allowed to use.
        # The level was captured when the encode started; changing Settings
        # later only affects the next file.
        self.say(f"Encoding at {cpu_profile(self.cfg.get('cpu_usage'))['label']} CPU: {clean}")
        self.say(encode_options_summary(self.cfg))
        self.row(key, status="encoding", progress=0.0,
                 orig=f"{mb(orig_size):.2f} MB")
        t0 = time.time()
        try:
            ok, tail, hb_log = encode(
                src, temp, self.paths, self.cfg, clean,
                progress_cb=lambda p: self.row(key, status="encoding", progress=p),
                stop_event=self.stop, pause_event=self.pause_event,
                on_proc=self.set_proc)
        except EncodeInterrupted as e:
            self.row(key, status="interrupted - stays queued")
            event(self.paths, "INTERRUPTED", source=src, note=str(e))
            self.say(f"INTERRUPTED {clean}: {e}; it stays queued.")
            return "interrupted"
        except EncodeRefused as e:
            msg = str(e)
            self.row(key, status="refused: encoder or preset")
            event(self.paths, "ENCODE_FAILED", source=src, note=msg)
            self.state[key] = {"result": "failed", "reason": "encoder or preset missing",
                               "src": str(src), "ts": time.time()}
            self.save_state()
            self.say(msg, logging.ERROR)
            return "failed"
        except Exception as e:
            log.error("encode crash: %s", traceback.format_exc())
            recycle_quiet(temp, self.paths, note="failed encode temp")
            return self.fail_or_retry(key, item, src, attempts, str(e))
        finally:
            self.set_proc(None)
            self.pause_event.clear()
            try:
                prune_handbrake_logs(self.paths)
            except Exception as e:
                log.warning("could not prune HandBrake logs: %s", e)

        if not ok:
            recycle_quiet(temp, self.paths, note="failed encode temp")
            reason = "encode error"
            if tail:
                log.error("last HandBrake lines: %s", tail[-5:])
            return self.fail_or_retry(key, item, src, attempts, reason, hb_log)

        try:
            os.replace(temp, final)
        except OSError as e:
            recycle_quiet(temp, self.paths, note="could not finalize encode")
            return self.fail_or_retry(key, item, src, attempts,
                                      f"could not rename .part: {e}", hb_log)

        if not verify_output(require_cli(), src_scan, final):
            log.error("output failed verification: %s", final)
            try:
                final.unlink(missing_ok=True)
            except OSError as e:
                log.warning("could not delete bad output %s: %s", final, e)
            return self.fail_or_retry(key, item, src, attempts,
                                      "output failed verification", hb_log)

        try:
            enc_size = final.stat().st_size
        except OSError:
            enc_size = 0
        mins = (time.time() - t0) / 60.0
        self.row(key, enc=f"{mb(enc_size):.2f} MB")
        event(self.paths, "ENCODE_OK", source=src, destination=final,
              size_src=orig_size, size_dst=enc_size,
              note=f"{mins:.1f} min")

        if size_action(orig_size, enc_size) == "keep_encode":
            saved = f"{mb(orig_size - enc_size):.2f} MB"
            if not self.cfg.get("remove_original", True):
                self.row(key, status="done: original kept", saved=saved,
                         progress=100.0)
                event(self.paths, "KEPT_ENCODE", source=src, destination=final,
                      size_src=orig_size, size_dst=enc_size,
                      note="original kept by setting")
                self.state[key] = {
                    "result": "kept_encode", "name": clean,
                    "output": str(final), "orig_size": orig_size,
                    "enc_size": enc_size, "src": str(src), "ts": time.time(),
                    "note": "original kept by setting",
                }
                self.save_state()
                self.say(f"KEPT ENCODE {clean}: original left untouched by setting.")
                return "success"

            # Wait for another process to release the source handle before
            # removing it.
            if not wait_until_exclusive(src, 60):
                self.row(key, status="done: kept encode, source locked",
                         saved=saved, progress=100.0)
                event(self.paths, "KEPT_ENCODE", source=src, destination=final,
                      size_src=orig_size, size_dst=enc_size,
                      note="source kept because it is still locked")
                self.state[key] = {
                    "result": "delete_failed", "name": clean,
                    "output": str(final), "orig_size": orig_size,
                    "enc_size": enc_size, "src": str(src), "ts": time.time(),
                }
                self.save_state()
                self.say(f"KEPT ENCODE {clean}: source {mb(orig_size):.2f} MB "
                         f"-> encode {mb(enc_size):.2f} MB, but source is "
                         f"locked; left in place.")
                return "success"

            removed = False
            destination = self.cfg.get("remove_destination", "recycle")
            if destination == "folder" and not self.cfg.get("removed_folder"):
                log.warning("kept: no folder chosen for removed originals")
            elif destination == "folder":
                folder = Path(self.cfg["removed_folder"])
                target = removed_target(folder, src.name)
                try:
                    folder.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(target))
                    removed = True
                except OSError as e:
                    self.say(f"WARNING: could not move original {src} to "
                             f"{target}: {e}", logging.WARNING)
            else:
                removed = recycle_quiet(src, self.paths, note="encode won")

            if removed:
                total = savings.add_saved(self.paths.savings_path,
                                          self.paths.events_path,
                                          orig_size, enc_size)
                event(self.paths, "KEPT_ENCODE", source=src, destination=final,
                      size_src=orig_size, size_dst=enc_size)
                self.emit_saved_total(total)
                self.row(key, status="done: kept encode", saved=saved,
                         progress=100.0)
                self.say(f"KEPT ENCODE {clean}: source {mb(orig_size):.2f} MB "
                         f">= encode {mb(enc_size):.2f} MB; source removed "
                         f"({mins:.1f} min).")
                self.state[key] = {
                    "result": "kept_encode", "name": clean,
                    "output": str(final), "orig_size": orig_size,
                    "enc_size": enc_size,
                    "src": str(src), "ts": time.time(),
                }
            else:
                self.row(key, status="done: kept encode, removal failed",
                         progress=100.0)
                event(self.paths, "KEPT_ENCODE", source=src, destination=final,
                      size_src=orig_size, size_dst=enc_size,
                      note="source removal failed; source kept")
                self.state[key] = {
                    "result": "delete_failed", "name": clean,
                    "output": str(final), "orig_size": orig_size,
                    "enc_size": enc_size, "src": str(src), "ts": time.time(),
                }
                self.say(f"WARNING: could not remove source {src}; kept it.",
                         logging.WARNING)
            self.save_state()
            return "success"

        # Source is smaller: recycle the encode and move the source out.
        if final.exists() and not recycle_quiet(final, self.paths,
                                                note="source won"):
            self.say(f"WARNING: could not recycle encode {final}; kept both.",
                     logging.WARNING)
        dest = outdir / (clean + src.suffix.lower())
        if dest.exists():
            note = f"source-wins destination exists: {dest}"
            event(self.paths, "CLASH", source=src, destination=dest, note=note)
            self.row(key, status="done: kept source, clash", progress=100.0)
            self.state[key] = {
                "result": "kept_source", "name": clean, "src": str(src),
                "orig_size": orig_size, "enc_size": enc_size,
                "clash": str(dest), "ts": time.time(),
            }
            self.save_state()
            self.say(f"CLASH: {note}; source left where it is.",
                     logging.WARNING)
            return "success"
        try:
            shutil.move(str(src), str(dest))
            moved = True
        except Exception as e:
            moved = False
            self.say(f"WARNING: could not move source to {dest}: {e}",
                     logging.WARNING)
        event(self.paths, "KEPT_SOURCE", source=src, destination=dest,
              size_src=orig_size, size_dst=enc_size,
              note="source moved" if moved else "source left in place")
        self.row(key, status="done: kept source", saved="0 MB", progress=100.0)
        self.say(f"KEPT SOURCE {clean}: source {mb(orig_size):.2f} MB "
                 f"< encode {mb(enc_size):.2f} MB; encode recycled"
                 f"{'' if moved else ', source left in place'}.")
        self.state[key] = {
            "result": "kept_source", "name": clean,
            "src": str(src), "output": str(dest if moved else src),
            "orig_size": orig_size, "enc_size": enc_size, "ts": time.time(),
        }
        self.save_state()
        return "success"


# ---------------------------------------------------------------- watcher/worker
class Runner:
    def __init__(self, paths, cfg, emit):
        self.paths = paths
        self.cfg = cfg
        self.emit = emit
        self.items = []
        self.current = None
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.stop_event = threading.Event()
        self.watch_stop = threading.Event()
        self.scan_lock = threading.Lock()
        self.seen_paths = set()
        self.clash_logged = set()
        self.skip_logged = set()
        self._dedupe_window = dedupe_window(current_dedupe_day())
        try:
            for _rec in read_events(paths, *self._dedupe_window):
                _src = str(_rec.get("source", "") or "")
                if not _src:
                    continue
                if _rec.get("event") == "CLASH":
                    self.clash_logged.add(norm_path(_src))
                elif _rec.get("event") == "SKIPPED":
                    self.skip_logged.add((str(_rec.get("note", "")), norm_path(_src)))
        except Exception as e:
            log.warning("could not seed event dedupe: %s", e)
        self.ebook_cache = {}
        self.pipe = Pipeline(paths, cfg, emit, self.stop_event)
        self.watching = False
        self.worker_started = False
        self._load_queue()
        self._cleanup_stale_outputs()
        try:
            prune_handbrake_logs(self.paths)
        except Exception as e:
            log.warning("could not prune HandBrake logs: %s", e)

    # ------------------------------------------------------------ queue
    def _load_queue(self):
        data = load_json(self.paths.queue_path, [])
        if isinstance(data, dict):
            data = data.get("items", [])
        if not isinstance(data, list):
            data = []
        result = []
        seen = set()
        with self.pipe.state_lock:
            state_items = dict(self.pipe.state)
        for raw in data:
            if not isinstance(raw, dict):
                continue
            src = raw.get("src")
            key = raw.get("key")
            if not src or not key:
                continue
            if key in seen or norm_path(src) in seen:
                continue
            st = state_items.get(key, {})
            if st.get("result") in ("kept_encode", "kept_source", "failed",
                                    "delete_failed"):
                continue
            raw["attempts"] = int(raw.get("attempts", 0) or 0)
            raw["retry_after"] = float(raw.get("retry_after", 0) or 0)
            result.append(raw)
            seen.add(key)
            seen.add(norm_path(src))
        self.items = result
        self._rebuild_seen()

    def _rebuild_seen(self):
        seen = set()
        with self.lock:
            for item in self.items:
                if item.get("src"):
                    seen.add(norm_path(item["src"]))
        with self.pipe.state_lock:
            for st in self.pipe.state.values():
                src = st.get("src") if isinstance(st, dict) else None
                if src:
                    seen.add(norm_path(src))
        self.seen_paths = seen

    def save_queue(self):
        with self.lock:
            data = []
            for item in self.items:
                data.append({k: v for k, v in item.items()
                             if k not in ("_row",)})
            save_json(self.paths.queue_path, data)

    def known_source(self, path):
        return norm_path(path) in self.seen_paths

    def pending_count(self):
        with self.lock:
            return len(self.items)

    def enqueue(self, item):
        with self.lock:
            src = item.get("src")
            key = item.get("key")
            if not src or not key:
                return False
            if key in {i.get("key") for i in self.items}:
                return False
            if norm_path(src) in {norm_path(i.get("src")) for i in self.items
                                  if i.get("src")}:
                return False
            if self.known_source(src):
                return False
            item.setdefault("attempts", 0)
            item.setdefault("retry_after", 0)
            self.items.append(item)
            self.seen_paths.add(norm_path(src))
            self.save_queue()
            self.cv.notify_all()
            self.emit("queue", len(self.items))
            self.emit("row", key, {"name": item.get("clean", ""), "status": "queued"})
            return True

    def _remove_item(self, item):
        with self.lock:
            self.items = [i for i in self.items if i.get("key") != item.get("key")]
            self.save_queue()
            self.cv.notify_all()
            self.emit("queue", len(self.items))

    def _retry_item(self, item):
        with self.lock:
            self.items = [i for i in self.items if i.get("key") != item.get("key")]
            self.items.append(item)
            self.save_queue()
            self.cv.notify_all()
            self.emit("queue", len(self.items))

    def reorder_keys(self, keys):
        """Apply a user-defined queue order and persist it to queue.json."""
        with self.lock:
            by_key = {i.get("key"): i for i in self.items}
            ordered = []
            used = set()
            for key in keys:
                if key in by_key and key not in used:
                    ordered.append(by_key[key])
                    used.add(key)
            # Keep any item the GUI did not know about (e.g. added mid-drag).
            for item in self.items:
                if item.get("key") not in used:
                    ordered.append(item)
            if ordered == self.items:
                return False
            self.items = ordered
            self.save_queue()
            self.cv.notify_all()
            self.emit("queue", len(self.items))
            return True

    def _next_ready(self):
        with self.lock:
            t = time.time()
            for item in self.items:
                if float(item.get("retry_after", 0) or 0) <= t:
                    return item
            return None

    # ------------------------------------------------------------ pause/gates
    def is_paused(self):
        return is_paused(self.paths)

    def set_paused(self, paused):
        try:
            if paused:
                self.paths.paused_flag.parent.mkdir(parents=True, exist_ok=True)
                self.paths.paused_flag.write_text(
                    f"paused {iso_now()}\n", encoding="utf-8")
            else:
                self.paths.paused_flag.unlink(missing_ok=True)
        except OSError as e:
            self.say(f"could not update pause flag: {e}", logging.ERROR)
            return
        self.say("paused - new encodes will wait" if paused
                 else "resumed - encodes may start")
        with self.cv:
            self.cv.notify_all()

    def pause_now(self):
        self.pipe.pause_event.set()
        self.set_paused(True)
        self.pipe.stop_active()
        self.say("pause now: stopping the current encode; it stays queued")

    def wait_until_allowed(self):
        last = None
        while not self.stop_event.is_set():
            if self.is_paused():
                if last != "paused":
                    self.say("encoder paused; scanning continues")
                    last = "paused"
                time.sleep(2)
                continue
            if not in_active_window(self.cfg):
                if last != "window":
                    self.say("outside active hours; no new encode will start")
                    last = "window"
                time.sleep(5)
                continue
            return True
        return False

    # ------------------------------------------------------------ lifecycle
    def start_worker(self):
        if self.worker_started:
            return
        self.worker_started = True
        threading.Thread(target=self.worker, daemon=True,
                         name="zabra-worker").start()

    def start_watch(self):
        if self.watching:
            return
        self.watching = True
        self.watch_stop.clear()
        threading.Thread(target=self._watch, daemon=True,
                         name="zabra-watch").start()
        self.emit("log", "watching watch folders...")
        self.emit("watch", True)

    def stop_watch(self):
        self.watch_stop.set()
        self.watching = False
        self.emit("log", "watch stopped (queue and encoding continue)")
        self.emit("watch", False)

    def toggle_watch(self):
        if self.watching:
            self.stop_watch()
        else:
            self.start_watch()

    def _watch(self):
        """Scan on the configured interval until stopped or shutting down."""
        while (not self.stop_event.is_set()
               and not self.watch_stop.is_set()):
            try:
                self.scan_sync()
            except Exception:
                log.warning("watch scan: %s", traceback.format_exc())
            try:
                interval = float(self.cfg.get("watch_interval_s", 30) or 30)
            except (TypeError, ValueError):
                interval = 30.0
            end = time.time() + max(1.0, interval)
            while (time.time() < end
                   and not self.stop_event.is_set()
                   and not self.watch_stop.is_set()):
                time.sleep(0.5)

    def shutdown(self, fast=False):
        # Save the queue BEFORE stopping the child: on session end there may
        # be only a few seconds before Windows kills the process.
        self.watch_stop.set()
        try:
            self.save_queue()
        except Exception as e:
            log.error("could not save queue during shutdown: %s", e)
        self.stop_event.set()
        self.watching = False
        if fast:
            with self.pipe.proc_lock:
                proc = self.pipe.proc
            terminate_proc_fast(proc)
        else:
            self.pipe.stop_active()
        with self.cv:
            self.cv.notify_all()

    def scan_once(self):
        threading.Thread(target=self.scan_sync, daemon=True,
                         name="zabra-scan").start()

    def scan_sync(self):
        if not self.scan_lock.acquire(blocking=False):
            return
        try:
            self._scan()
        finally:
            self.scan_lock.release()

    def update_config(self, cfg):
        self.cfg = cfg
        self.pipe.cfg = cfg
        with self.cv:
            self.cv.notify_all()

    def is_encoding(self):
        """True while our HandBrakeCLI child is still running (GUI hint only)."""
        with self.pipe.proc_lock:
            proc = self.pipe.proc
        return bool(proc is not None and proc.poll() is None)

    # ------------------------------------------------------------ processing
    def process_next(self, respect_gate=True, block=False):
        while not self.stop_event.is_set():
            item = self._next_ready()
            if item is None:
                if not block:
                    return "empty"
                with self.cv:
                    self.cv.wait(2.0)
                continue
            self.current = item
            try:
                if respect_gate and not self.wait_until_allowed():
                    return "stopped"
                try:
                    result = self.pipe.process(item)
                except Exception:
                    log.error("pipeline crash: %s", traceback.format_exc())
                    result = self.pipe.fail_or_retry(
                        item["key"], item, Path(item.get("src", "") or "."),
                        self.pipe.attempts_for(item["key"], item),
                        "pipeline crash")
                if result in ("success", "failed"):
                    self._remove_item(item)
                elif result == "retry":
                    self._retry_item(item)
                # interrupted: leave it at the front, ready for next run
                return result
            finally:
                self.current = None
                with self.cv:
                    self.cv.notify_all()
        return "stopped"

    def worker(self):
        while not self.stop_event.is_set():
            try:
                self.process_next(respect_gate=True, block=True)
            except Exception:
                log.error("worker crash: %s", traceback.format_exc())
                time.sleep(2)

    # ------------------------------------------------------------ small helpers
    def say(self, msg, level=logging.INFO):
        self.pipe.say(msg, level)

    def _log_skip_once(self, path, reason):
        key = (reason, norm_path(path))
        if key in self.skip_logged:
            return
        self.skip_logged.add(key)
        event(self.paths, "SKIPPED", source=path, note=reason)
        self.emit("log", f"skipped ({reason}): {Path(path).name}")

    def _maybe_roll_dedupe(self):
        window = dedupe_window(current_dedupe_day())
        if window != self._dedupe_window:
            self.clash_logged.clear()
            self.skip_logged.clear()
            self._dedupe_window = window

    def _log_clash(self, path, clean, target=None):
        key = norm_path(path)
        if key in self.clash_logged:
            return
        self.clash_logged.add(key)
        event(self.paths, "CLASH", source=path, destination=target,
              note=f"name already in use: {clean}")
        self.emit("log", f"CLASH: {Path(path).name} -> {clean} (left in place)")
        log.warning("CLASH: %s -> %s", path, clean)

    def _is_ebook_folder(self, folder):
        return is_ebook_folder(folder, self.cfg, self.ebook_cache)

    def _in_ebook_tree(self, folder, scan_root):
        """True if folder, or any parent up to (not incl.) scan_root, is an ebook folder."""
        cur = Path(folder)
        root = Path(scan_root)
        while not is_same_path(cur, root):
            try:
                cur.resolve().relative_to(root.resolve())
            except (OSError, ValueError):
                break
            if self._is_ebook_folder(cur):
                return True
            cur = cur.parent
        return False


    # ------------------------------------------------------------ scanning
    def _scan(self):
        self._maybe_roll_dedupe()
        try:
            self._scan_folders()
        except Exception as e:
            self.emit("log", f"scan error: {e}")
            log.warning("scan: %s", traceback.format_exc())

    def _scan_folders(self):
        folders = self.cfg.get("scan_folders") or []
        if not folders:
            return
        self.ebook_cache.clear()
        min_b = float(self.cfg.get("min_video_mb", 0) or 0) * 1048576
        candidates = []
        for folder in folders:
            root = Path(folder)
            if not root.is_dir():
                self.say(f"scan folder missing: {folder}", logging.WARNING)
                continue
            if is_link_path(root):
                self._log_skip_once(root, "linked watch folder")
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dp = Path(dirpath)
                for d in list(dirnames):
                    if is_link_path(dp / d):
                        self._log_skip_once(dp / d, "linked folder")
                dirnames[:] = [
                    d for d in dirnames
                    if not is_link_path(dp / d)
                    and not is_incomplete_path(dp / d, self.cfg)
                    and not is_sample_path(d)
                ]
                if not is_same_path(dp, root) and self._is_ebook_folder(dp):
                    dirnames[:] = []
                    self._log_skip_once(dp, "ebook folder")
                    continue
                for fn in filenames:
                    p = dp / fn
                    if Path(fn).suffix.lower() not in VIDEO_EXTS:
                        continue
                    if is_sample_path(p):
                        self._log_skip_once(p, "sample")
                        continue
                    if is_incomplete_path(p, self.cfg):
                        continue
                    if self.known_source(p):
                        continue
                    try:
                        if p.stat().st_size < min_b:
                            continue
                    except OSError:
                        continue
                    candidates.append((p, root))

        added = 0
        for p, root in candidates:
            if self.known_source(p):
                continue
            if modified_recently(p) or file_locked_for_write(p):
                self._log_skip_once(p, "recent or locked")
                continue
            if self._queue_source(p, root):
                added += 1
        if added:
            self.say(f"folder scan: queued {added} file(s)")

    def default_scan_root(self):
        for folder in (self.cfg.get("scan_folders") or []):
            p = Path(folder)
            if p.is_dir():
                return p
        return Path((self.cfg.get("scan_folders") or [APP_DIR])[0])


    # ------------------------------------------------------------ prepare/clean
    def _queue_source(self, path, scan_root, key=None):
        path = Path(path)
        if self.known_source(path):
            return False
        if is_incomplete_path(path, self.cfg):
            self._log_skip_once(path, "incomplete")
            return False
        if is_sample_path(path):
            self._log_skip_once(path, "sample")
            return False
        if self._in_ebook_tree(path.parent, scan_root):
            self._log_skip_once(path, "ebook folder")
            return False

        clean = clean_name_for(path, scan_root)
        if not clean:
            self._log_skip_once(path, "no title or year")
            return False

        out = Path(self.cfg["output_dir"]) / (
            sanitize_filename(clean) + output_extension(self.cfg))
        if self._name_in_use(clean, path, scan_root):
            self._log_clash(path, clean, out)
            return False

        prepared, reason = self._prepare_source(path, scan_root, clean)
        if prepared is None:
            if reason == "clash":
                self._log_clash(path, clean, out)
            elif reason == "locked":
                self._log_skip_once(path, "recent or locked")
            else:
                self._log_skip_once(path, reason or "skipped")
            return False

        item = {
            "key": key or ("file:" + str(prepared)),
            "src": str(prepared),
            "clean": clean,
            "name": path.name,
            "attempts": 0,
            "retry_after": 0,
        }
        if not self.enqueue(item):
            return False
        try:
            size = prepared.stat().st_size
        except OSError:
            size = None
        event(self.paths, "QUEUED", source=prepared, destination=out, size_src=size)
        self.say(f"queued: {prepared.name} -> {clean}{output_extension(self.cfg)}")
        return True

    def _name_in_use(self, clean, source_path, scan_root=None):
        """True when the clean name is already used in output, queue or root."""
        name = sanitize_filename(clean).casefold()
        if not name:
            return False
        out = Path(self.cfg["output_dir"])
        if out.is_dir():
            try:
                for p in out.iterdir():
                    if p.is_file() and p.name.casefold().startswith(name + "."):
                        return True
            except OSError:
                pass
        with self.lock:
            for item in self.items:
                if str(item.get("clean", "")).strip().casefold() == name:
                    return True
        root = Path(scan_root) if scan_root else None
        if root is not None and root.is_dir():
            try:
                for p in root.iterdir():
                    if (p.is_file()
                            and p.stem.casefold() == name
                            and not is_same_path(p, source_path)):
                        return True
            except OSError:
                pass
        return False

    def _prepare_source(self, path, scan_root, clean):
        path = Path(path)
        if not self.cfg.get("rename_and_tidy", True):
            return path, None
        scan_root = Path(scan_root or path.parent)
        if modified_recently(path) or file_locked_for_write(path):
            return None, "locked"
        ext = path.suffix.lower() or ".mkv"
        target = scan_root / (sanitize_filename(clean) + ext)
        if is_same_path(path, target):
            return path, None
        if target.exists():
            return None, "clash"
        old_parent = path.parent
        try:
            shutil.move(str(path), str(target))
        except OSError as e:
            log.warning("move failed %s -> %s: %s", path, target, e)
            return None, "locked"
        if path.name.casefold() != target.name.casefold():
            event(self.paths, "RENAMED", source=path, destination=target)
        if not is_same_path(old_parent, scan_root):
            event(self.paths, "MOVED", source=path, destination=target)
        self.say(f"prepared: {path.name} -> {target.name}")
        self._cleanup_folder(old_parent, scan_root)
        return target, None

    _LEFTOVER_EXTS = {".nfo", ".sfv", ".srr", ".md5", ".url", ".txt"}
    _SUBTITLE_EXTS = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt"}

    def _cleanup_folder(self, folder, scan_root):
        """Recycle only known release leftovers; leave every other file alone."""
        folder = Path(folder)
        scan_root = Path(scan_root)
        try:
            rel = folder.resolve().relative_to(scan_root.resolve())
        except (OSError, ValueError):
            log.warning("folder cleanup skipped: %s is outside the watch folder",
                        folder)
            return
        parts = rel.parts
        if not parts:
            return
        top = scan_root / parts[0]
        if (is_same_path(top, scan_root) or is_link_path(top)
                or is_incomplete_path(top, self.cfg)
                or self._in_ebook_tree(top, scan_root)):
            return

        leftovers = []
        try:
            for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
                dp = Path(dirpath)
                for d in list(dirnames):
                    if is_link_path(dp / d):
                        log.warning("folder cleanup skipped %s: linked folder %s",
                                    top, d)
                        return
                dirnames[:] = list(dirnames)
                for fn in filenames:
                    f = dp / fn
                    if is_link_path(f):
                        log.warning("folder cleanup skipped %s: linked file %s",
                                    top, f.name)
                        return
                    suffix = f.suffix.lower()
                    if suffix in VIDEO_EXTS:
                        if not is_sample_path(f):
                            log.warning("folder cleanup skipped %s: real video %s",
                                        top, f.name)
                            return
                        leftovers.append(f)
                    elif suffix in self._SUBTITLE_EXTS:
                        log.warning("folder cleanup skipped %s: subtitle %s",
                                    top, f.name)
                        return
                    elif suffix in self._LEFTOVER_EXTS:
                        leftovers.append(f)
                    else:
                        log.warning("folder cleanup skipped %s: unknown file %s",
                                    top, f.name)
                        return
                    if modified_recently(f) or file_locked_for_write(f):
                        log.warning("folder cleanup skipped %s: recent/locked file %s",
                                    top, f.name)
                        return
        except OSError as e:
            log.warning("folder cleanup scan failed for %s: %s", top, e)
            return

        try:
            root_res = scan_root.resolve()
            for f in leftovers:
                try:
                    f.resolve().relative_to(root_res)
                except (OSError, ValueError):
                    log.warning("folder cleanup skipped: %s resolves outside "
                                "the watch folder", f)
                    continue
                recycle_quiet(f, self.paths, note="release leftover cleanup")
            for dirpath, dirnames, _filenames in os.walk(top, topdown=False,
                                                          followlinks=False):
                dirnames[:] = [d for d in dirnames
                               if not is_link_path(Path(dirpath) / d)]
                rmdir_if_empty(Path(dirpath))
            rmdir_if_empty(top)
        except OSError as e:
            log.warning("folder cleanup failed for %s: %s", top, e)
            return

        cur = top.parent
        try:
            root_res = scan_root.resolve()
        except OSError:
            return
        while True:
            try:
                cur.resolve().relative_to(root_res)
            except (OSError, ValueError):
                break
            if is_same_path(cur, scan_root):
                break
            if not rmdir_if_empty(cur):
                break
            cur = cur.parent


    # ------------------------------------------------------------ manual/retry
    def add_manual(self, path):
        p = Path(path)
        if not p.is_file():
            self.emit("log", f"not a file: {p}")
            return False
        if self.known_source(p):
            self.emit("log", f"already processed/queued: {p.name}")
            return False
        if is_incomplete_path(p, self.cfg):
            self.emit("log", f"refusing Incomplete path: {p}")
            return False
        clean = clean_name_for(p, None)
        if not clean:
            self.emit("log", f"could not build a clean name for: {p.name}")
            return False
        item = {
            "key": "file:" + str(p),
            "src": str(p),
            "clean": clean,
            "name": p.name,
            "attempts": 0,
            "retry_after": 0,
        }
        if self.enqueue(item):
            event(self.paths, "QUEUED", source=p,
                  destination=Path(self.cfg["output_dir"]) / (
                      sanitize_filename(clean) + output_extension(self.cfg)),
                  size_src=p.stat().st_size)
            self.say(f"queued manually: {p.name} -> {clean}{output_extension(self.cfg)}")
            return True
        return False

    def add_folder(self, folder) -> int:
        if not folder:
            self.emit("log", f"not a folder: {folder}")
            return 0
        root = Path(folder)
        if not root.is_dir():
            self.emit("log", f"not a folder: {root}")
            return 0
        if is_incomplete_path(root, self.cfg):
            self.emit("log", f"refusing Incomplete path: {root}")
            return 0

        candidates = []
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda _e: None):
            dp = Path(dirpath)
            dirnames[:] = sorted(
                d for d in dirnames
                if d.lower() != "incomplete"
                and not is_incomplete_path(dp / d, self.cfg)
            )
            for fn in sorted(filenames):
                p = dp / fn
                if p.suffix.lower() not in VIDEO_EXTS:
                    continue
                if is_incomplete_path(p, self.cfg):
                    continue
                candidates.append(p)

        added = 0
        for p in candidates:
            try:
                if self.add_manual(p):
                    added += 1
            except Exception as e:
                log.warning("add_folder failed for %s: %s", p, e)
                self.emit("log", f"could not add {p.name}: {e}")

        if not candidates:
            self.emit("log", f"No video files found in {root}")
        elif added == 0:
            self.emit("log", f"No new video files in {root} ({len(candidates)} already queued or done)")
        else:
            noun = "file" if added == 1 else "files"
            self.emit("log", f"Added {added} {noun} from {root}")
        return added

    def retry_failed(self):
        n = 0
        with self.pipe.state_lock:
            for key, st in list(self.pipe.state.items()):
                if isinstance(st, dict) and st.get("result") in (
                        "failed", "delete_failed", "retry"):
                    del self.pipe.state[key]
                    n += 1
        self.pipe.save_state()
        self._rebuild_seen()
        self.emit("log", f"cleared {n} failed entry/entries - rescanning")
        self.scan_once()

    # ------------------------------------------------------------ stale outputs
    def _cleanup_stale_outputs(self):
        out = Path(self.cfg["output_dir"])
        if not out.is_dir():
            return
        if handbrake_running():
            self.emit("log", "The encoder is running; skipping stale .part cleanup")
            log.info("stale cleanup skipped: HandBrakeCLI is running")
            return
        found = []
        try:
            for ext in (".mkv", ".mp4"):
                found.extend(out.glob("*" + ext + ".part"))
                found.extend(out.glob("*.encoding" + ext))
        except OSError:
            return
        for p in found:
            if p.is_file():
                recycle_quiet(p, self.paths, note="stale partial from an earlier run")


# ---------------------------------------------------------------- event dedupe
def dedupe_window(day):
    """Event window for day D: [D-1 22:00, D 22:00)."""
    end = dt.datetime.combine(day, dt.time(22, 0))
    return end - dt.timedelta(days=1), end


def current_dedupe_day():
    n = now()
    return n.date() if n.hour >= 22 else (n.date() - dt.timedelta(days=1))


def read_events(paths, start, end):
    records = []
    try:
        with open(paths.events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                try:
                    ts = dt.datetime.fromisoformat(str(rec.get("ts", "")))
                except (ValueError, TypeError):
                    continue
                if start <= ts < end:
                    records.append(rec)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("could not read events: %s", e)
    return records


# ---------------------------------------------------------------- selftest
def selftest(paths, cfg):
    print("== Zabra selftest ==")
    fails = 0

    def check(label, got, want):
        nonlocal fails
        ok = got == want
        if not ok:
            fails += 1
        print(f"  {label} {'PASS' if ok else 'FAIL'}: {got!r} (want {want!r})")

    # Branding assets must exist in source, onefile and onedir builds.
    check("icon asset", app_asset("icon.ico").is_file(), True)
    check("logo asset", app_asset("assets/zabra-logo-128.png").is_file(), True)
    if os.environ.get("ZABRA_QT_BRANDING_CHECK") == "1":
        # Optional offscreen QA gate for frozen builds; no UI is shown.
        try:
            from PySide6.QtWidgets import QApplication as _QApplication
            from pyside6_gui import logo_pixmap as _logo_pixmap
            from pyside6_gui import set_app_icon as _set_app_icon
            _qt_app = _QApplication.instance() or _QApplication([])
            check("Qt app icon",
                  _set_app_icon(_qt_app, sys.modules[__name__]), True)
            check("About/wizard logo pixmap",
                  not _logo_pixmap(sys.modules[__name__], 80).isNull(), True)
        except Exception as e:
            check("Qt branding", str(e), "")

    def _season_file(folder, name):
        p = folder / name
        p.write_bytes(b"")
        return p

    movie_cases = [
        ("The Penguin S01E05 2024 1080p MAX WEB-DL x264 DDP5 1 Atmos-ADWeb.mkv",
         "The Penguin 2024 S01E05.mkv"),
        ("Blade.Runner.2049.2017.1080p.BluRay.x264-SPARKS.mkv",
         "Blade Runner 2049 2017.mkv"),
        ("Wonder.Woman.1984.2020.2160p.WEB-DL.mkv",
         "Wonder Woman 1984 2020.mkv"),
        ("1917.2019.1080p.mkv", "1917 2019.mkv"),
        ("2001.A.Space.Odyssey.1968.mkv", "2001 A Space Odyssey 1968.mkv"),
        ("Arn.The.Knight.Templar.2007.Part.1.1080p.mkv",
         "Arn The Knight Templar 2007 Part 1.mkv"),
        ("www.UIndex.org    -    Dead Man Down 2013 1080p AMZN WEB-DL "
         "DDP5 1 H 264-GPRS.mkv", "Dead Man Down 2013.mkv"),
        ("The.Dogs.of.War.1980.1080p.mkv", "The Dogs of War 1980.mkv"),
        ("Raised.By.Wolves.2020.S01E01.1080p.AMZN.WEB-DL.DDP5.1.H.264-NTb.mkv",
         "Raised By Wolves 2020 S01E01.mkv"),
        ("The Chronicles of Narnia Prince Caspian 2008.mp4",
         "The Chronicles of Narnia Prince Caspian 2008.mp4"),
        ("Some.Show.1x04.720p.HDTV.x264-GROUP.mkv", "Some Show S01E04.mkv"),
        ("Some.Show.S01E01E02.1080p.mkv", "Some Show S01E01E02.mkv"),
    ]
    for raw, want in movie_cases:
        got = clean_name_from_name(raw)
        if not got.lower().endswith(Path(want).suffix.lower()) and Path(want).suffix:
            got += Path(raw).suffix.lower()
        check("name", got, want)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        folder = root / "Movie.Name.2010.1080p.BluRay"
        folder.mkdir()
        f = folder / "mn-1080p.mkv"
        f.write_bytes(b"")
        check("folder fallback", clean_name_for(f, root) + ".mkv",
              "Movie Name 2010.mkv")

        season = root / "Game Of Thrones S08 Complete Season 8 720p [MKV]"
        season.mkdir()
        check("season E05", clean_name_for(_season_file(season, "E05.mkv"), root),
              "Game Of Thrones S08E05")
        check("season Episode 6",
              clean_name_for(_season_file(season, "Episode 6.mkv"), root),
              "Game Of Thrones S08E06")
        show2 = root / "Show.S02.1080p"
        show2.mkdir()
        check("season bare 05", clean_name_for(_season_file(show2, "05.mkv"), root),
              "Show S02E05")
        random = root / "Random.Folder"
        random.mkdir()
        check("season no parent skipped",
              clean_name_for(_season_file(random, "E05.mkv"), root), "")

        ebook = root / "Ebook"
        ebook.mkdir()
        (ebook / "book.epub").write_bytes(b"")
        (ebook / "movie.mkv").write_bytes(b"")
        check("ebook folder", is_ebook_folder(ebook, cfg), True)

        inc = root / "Incomplete" / "Partial.Movie.2023.1080p.mkv"
        check("incomplete path", is_incomplete_path(inc, cfg), True)
        check("sample path", is_sample_path(root / "sample.mkv"), True)
        check("sample folder", is_sample_path(root / "Sample" / "x.mkv"), True)

    # --- T3/T4/T5/Incomplete with a fake Recycle Bin (fix 9) ----------------
    bins = []

    def _bin_hook(p):
        p = Path(p)
        target_dir = bins[-1]
        dest = target_dir / f"{len(list(target_dir.iterdir())):03d}_{p.name}"
        shutil.move(str(p), str(dest))

    def _test_paths(root, bin_dir):
        down = root / "Downloads"
        out = root / "Output"
        inc = down / "Incomplete"
        for d in (down, out, inc, bin_dir):
            d.mkdir(parents=True, exist_ok=True)
        c = dict(cfg)
        c.update({
            "output_dir": str(out),
            "scan_folders": [str(down)],
            "incomplete_dir": str(inc),
            "state_path": str(root / "state.json"),
            "log_dir": str(root / "logs"),
            "queue_path": str(root / "queue.json"),
            "events_path": str(root / "events.jsonl"),
            "paused_flag": str(root / "paused.flag"),
            # Tidy tests always use factory defaults, not the user config;
            # recycle is mocked by _bin_hook below.
            "rename_and_tidy": True,
            "remove_original": True,
            "remove_destination": "recycle",
        })
        return c, down, out, inc, bin_dir

    def _old(p):
        t = time.time() - 600
        os.utime(p, (t, t))

    def _video(p):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 1024)
        _old(p)
        return p

    try:
        # T3 + Incomplete
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            c, down, _out, inc, bin_dir = _test_paths(root, bin_dir)
            bins.append(bin_dir)
            platform_ops._RECYCLE_HOOK = _bin_hook
            folder = down / "www.UIndex.org - Some Movie 2011 1080p"
            (folder / "Subs").mkdir(parents=True)
            _video(folder / "Some.Movie.2011.1080p.WEB-DL-GRP.mkv")
            srt = folder / "Some.Movie.2011.1080p.WEB-DL-GRP.srt"
            nfo = folder / "Some.Movie.2011.1080p.WEB-DL-GRP.nfo"
            _video(folder / "sample.mkv")
            sub = folder / "Subs" / "eng.srt"
            for p in (srt, nfo, sub):
                p.write_bytes(b"x" * 32)
                _old(p)
            partial = _video(inc / "Partial.Movie.2023.1080p.mkv")
            partial_stat = (partial.stat().st_size, partial.stat().st_mtime)
            r = Runner(Paths(root / "config.json", c), c, lambda *a: None)
            r._scan_folders()
            check("T3 renamed to root", (down / "Some Movie 2011.mkv").exists(), True)
            check("T3 subtitles/nfo kept", all(p.exists() for p in (srt, nfo, sub)), True)
            check("T3 nothing recycled with unknown files",
                  len(list(bin_dir.iterdir())), 0)
            check("T3 source folder kept", folder.exists(), True)
            check("T3 Incomplete untouched",
                  (partial.stat().st_size, partial.stat().st_mtime) == partial_stat, True)

        # T3b: only release leftovers are tidied.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            c, down, _out, _inc, bin_dir = _test_paths(root, bin_dir)
            bins.append(bin_dir)
            platform_ops._RECYCLE_HOOK = _bin_hook
            folder = down / "Leftovers.Only.2012"
            folder.mkdir(parents=True)
            _video(folder / "Leftovers.Only.2012.mkv")
            leftover = folder / "Leftovers.Only.2012.nfo"
            leftover.write_bytes(b"x" * 32)
            _old(leftover)
            sample = folder / "sample.mkv"
            _video(sample)
            r = Runner(Paths(root / "config.json", c), c, lambda *a: None)
            r._scan_folders()
            check("T3b leftovers recycled", len(list(bin_dir.iterdir())), 2)
            check("T3b folder removed", folder.exists(), False)

        # T4: ebook folder and nested ebook tree
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            c, down, _out, _inc, bin_dir = _test_paths(root, bin_dir)
            bins.append(bin_dir)
            platform_ops._RECYCLE_HOOK = _bin_hook
            ebook = down / "Ebook.Movie.2012"
            ebook.mkdir()
            ebook_video = _video(ebook / "Ebook.Movie.2012.mkv")
            ebook_book = ebook / "book.epub"
            ebook_book.write_bytes(b"book")
            _old(ebook_book)
            pack = down / "Pack"
            inner = pack / "Inner.2012"
            inner.mkdir(parents=True)
            pack_book = pack / "book.pdf"
            pack_book.write_bytes(b"pdf")
            _old(pack_book)
            inner_video = _video(inner / "Inner.2012.mkv")
            watched = [ebook_video, ebook_book, pack_book, inner_video]
            before = [(p.stat().st_size, p.stat().st_mtime) for p in watched]
            r = Runner(Paths(root / "config.json", c), c, lambda *a: None)
            r._scan_folders()
            after = [(p.stat().st_size, p.stat().st_mtime) for p in watched]
            check("T4 ebook trees untouched", after == before, True)
            check("T4 nothing recycled", len(list(bin_dir.iterdir())), 0)

        # T5: clash leaves both files
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            c, down, _out, _inc, bin_dir = _test_paths(root, bin_dir)
            bins.append(bin_dir)
            platform_ops._RECYCLE_HOOK = _bin_hook
            existing = _video(down / "Clash Movie 2018.mkv")
            before = (existing.stat().st_size, existing.stat().st_mtime)
            folder = down / "Clash.Movie.2018.1080p"
            source = _video(folder / "Clash.Movie.2018.1080p.mkv")
            r = Runner(Paths(root / "config.json", c), c, lambda *a: None)
            r._scan_folders()
            clash_events = 0
            with open(r.paths.events_path, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get("event") == "CLASH" and "Clash" in str(rec.get("source", "")):
                        clash_events += 1
            check("T5 existing untouched",
                  (existing.stat().st_size, existing.stat().st_mtime) == before, True)
            check("T5 source left in place", source.exists(), True)
            check("T5 one CLASH", clash_events, 1)
            check("T5 no (2) name", list(down.glob("* (2).mkv")), [])
    finally:
        platform_ops._RECYCLE_HOOK = None

    check("size equal -> encode", size_action(100, 100), "keep_encode")
    check("size smaller -> source", size_action(100, 101), "keep_source")
    check("size bigger -> encode", size_action(101, 100), "keep_encode")

    cli = bundled_cli()
    print(f"  CLI: {cli or 'NOT FOUND'}")
    cli_name = Path(cli).name if cli else ""
    if (not getattr(sys, "frozen", False)
            and cli_name == hb_backend.LEGACY_ENCODER_EXE):
        # Source checkout set up per the README dev instructions: the upstream
        # HandBrakeCLI.exe is still present until build_encoder.ps1 stages the
        # renamed copy. Accept the legacy name here, in dev only; frozen builds
        # must ship ZabraEncoder.exe with the branded FileDescription.
        print("INFO: using HandBrakeCLI.exe (dev, not renamed)")
        check("bundled encoder name (dev legacy)", cli_name,
              hb_backend.LEGACY_ENCODER_EXE)
        print("  encoder FileDescription SKIP (dev legacy): "
              f"{hb_backend.encoder_file_description(cli)!r} "
              f"(want {hb_backend.ENCODER_FILE_DESCRIPTION!r} in packaged builds)")
    else:
        check("bundled encoder name", cli_name, hb_backend.ENCODER_EXE)
        check("encoder FileDescription",
              hb_backend.encoder_file_description(cli),
              hb_backend.ENCODER_FILE_DESCRIPTION)
    ver = cli_version(cli) if cli else ""
    print("  CLI version: " + (ver or "?"))
    if ver != EXPECTED_CLI_VERSION:
        fails += 1
        print(f"  CLI version FAIL: expected {EXPECTED_CLI_VERSION}")

    pe = preset_exists(cfg)
    print(f"  preset: {'PASS' if pe else 'FAIL'} ({preset_path(cfg)})")
    if not pe:
        fails += 1

    print("== selftest done, failures:", fails, "==")
    return fails


# ---------------------------------------------------------------- CLI
def print_emit(kind, *args):
    if kind == "log":
        print("LOG:", args[0])
    elif kind == "row":
        print("ROW:", args[0], args[1] if len(args) > 1 else "")
    elif kind == "toast":
        print("TOAST:", args[0], args[1] if len(args) > 1 else "")


def run_once(paths, cfg, path):
    p = Path(path)
    if not p.is_file():
        print(f"not a file: {p}")
        return 2
    if is_incomplete_path(p, cfg):
        print("refusing to touch the Incomplete folder")
        return 2
    if is_paused(paths):
        print("paused.flag exists - refusing to start a new encode")
        return 2
    if not in_active_window(cfg):
        print("outside active hours - refusing to start a new encode")
        return 2
    clean = clean_name_for(p, None)
    if not clean:
        print("could not build a clean name")
        return 2
    item = {
        "key": "file:" + str(p), "src": str(p), "clean": clean,
        "name": p.name, "attempts": 0, "retry_after": 0,
    }
    pipe = Pipeline(paths, cfg, emit=print_emit, stop_event=threading.Event())
    st = pipe.state.get(item["key"], {})
    item["attempts"] = int(st.get("attempts", 0) or 0)
    result = pipe.process(item)
    print("RESULT:", result)
    return 0 if result == "success" else 1


# ---------------------------------------------------------------- GUI
def build_gui(paths, cfg):
    """Render the Zabra UI with PySide6 (see pyside6_gui.py)."""
    from pyside6_gui import build_gui as _build_gui
    _build_gui(paths, cfg, sys.modules[__name__])


# ---------------------------------------------------------------- main
def resolve_config_path(cli_path=None):
    if cli_path:
        return Path(cli_path).expanduser().resolve()
    env = os.environ.get("ZABRA_CONFIG")
    if env:
        return Path(env).expanduser().resolve()
    local = APP_DIR / "config.json"
    if getattr(sys, "frozen", False) and not (APP_DIR / "portable.flag").exists():
        if local.exists():
            return local  # existing install: keep next-to-exe config
        return Path(os.environ.get("APPDATA", "")) / "Zabra" / "config.json"
    return local


def load_config(config_path):
    cfg = dict(DEFAULT_CONFIG)
    loaded = load_json(config_path, {})
    if isinstance(loaded, dict):
        cfg.update(loaded)
    # Migration: any config value naming the old factory preset still loads.
    for key, value in list(cfg.items()):
        mapped = map_legacy_preset_value(value)
        if mapped is not value:
            cfg[key] = mapped
    cfg.pop("delete_mode", None)  # Recycle Bin only
    cfg.pop("handbrake_cli", None)  # built-in encoder only; old key ignored
    # Missing keys keep today's behaviour: rename, remove, Recycle Bin.
    cfg["rename_and_tidy"] = bool(cfg.get("rename_and_tidy", True))
    cfg["remove_original"] = bool(cfg.get("remove_original", True))
    if cfg.get("remove_destination") not in ("recycle", "folder"):
        cfg["remove_destination"] = "recycle"
    cfg["removed_folder"] = str(cfg.get("removed_folder") or "")
    # Old personal-preset keys are ignored; the factory preset is always used.
    cfg.pop("preset_file", None)
    cfg.pop("preset_name", None)
    cfg["cpu_usage"] = normalize_cpu_usage(cfg.get("cpu_usage"))
    cfg.update(normalize_encode_options(cfg))
    if isinstance(cfg.get("scan_folders"), str):
        cfg["scan_folders"] = [x.strip() for x in cfg["scan_folders"].split(";")
                               if x.strip()]
    if not isinstance(cfg.get("scan_folders"), list):
        cfg["scan_folders"] = list(DEFAULT_CONFIG["scan_folders"])
    return cfg


def set_app_user_model_id():
    """Pin the taskbar icon to Zabra rather than the PyInstaller bootloader."""
    if not IS_WIN:
        return
    try:
        shell32 = ctypes.WinDLL("shell32")
        fn = shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.c_wchar_p]
        fn.restype = ctypes.c_long
        fn("KarmanPrime.Zabra")
    except Exception:
        pass  # branding only; never block startup


LEGACY_MUTEX_NAME = "MovieCanon_SingleInstance"  # migration only


def _mutex_kernel32():
    """kernel32 with explicit mutex prototypes and last-error support."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL,
                                 wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL,
                               wintypes.LPCWSTR]
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


def legacy_app_running():
    """Check (never create) the legacy mutex so both apps never run together."""
    if not IS_WIN:
        return False
    try:
        k32 = _mutex_kernel32()
        handle = k32.OpenMutexW(0x10000000, False, LEGACY_MUTEX_NAME)
        if not handle:
            return False
        k32.CloseHandle(handle)
        return True
    except Exception:
        return False


def warn_legacy_app_running():
    """Show the one-time warning for an interactive legacy-app conflict."""
    msg = ("MovieCanon is still running. Close it (including its taskbar "
           "icon) and then start Zabra again.")
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv)
        from pyside6_gui import set_app_icon
        set_app_icon(app, sys.modules[__name__])
        QMessageBox.warning(None, "Zabra", msg)
    except Exception:
        pass  # branding/dialog failure must not mask the exit code


def main():
    ap = argparse.ArgumentParser(description="Zabra")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--once", metavar="FILE")
    ap.add_argument("--config", metavar="PATH")
    ap.add_argument("--install-autostart", action="store_true",
                    help="create the per-user Startup-folder logon shortcut (no admin)")
    ap.add_argument("--remove-autostart", action="store_true",
                    help="remove the Startup-folder logon shortcut (recycled)")
    ap.add_argument("--autostart", action="store_true",
                    help="start normally (used by the Startup-folder logon shortcut)")
    args = ap.parse_args()
    set_app_user_model_id()

    migrated = migrate_legacy_appdata()
    config_path = resolve_config_path(args.config)
    if not config_path.exists() and not (
            args.selftest or args.once
            or args.install_autostart or args.remove_autostart):
        from wizard import run_wizard
        if not run_wizard(config_path, sys.modules[__name__]):
            print("Setup cancelled; nothing was configured.")
            return
    cfg = load_config(config_path)
    paths = Paths(config_path, cfg)
    setup_logging(paths)
    if migrated:
        log.info("migrated settings from MovieCanon")
    if not (args.selftest or args.once
            or args.install_autostart or args.remove_autostart):
        platform_ops.migrate_legacy_autostart()
    log.info("Zabra starting; config=%s", paths.config_path)

    if args.selftest:
        sys.exit(1 if selftest(paths, cfg) else 0)

    if args.once:
        sys.exit(run_once(paths, cfg, args.once))

    if args.install_autostart:
        ok, msg = install_autostart()
        print(msg or ("OK" if ok else "FAILED"))
        sys.exit(0 if ok else 1)

    if args.remove_autostart:
        ok, msg = remove_autostart()
        print(msg or ("OK" if ok else "FAILED"))
        sys.exit(0 if ok else 1)

    if IS_WIN and legacy_app_running():
        # Migration only: the old app must not share watch folders with Zabra.
        msg = "MovieCanon is still running - close it before starting Zabra"
        log.warning(msg)
        print(msg, file=sys.stderr)
        if not args.autostart:
            warn_legacy_app_running()
        sys.exit(3)
    if IS_WIN:
        k32 = _mutex_kernel32()
        mutex = k32.CreateMutexW(None, False, "Zabra_SingleInstance")
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            if not args.autostart:
                log.warning("Zabra is already running - check the taskbar.")
            return
        _ = mutex

    try:
        build_gui(paths, cfg)
    except Exception:
        err = traceback.format_exc()
        try:
            (paths.log_dir / "crash.log").write_text(err, encoding="utf-8")
        except Exception:
            pass
        try:
            print(err[-1500:], file=sys.stderr)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
