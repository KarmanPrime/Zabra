#!/usr/bin/env python3
"""Offscreen regression test: a file queued at runtime gets a queue-table row.

When another file is already encoding, a newly queued file must appear as a
row in the queue table immediately (not only after the current encode ends).
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_TEMP_DIR = tempfile.TemporaryDirectory(prefix="zabra-queuerows-test-")
os.environ["APPDATA"] = _TEMP_DIR.name
os.environ["LOCALAPPDATA"] = _TEMP_DIR.name

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

import zabra  # noqa: E402
import pyside6_gui as gui  # noqa: E402

app = QApplication.instance() or QApplication([])
gui.apply_theme(app)


class QueueRowsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zabra-qr-")
        self.root = Path(self.temp.name)
        self.watch = self.root / "watch"
        self.watch.mkdir()
        self.removed = self.root / "removed"
        self.removed.mkdir()
        self.output = self.root / "output"
        self.output.mkdir()
        self.incomplete = self.watch / "Incomplete"
        self.incomplete.mkdir()

        self.cfg_path = self.root / "config.json"
        cfg = {
            "output_dir": str(self.output),
            "scan_folders": [str(self.watch)],
            "incomplete_dir": str(self.incomplete),
            "remove_destination": "folder",
            "removed_folder": str(self.removed),
            "auto_watch": False,
        }
        self.cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        self.cfg = zabra.load_config(self.cfg_path)
        self.paths = zabra.Paths(self.cfg_path, self.cfg)

        self.window = gui.MainWindow(self.paths, self.cfg, zabra)
        self.bridge = gui.Bridge()
        self.bridge.sig.connect(self.window.handle_event)
        self.emit = lambda *a: self.bridge.sig.emit(tuple(a))
        self.runner = zabra.Runner(self.paths, self.cfg, self.emit)
        self.window.runner = self.runner
        self.window.emit = self.emit
        app.processEvents()

    def tearDown(self):
        if self.window is not None:
            self.window.runner = None
            self.window.close()
            app.processEvents()
        if getattr(self, "runner", None) is not None:
            try:
                self.runner.stop_event.set()
            except Exception:
                pass
        self.temp.cleanup()

    def _encoding_setup(self):
        """Enqueue item A and mark its row as encoding (simulates an active encode)."""
        src_a = self.root / "a_source.mkv"
        src_a.write_bytes(b"x" * 1024)
        key_a = "file:" + str(src_a)
        item_a = {
            "key": key_a,
            "src": str(src_a),
            "clean": "Movie A",
            "name": src_a.name,
            "attempts": 0,
            "retry_after": 0,
        }
        self.assertTrue(self.runner.enqueue(item_a))
        self.emit("row", key_a, {"name": item_a["clean"], "status": "encoding",
                                 "progress": 75.0})
        for _ in range(5):
            app.processEvents()
        self.assertEqual(self.runner.pending_count(), 1)
        self.assertEqual(self.window.table.rowCount(), 1)
        return key_a

    def test_folder_scan_while_encoding(self):
        key_a = self._encoding_setup()

        target = self.watch / "Rescued.By.Ruby.2022.1080p.WEBRip.x264.mp4"
        target.write_bytes(b"y" * 1024)
        past = time.time() - 3600
        os.utime(target, (past, past))

        self.runner.scan_sync()
        for _ in range(10):
            app.processEvents()

        self.assertEqual(self.runner.pending_count(), 2)
        self.assertEqual(self.window.table.rowCount(), 2)
        self.assertEqual(set(self.window.rows),
                         {i["key"] for i in self.runner.items})

        new_key = [k for k in self.window.rows if k != key_a][0]
        row = self.window.rows[new_key]
        cell = self.window.table.item(row, 1)
        self.assertEqual(gui.status_parts(cell.text())[1], "Queued")

    def test_manual_add_while_encoding(self):
        self._encoding_setup()

        manual = self.root / "Manual.Movie.2021.720p.mp4"
        manual.write_bytes(b"z" * 1024)
        self.assertTrue(self.runner.add_manual(str(manual)))
        for _ in range(10):
            app.processEvents()

        self.assertEqual(self.runner.pending_count(), 2)
        self.assertEqual(self.window.table.rowCount(), 2)
        self.assertEqual(set(self.window.rows),
                         {i["key"] for i in self.runner.items})
        new_key = "file:" + str(manual)
        self.assertIn(new_key, self.window.rows)


if __name__ == "__main__":
    unittest.main(verbosity=2)
