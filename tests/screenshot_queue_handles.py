#!/usr/bin/env python3
"""Offscreen screenshot of the queue with 3 queued rows and one encoding row."""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_TEMP_DIR = tempfile.TemporaryDirectory(prefix="zabra-shot-")
os.environ["APPDATA"] = _TEMP_DIR.name
os.environ["LOCALAPPDATA"] = _TEMP_DIR.name

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

import zabra  # noqa: E402
import pyside6_gui as gui  # noqa: E402

app = QApplication.instance() or QApplication([])
gui.apply_theme(app)
gui.set_app_icon(app, zabra)

with tempfile.TemporaryDirectory() as work:
    cfg_path = Path(work) / "config.json"
    cfg_path.write_text(json.dumps({}), encoding="utf-8")
    cfg = zabra.load_config(cfg_path)
    paths = zabra.Paths(cfg_path, cfg)
    window = gui.MainWindow(paths, cfg, zabra)
    window.show()
    app.processEvents()

    rows = (
        ("k-encoding", {
            "name": "Flags of Our Fathers 2006",
            "status": "Encoding: 42%",
            "progress": "42%",
            "orig": "2.1 GB", "enc": "—", "saved": "—",
        }),
        ("k-queued-1", {
            "name": "Raised By Wolves 2020 S01E01",
            "status": "Queued: Raised By Wolves 2020 S01E01",
            "progress": "", "orig": "1.6 GB", "enc": "—", "saved": "—",
        }),
        ("k-queued-2", {
            "name": "The Penguin 2024 S01E05",
            "status": "Queued: The Penguin 2024 S01E05",
            "progress": "", "orig": "3.4 GB", "enc": "—", "saved": "—",
        }),
        ("k-queued-3", {
            "name": "Dead Man Down 2013",
            "status": "Queued: Dead Man Down 2013",
            "progress": "", "orig": "8.1 GB", "enc": "—", "saved": "—",
        }),
    )
    for key, fields in rows:
        window.update_row(key, fields)
    window.queue_lbl.setText("Queue: 4")
    app.processEvents()

    out_dir = Path(os.environ.get("TEMP") or tempfile.gettempdir()) / "zabra-handle"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "queue-handles.png"
    if not window.grab().save(str(out)):
        raise SystemExit("could not save screenshot: " + str(out))
    print("SCREENSHOT:", out)
    window.close()
