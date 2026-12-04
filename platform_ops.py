#!/usr/bin/env python3
"""Platform operations seam for Zabra (product plan Task 2.5).

Windows implementations of: Recycle-Bin-only deletion, toast notifications,
and per-user logon autostart. The pipeline calls these through zabra's
re-exports; a future macOS/Linux port swaps this module (e.g. send2trash,
launchd/XDG autostart, notify-send) without touching pipeline logic.

Standard library only. Imports hb_backend for shared basics; never imports
zabra (no circular imports).
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from hb_backend import APP_DIR, IS_WIN, CREATE_NO_WINDOW, app_asset
try:  # Windows-only registry module; tests mock the helper that uses it.
    import winreg
except ImportError:  # pragma: no cover - non-Windows
    winreg = None

log = logging.getLogger("zabra")

# Test-only hook: when set, recycle() calls it instead of PowerShell.  It is
# never set during normal operation.
_RECYCLE_HOOK = None
_DRIVE_FIXED = 3
_KEEP_MSG = "kept: this file can't safely go to the Recycle Bin"

def _kernel32():
    """kernel32 with explicit prototypes: default ctypes calls are undefined."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    k32.GetDriveTypeW.restype = wintypes.UINT
    k32.GetVolumeNameForVolumeMountPointW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    k32.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
    return k32


def system_path(*parts):
    """Absolute path under %SystemRoot%; never resolved through PATH."""
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), *parts)


def powershell_path():
    return system_path("System32", "WindowsPowerShell", "v1.0",
                       "powershell.exe")


def tasklist_path():
    return system_path("System32", "tasklist.exe")


def _drive_kind_and_root(path):
    """Return (GetDriveTypeW value, drive root) for a local path."""
    p = Path(path).resolve()
    root = os.path.splitdrive(str(p))[0] + os.sep
    if not IS_WIN:
        return None, root
    kind = _kernel32().GetDriveTypeW(str(root))
    return int(kind), root


def _volume_guid(root):
    r"""Volume GUID for the drive, e.g. '\\?\Volume{...}\' -> '{...}'."""
    if not IS_WIN:
        return ""
    buf = ctypes.create_unicode_buffer(1024)
    if not _kernel32().GetVolumeNameForVolumeMountPointW(
            str(root), buf, len(buf)):
        return ""
    match = re.search(r"Volume(\{[^}]+\})", buf.value, re.IGNORECASE)
    return match.group(1) if match else ""


def _bin_limits(guid):
    """(NukeOnDelete, MaxCapacity in MB) for the volume, or (None, None)."""
    if not IS_WIN or winreg is None or not guid:
        return None, None
    subkey = ("Software\\Microsoft\\Windows\\CurrentVersion\\"
              "Explorer\\BitBucket\\Volume\\" + guid)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            nuke = int(winreg.QueryValueEx(key, "NukeOnDelete")[0])
            cap = int(winreg.QueryValueEx(key, "MaxCapacity")[0])
        return nuke, cap
    except OSError:
        return None, None


def _can_recycle(path):
    """Only local fixed drives with a usable, large-enough Recycle Bin."""
    p = Path(path)
    if p.is_symlink():
        return False, "symlink"
    try:
        p = p.resolve()
        size = p.stat().st_size
    except OSError:
        return False, "unreadable file"
    text = str(p)
    if text.startswith("\\\\") or text.startswith("//"):
        return False, "network path"
    kind, root = _drive_kind_and_root(p)
    if kind != _DRIVE_FIXED:
        return False, "not a fixed local drive"
    nuke, cap = _bin_limits(_volume_guid(root))
    if nuke is None or cap is None:
        return False, "unknown Recycle Bin settings"
    if nuke:
        return False, "Recycle Bin disabled for this volume"
    cap_bytes = cap * 1024 * 1024  # registry MaxCapacity is in MEGABYTES
    if cap_bytes <= 0 or size >= cap_bytes:
        return False, "file exceeds Recycle Bin capacity"
    return True, ""


