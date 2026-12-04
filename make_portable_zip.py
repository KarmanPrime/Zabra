#!/usr/bin/env python3
"""Build the Zabra portable zip with spec-compliant entry names.

PowerShell 5.1 Compress-Archive writes BACKSLASH separators in zip entry
names, which breaks extraction on macOS/Linux (the ZIP spec requires '/').
This helper uses zipfile + Path.as_posix() and verifies the result.
"""
from __future__ import annotations

import argparse
import zipfile
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", required=True, help="package directory to zip")
    ap.add_argument("--dest", required=True, help="output .zip path")
    ap.add_argument("--flag", action="store_true",
                    help="add portable.flag at the package root inside the zip")
    args = ap.parse_args()
    src = Path(args.source).resolve()
    dest = Path(args.dest).resolve()
    if not src.is_dir():
        raise SystemExit(f"source dir not found: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    root_name = src.name
    count = 0
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as z:
        if args.flag:
            z.writestr(root_name + "/portable.flag", "portable")
        for p in sorted(src.rglob("*")):
            if p.is_file():
                arc = root_name + "/" + p.relative_to(src).as_posix()
                z.write(p, arc)
                count += 1
    with zipfile.ZipFile(dest) as z:
        bad = [n for n in z.namelist() if "\\" in n]
        if bad:
            raise SystemExit(f"backslash entries present: {bad[:3]}")
        if z.testzip() is not None:
            raise SystemExit("CRC check failed")
    print(f"portable zip: {dest} ({count} files"
          f"{' + portable.flag' if args.flag else ''}, {dest.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
