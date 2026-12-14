#!/usr/bin/env python3
"""Offscreen GUI tests for More > Add folder... action."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pyside6_gui  # noqa: E402
import zabra  # noqa: E402
from pyside6_gui import Bridge, MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 128)
    return path


def _add_folder_action(window):
    for action in window.more_btn.menu().actions():
        if action.text() == "Add folder...":
            return action
    raise AssertionError("Add folder... action not found in More menu")


class AddFolderGuiTests(unittest.TestCase):
    def setUp(self):
        self._temps = []
        self._windows = []
        self._runners = []
        self._bridges = []
        self._env_temp = tempfile.TemporaryDirectory(prefix="zabra-addfolder-env-")
        self._temps.append(self._env_temp)
        env_root = Path(self._env_temp.name)
        self._env_patch = patch.dict(os.environ, {
            "APPDATA": str(env_root / "appdata"),
            "LOCALAPPDATA": str(env_root / "localappdata"),
        })
        self._env_patch.start()

    def tearDown(self):
        for window in reversed(self._windows):
            window.runner = None
            window.close()
        app.processEvents()
        for window in self._windows:
            window.deleteLater()
        app.processEvents()
        for runner in self._runners:
            try:
                runner.stop_event.set()
            except Exception:
                pass
        self._bridges.clear()
        self._env_patch.stop()
        for temp in self._temps:
            temp.cleanup()

    def _make_window(self, with_real_runner=True):
        temp = tempfile.TemporaryDirectory(prefix="zabra-addfolder-gui-")
        self._temps.append(temp)
        root = Path(temp.name)
        watch = root / "watch"
        output = root / "output"
        incomplete = watch / "Incomplete"
        removed = root / "removed"
        for d in (watch, output, incomplete, removed):
            d.mkdir(parents=True, exist_ok=True)

        cfg_path = root / "config.json"
        cfg_data = {
            "scan_folders": [str(watch)],
            "output_dir": str(output),
            "incomplete_dir": str(incomplete),
            "remove_destination": "folder",
            "removed_folder": str(removed),
            "auto_watch": False,
        }
        cfg_path.write_text(json.dumps(cfg_data), encoding="utf-8")
        cfg = zabra.load_config(cfg_path)
        paths = zabra.Paths(cfg_path, cfg)

        window = MainWindow(paths, cfg, zabra)
        self._windows.append(window)
        if with_real_runner:
            bridge = Bridge()
            bridge.sig.connect(window.handle_event)
            emit = lambda *args: bridge.sig.emit(tuple(args))
            runner = zabra.Runner(paths, cfg, emit)
            window.runner = runner
            window.emit = emit
            self._bridges.append(bridge)
            self._runners.append(runner)
        window.show()
        app.processEvents()
        return root, window

    def _make_sample_tree(self, root):
        folder = root / "incoming"
        v1 = _touch(folder / "movie1.mkv")
        v2 = _touch(folder / "sub" / "ep.S01E01.mp4")
        v3 = _touch(folder / "sub" / "deeper" / "clip.MKV")
        _touch(folder / "notes.txt")
        _touch(folder / "poster.jpg")
        _touch(folder / "Incomplete" / "partial.mkv")
        _touch(folder / "sub" / "Incomplete" / "x.mkv")
        return folder, [v1, v2, v3]

    def _drain_events(self):
        for _ in range(10):
            app.processEvents()

    def test_more_menu_action_order(self):
        with patch("pyside6_gui.QFileDialog.getExistingDirectory", return_value=""):
            _root, window = self._make_window(with_real_runner=False)
            labels = [a.text() for a in window.more_btn.menu().actions() if a.text()]
            self.assertEqual(
                labels,
                ["Add file...", "Add folder...", "Retry failed", "Open Output"],
            )

    def test_action_calls_dialog_with_window_parent_and_forwards_to_runner(self):
        root, window = self._make_window(with_real_runner=False)
        chosen = str(root / "picked")
        fake_runner = MagicMock()
        window.runner = fake_runner

        with patch("pyside6_gui.QFileDialog.getExistingDirectory",
                   return_value=chosen) as mock_dlg:
            _add_folder_action(window).trigger()
            app.processEvents()

        mock_dlg.assert_called_once()
        self.assertIs(mock_dlg.call_args.args[0], window)
        fake_runner.add_folder.assert_called_once_with(chosen)

    def test_cancelled_dialog_does_nothing(self):
        _root, window = self._make_window(with_real_runner=False)
        fake_runner = MagicMock()
        window.runner = fake_runner

        with patch("pyside6_gui.QFileDialog.getExistingDirectory",
                   return_value="") as mock_dlg:
            _add_folder_action(window).trigger()
            app.processEvents()

        mock_dlg.assert_called_once()
        self.assertIs(mock_dlg.call_args.args[0], window)
        fake_runner.add_folder.assert_not_called()
        self.assertEqual(window.log.toPlainText(), "")
        self.assertEqual(window._last_log, "")

    def test_real_runner_queues_only_supported_videos_and_logs_summary(self):
        root, window = self._make_window(with_real_runner=True)
        folder, expected_videos = self._make_sample_tree(root)

        with patch("pyside6_gui.QFileDialog.getExistingDirectory",
                   return_value=str(folder)) as mock_dlg:
            _add_folder_action(window).trigger()
            self._drain_events()

        mock_dlg.assert_called_once()
        queued_paths = {Path(item["src"]) for item in window.runner.items}
        self.assertEqual(queued_paths, set(expected_videos))
        self.assertEqual(window.runner.pending_count(), 3)

        expected_summary = f"Added 3 files from {folder}"
        self.assertIn(expected_summary, window.log.toPlainText())
        self.assertEqual(window._last_log, expected_summary)

        self.assertEqual(window.table.rowCount(), 3)
        self.assertEqual(set(window.rows), {f"file:{p}" for p in expected_videos})
        self.assertEqual(window.queue_lbl.text(), "Queue: 3")
        for row in range(window.table.rowCount()):
            status_cell = window.table.item(row, 1)
            self.assertIsNotNone(status_cell)
            self.assertEqual(pyside6_gui.status_parts(status_cell.text())[1], "Queued")

    def test_dedupe_second_trigger_adds_nothing_and_preserves_rows(self):
        root, window = self._make_window(with_real_runner=True)
        folder, _expected_videos = self._make_sample_tree(root)

        with patch("pyside6_gui.QFileDialog.getExistingDirectory",
                   return_value=str(folder)):
            _add_folder_action(window).trigger()
            self._drain_events()
            self.assertEqual(window.table.rowCount(), 3)

            _add_folder_action(window).trigger()
            self._drain_events()

        expected_summary = (
            f"No new video files in {folder} (3 already queued or done)"
        )
        self.assertIn(expected_summary, window.log.toPlainText())
        self.assertEqual(window._last_log, expected_summary)
        self.assertEqual(window.runner.pending_count(), 3)
        self.assertEqual(window.table.rowCount(), 3)
        self.assertEqual(window.queue_lbl.text(), "Queue: 3")

    def test_empty_folder_logs_and_adds_no_rows(self):
        root, window = self._make_window(with_real_runner=True)
        empty = root / "empty"
        empty.mkdir()

        with patch("pyside6_gui.QFileDialog.getExistingDirectory",
                   return_value=str(empty)):
            _add_folder_action(window).trigger()
            self._drain_events()

        expected_summary = f"No video files found in {empty}"
        self.assertIn(expected_summary, window.log.toPlainText())
        self.assertEqual(window._last_log, expected_summary)
        self.assertEqual(window.runner.pending_count(), 0)
        self.assertEqual(window.table.rowCount(), 0)
        self.assertEqual(window.queue_lbl.text(), "Queue: 0")

    def test_table_rows_match_add_file_behavior(self):
        root, window = self._make_window(with_real_runner=True)
        single = _touch(root / "solo" / "Single.2022.mkv")
        folder = root / "batch"
        batch_vid = _touch(folder / "Batch.2023.mp4")

        with patch("pyside6_gui.QFileDialog.getOpenFileName",
                   return_value=(str(single), "")), \
                patch("pyside6_gui.QFileDialog.getExistingDirectory",
                      return_value=str(folder)):
            window.add_file()
            self._drain_events()
            self.assertEqual(window.table.rowCount(), 1)

            _add_folder_action(window).trigger()
            self._drain_events()

        self.assertEqual(window.table.rowCount(), 2)
        single_row = window.rows[f"file:{single}"]
        batch_row = window.rows[f"file:{batch_vid}"]
        self.assertEqual(window.table.item(single_row, 0).text(), "Single 2022")
        self.assertEqual(window.table.item(batch_row, 0).text(), "Batch 2023")
        self.assertEqual(
            window.table.item(single_row, 1).text(),
            window.table.item(batch_row, 1).text(),
        )
        self.assertEqual(window.queue_lbl.text(), "Queue: 2")


if __name__ == "__main__":
    unittest.main()