def recycle(path):
    """Send one file to the Recycle Bin.  No dialog, no permanent delete."""
    p = Path(path)
    if not p.exists():
        return
    if _RECYCLE_HOOK is not None:
        _RECYCLE_HOOK(p)
        return
    ok, reason = _can_recycle(p)
    if not ok:
        msg = f"{_KEEP_MSG} ({reason})"
        log.warning(msg)
        raise RuntimeError(msg)
    if not IS_WIN:
        raise RuntimeError("Recycle Bin is only available on Windows")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName Microsoft.VisualBasic; "
        "$p = $env:ZABRA_RECYCLE_PATH; "
        "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
        "$p,'OnlyErrorDialogs','SendToRecycleBin'); "
        "if (Test-Path -LiteralPath $p) { throw 'file still exists' }"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    env = os.environ.copy()
    env["ZABRA_RECYCLE_PATH"] = str(p)
    try:
        r = subprocess.run(
            [powershell_path(), "-NoProfile", "-NonInteractive",
             "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
            capture_output=True, text=True, timeout=45,
            creationflags=CREATE_NO_WINDOW, env=env)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("recycle timed out") from e
    if r.returncode != 0 or p.exists():
        detail = (r.stderr or r.stdout or "").strip()[:400]
        raise RuntimeError(f"recycle failed: {detail}")



# Autostart is a per-user Startup-folder shortcut: no administrator rights,
# and it works even where Task Scheduler creation is denied per-user.
STARTUP_DIR = (Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows"
               / "Start Menu" / "Programs" / "Startup")
STARTUP_LINK = STARTUP_DIR / "Zabra.lnk"
LEGACY_STARTUP_LINK = STARTUP_DIR / "MovieCanon.lnk"  # migration only


def autostart_parts():
    """Return (target, arguments) for the logon shortcut."""
    if getattr(sys, "frozen", False):
        return sys.executable, "--autostart"
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    return str(exe), f'"{APP_DIR / "zabra.py"}" --autostart'


def autostart_target():
    target, args = autostart_parts()
    return f'"{target}" {args}'


def _powershell_env(script, extra_env=None):
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [powershell_path(), "-NoProfile", "-NonInteractive",
         "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=30,
        creationflags=CREATE_NO_WINDOW, env=env)


def install_autostart():
    if not IS_WIN:
        return False, "Autostart is only available on Windows"
    try:
        target, args = autostart_parts()
        STARTUP_DIR.mkdir(parents=True, exist_ok=True)
        script = (
            "$ErrorActionPreference = 'Stop'; "
            "$w = New-Object -ComObject WScript.Shell; "
            "$s = $w.CreateShortcut($env:MC_LINK); "
            "$s.TargetPath = $env:MC_TARGET; "
            "$s.Arguments = $env:MC_ARGS; "
            "$s.WorkingDirectory = $env:MC_WORKDIR; "
            "if (Test-Path -LiteralPath $env:MC_ICON) { "
            "  $s.IconLocation = \"$($env:MC_ICON),0\" }; "
            "$s.Description = 'Zabra - starts at logon'; "
            "$s.Save()"
        )
        r = _powershell_env(script, {
            "MC_LINK": str(STARTUP_LINK),
            "MC_TARGET": target,
            "MC_ARGS": args,
            "MC_WORKDIR": str(APP_DIR),
            "MC_ICON": str(app_asset("icon.ico")),
        })
        if r.returncode != 0:
            detail = ((r.stderr or "") + (r.stdout or "")).strip()
            return False, detail or "could not create the Startup shortcut"
        if not STARTUP_LINK.exists():
            return False, "Startup shortcut was not created"
        return True, f"Autostart enabled: {STARTUP_LINK}"
    except Exception as e:
        return False, str(e)


def remove_autostart():
    if not STARTUP_LINK.exists():
        return True, "Autostart is already disabled"
    try:
        recycle(STARTUP_LINK)
        return True, "Autostart disabled (Startup shortcut recycled)"
    except Exception as e:
        return False, str(e)


def _read_startup_link():
    if not STARTUP_LINK.exists():
        return None
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$w = New-Object -ComObject WScript.Shell; "
        "$s = $w.CreateShortcut($env:MC_LINK); "
        "Write-Output ($s.TargetPath + [char]9 + $s.Arguments)"
    )
    try:
        r = _powershell_env(script, {"MC_LINK": str(STARTUP_LINK)})
        if r.returncode != 0:
            return None
        line = (r.stdout or "").strip().splitlines()
        if not line:
            return None
        parts = line[0].split("\t", 1)
        return parts[0], (parts[1] if len(parts) > 1 else "")
    except Exception:
        return None


def autostart_status():
    """Return 'missing', 'ok' or 'wrong_target' for the Startup shortcut."""
    if not IS_WIN:
        return "missing"
    current = _read_startup_link()
    if current is None:
        return "missing"
    target, args = autostart_parts()

    def norm(s):
        return str(s or "").replace('"', "").strip().lower().replace("/", "\\")

    if norm(current[0]) == norm(target) and norm(current[1]) == norm(args):
        return "ok"
    return "wrong_target"


def autostart_installed():
    return autostart_status() == "ok"
def _remove_legacy_link(link):
    """Recycle the old shortcut; never permanently delete it."""
    if not link.exists():
        return True
    try:
        recycle(link)
        return True
    except Exception as e:
        log.warning("could not recycle legacy Startup shortcut %s: %s", link, e)
        return False


def migrate_legacy_autostart():
    """Replace the legacy MovieCanon Startup shortcut with the Zabra one.

    Only called when the old shortcut exists, i.e. autostart was on.
    """
    if not IS_WIN or not LEGACY_STARTUP_LINK.exists():
        return False
    # Create the replacement FIRST: never leave the user without autostart.
    ok, msg = install_autostart()
    if not ok:
        log.warning("could not create Zabra Startup shortcut: %s", msg)
        return False
    return _remove_legacy_link(LEGACY_STARTUP_LINK)

