#!/usr/bin/env python3
"""Offscreen tests for the queue drag-handle visual cue.

The handle is a hint only: these tests verify it is painted on the right of
the Status cell for draggable rows, hidden for rows that cannot be dragged
(and for the active encode), never overlaps the status pill, and that the
existing click-hold-drag reordering is unchanged.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_TEMP_DIR = tempfile.TemporaryDirectory(prefix="zabra-handle-test-")
os.environ["APPDATA"] = _TEMP_DIR.name
os.environ["LOCALAPPDATA"] = _TEMP_DIR.name

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QStyleOptionViewItem, QTableWidgetItem, QToolTip,
)

import zabra  # noqa: E402
import pyside6_gui as gui  # noqa: E402

app = QApplication.instance() or QApplication([])
gui.apply_theme(app)

CELL_W, CELL_H = 248, 38


class DragHandleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = gui.QueueTable()
        cls.table.setColumnCount(len(gui.COLS))
        cls.table.setHorizontalHeaderLabels(gui.HEADERS)
        cls.table.setColumnWidth(1, CELL_W)
        cls.table.setSelectionBehavior(
            gui.QAbstractItemView.SelectionBehavior.SelectRows)
        cls.table.resize(1100, 320)
        cls.table.show()
        app.processEvents()

        cls.keys = ("q1", "q2", "q3", "enc", "blocked")
        statuses = ("Queued", "Queued", "Queued", "Encoding: 42%", "Queued")
        for row, (key, status) in enumerate(zip(cls.keys, statuses)):
            cls.table.insertRow(row)
            cls.table.setRowHeight(row, CELL_H)
            for col in range(len(gui.COLS)):
                text = status if col == 1 else (key if col == 0 else "")
                cell = QTableWidgetItem(text)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, key)
                cls.table.setItem(row, col, cell)
        cls.table.drag_blocked = lambda key: key == "blocked"
        cls.received = []
        cls.table.on_reorder = cls.received.append
        app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.table.close()

    # -- geometry ---------------------------------------------------------
    def test_handle_rect_is_right_aligned_and_vertically_centred(self):
        cell = QRect(0, 0, CELL_W, CELL_H)
        rect = gui.drag_handle_rect(cell, 1.0)
        self.assertAlmostEqual(rect.right(), cell.right() - 9)
        self.assertEqual(rect.width(), 12.0)
        self.assertAlmostEqual(rect.center().y(), cell.center().y())
        self.assertGreater(rect.left(), cell.center().x())
        for dpr in (1.0, 1.5, 2.0):
            with self.subTest(dpr=dpr):
                scaled = gui.drag_handle_rect(cell, dpr)
                self.assertAlmostEqual(scaled.width(), 12.0, places=6)
                self.assertLessEqual(
                    abs(scaled.center().y() - cell.center().y()), 0.5 / dpr + 1e-6)
                self.assertAlmostEqual(
                    scaled.right(), cell.right() - 9, places=6)

    # -- painting ---------------------------------------------------------
    def _paint_status(self, row, show_handle, width=CELL_W):
        pix = QPixmap(width, CELL_H)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        option = QStyleOptionViewItem()
        self.table.initViewItemOption(option)
        option.rect = QRect(0, 0, width, CELL_H)
        original = self.table.shows_drag_handle
        if not show_handle:
            self.table.shows_drag_handle = lambda _row: False
        try:
            self.table._delegate.paint(
                painter, option, self.table.model().index(row, 1))
        finally:
            painter.end()
            self.table.shows_drag_handle = original
        return pix.toImage()

    def _handle_pixels(self, row, width=CELL_W):
        """Changed pixels between handle-on and handle-off renders."""
        with_handle = self._paint_status(row, True, width)
        without = self._paint_status(row, False, width)
        # Round caps and antialiasing bleed ~1px past the logical rect.
        grip = gui.drag_handle_rect(QRect(0, 0, width, CELL_H), 1.0)
        grip = grip.adjusted(-2, -2, 2, 2)
        inside = outside = 0
        for y in range(CELL_H):
            for x in range(width):
                if with_handle.pixelColor(x, y) != without.pixelColor(x, y):
                    if grip.left() <= x <= grip.right():
                        inside += 1
                    else:
                        outside += 1
        return inside, outside

    def test_handle_painted_only_for_draggable_idle_rows(self):
        for row, key in enumerate(self.keys):
            with self.subTest(row=row, key=key):
                inside, outside = self._handle_pixels(row)
                if key in ("q1", "q2", "q3"):
                    self.assertGreater(inside, 0)
                    self.assertEqual(outside, 0,
                                     "handle must not touch the status pill")
                else:
                    self.assertEqual((inside, outside), (0, 0),
                                     "no handle on blocked/encoding rows")

    def test_narrow_column_hides_handle_instead_of_overlapping_pill(self):
        self.table.setColumnWidth(1, 84)
        self.addCleanup(self.table.setColumnWidth, 1, CELL_W)
        app.processEvents()
        inside, outside = self._handle_pixels(0, width=84)
        self.assertEqual((inside, outside), (0, 0))
        self.assertTrue(self.table.shows_drag_handle(0),
                        "the row is still draggable; only the hint is hidden")

    # -- cursor and tooltip -----------------------------------------------
    def test_open_hand_cursor_on_draggable_rows_only(self):
        for row, key in enumerate(self.keys):
            with self.subTest(row=row, key=key):
                cell = self.table.visualRect(self.table.model().index(row, 1))
                self.table._update_hover_cursor(cell.center())
                shape = self.table.viewport().cursor().shape()
                if key in ("q1", "q2", "q3", "enc"):
                    self.assertEqual(shape, Qt.CursorShape.OpenHandCursor)
                else:
                    self.assertEqual(shape, Qt.CursorShape.ArrowCursor)
        self.table.viewport().unsetCursor()

    def test_tooltip_only_over_the_handle_area(self):
        cell = self.table.visualRect(self.table.model().index(0, 1))
        grip = gui.drag_handle_rect(cell, self.table.devicePixelRatioF())
        local = QPoint(int(grip.center().x()), int(grip.center().y()))
        global_pos = self.table.viewport().mapToGlobal(local)
        # QHelpEvent takes (type, pos, globalPos) in that order.
        event = QHelpEvent(QEvent.Type.ToolTip, local, global_pos)
        with patch.object(gui.QToolTip, "showText") as show:
            self.assertTrue(self.table.viewportEvent(event))
            show.assert_called_once()
            self.assertEqual(show.call_args.args[1], "Drag to reorder")
        # The encoding row has no handle, so the generic item tooltip path
        # is used instead.
        enc = self.table.visualRect(self.table.model().index(3, 1))
        local2 = QPoint(enc.right() - 9, enc.center().y())
        global2 = self.table.viewport().mapToGlobal(local2)
        event2 = QHelpEvent(QEvent.Type.ToolTip, local2, global2)
        with patch.object(gui.QToolTip, "showText") as show:
            self.table.viewportEvent(event2)
            show.assert_not_called()

    # -- reorder is untouched ---------------------------------------------
    def test_click_hold_drag_reorder_still_works(self):
        self.received.clear()
        table = self.table
        table._dragging = True
        table._drag_row = 0
        table._drag_key = "q1"
        table._press_pos = QPoint(10, 10)
        table._drop_index = 2
        table._last_pointer = QPoint(10, 40)
        table._finish_drag(commit=True)
        self.assertEqual(
            self.received,
            [["q2", "q3", "q1", "enc", "blocked"]],
        )
        self.assertFalse(table.is_dragging())
        self.assertEqual(table.viewport().cursor().shape(),
                         Qt.CursorShape.ArrowCursor)


class QueueTooltipTests(unittest.TestCase):
    """The table-wide tooltip shows only on draggable queued rows."""

    DRAG_TIP = "Drag a row up or down to change the encode order"

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="zabra-tooltip-test-")
        cls.root = Path(cls.temp.name)
        cfg_path = cls.root / "config.json"
        cfg_path.write_text(json.dumps({}), encoding="utf-8")
        cfg = zabra.load_config(cfg_path)
        paths = zabra.Paths(cfg_path, cfg)
        cls.window = gui.MainWindow(paths, cfg, zabra)
        cls.window.show()
        app.processEvents()
        cls.table = cls.window.table

        class Runner:
            # Keys still in the pipeline stay draggable; "done" has left it.
            items = [{"key": "q1"}, {"key": "q2"}, {"key": "enc"}]

            def shutdown(self, fast=False):
                pass

        cls.window.runner = Runner()
        cls.QUEUED_ROWS = (0, 1)
        cls.ENCODING_ROW = 2
        cls.FINISHED_ROW = 3
        cls.NAMES = (
            "queued1.mkv", "queued2.mkv", "encoding.mkv", "finished.mkv")
        rows = (
            ("q1", "Queued"),
            ("q2", "Queued"),
            ("enc", "Encoding: 42%"),
            ("done", "done: kept encode"),
        )
        for row, (key, status) in enumerate(rows):
            cls.window.update_row(
                key, {"name": cls.NAMES[row], "status": status})
        app.processEvents()

    @classmethod
    def tearDownClass(cls):
        QToolTip.hideText()
        cls.window.close()
        cls.temp.cleanup()

    def _tip_event(self, pos):
        viewport = self.table.viewport()
        return QHelpEvent(
            QEvent.Type.ToolTip, QPoint(pos), viewport.mapToGlobal(pos))

    def _cell_tip(self, row, col):
        """Hover the centre of a cell and return whatever tooltip is shown."""
        table = self.table
        cell = table.visualRect(table.model().index(row, col))
        QToolTip.hideText()
        delivered = QApplication.sendEvent(
            table.viewport(), self._tip_event(cell.center()))
        app.processEvents()
        self.assertTrue(delivered, "tooltip event should reach the viewport")
        return QToolTip.text()

    def test_blank_space_swallows_table_tooltip(self):
        table = self.table
        viewport = table.viewport()
        last = table.visualRect(table.model().index(table.rowCount() - 1, 0))
        blank = QPoint(last.center().x(),
                       min(last.bottom() + 10, viewport.rect().bottom() - 2))
        self.assertFalse(table.indexAt(blank).isValid())
        QToolTip.hideText()
        with patch.object(gui.QToolTip, "showText") as show, \
                patch.object(gui.QToolTip, "hideText") as hide:
            accepted = table.viewportEvent(self._tip_event(blank))
            self.assertTrue(accepted)
            hide.assert_called_once_with()
            show.assert_not_called()
        self.assertEqual(QToolTip.text(), "")

    def test_queued_row_still_shows_table_tooltip(self):
        table = self.table
        row = self.QUEUED_ROWS[0]
        # Empty Progress cell: no text of its own and no grip handle.
        cell = table.visualRect(table.model().index(row, 2))
        self.assertTrue(table.indexAt(cell.center()).isValid())
        self.assertEqual(table.item(row, 2).text(), "")
        QToolTip.hideText()
        # Deliver to the viewport so Qt's own fallback path (which uses the
        # table-wide tooltip) runs, just as it does for a real hover.
        delivered = QApplication.sendEvent(
            table.viewport(), self._tip_event(cell.center()))
        app.processEvents()
        self.assertTrue(delivered)
        self.assertEqual(QToolTip.text(), self.DRAG_TIP)

    def test_encoding_row_empty_cell_has_no_drag_tooltip(self):
        col = gui.COLS.index("enc")
        self.assertEqual(self.table.item(self.ENCODING_ROW, col).text(), "")
        text = self._cell_tip(self.ENCODING_ROW, col)
        self.assertEqual(text, "")
        self.assertNotIn(self.DRAG_TIP, text)

    def test_finished_row_empty_cell_has_no_drag_tooltip(self):
        col = gui.COLS.index("saved")
        self.assertEqual(self.table.item(self.FINISHED_ROW, col).text(), "")
        text = self._cell_tip(self.FINISHED_ROW, col)
        self.assertEqual(text, "")
        self.assertNotIn(self.DRAG_TIP, text)

    def test_queued_rows_empty_cells_show_drag_tooltip(self):
        col = gui.COLS.index("progress")
        for row in self.QUEUED_ROWS:
            with self.subTest(row=row):
                self.assertEqual(self.table.item(row, col).text(), "")
                self.assertEqual(self._cell_tip(row, col), self.DRAG_TIP)

    def test_name_cells_keep_their_own_tooltips(self):
        col = gui.COLS.index("name")
        for row, name in enumerate(self.NAMES):
            with self.subTest(row=row, name=name):
                self.assertEqual(self.table.item(row, col).text(), name)
                text = self._cell_tip(row, col)
                self.assertEqual(text, name)
                self.assertNotEqual(text, self.DRAG_TIP)


if __name__ == "__main__":
    unittest.main(verbosity=2)
