#!/usr/bin/env python3
"""Offscreen test: wheel over controls scrolls the page, never changes values."""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QListWidget, QScrollArea, QSlider,
    QWidget,
)

import zabra as api
import pyside6_gui as gui
from wizard import ZabraWizard, collect_config

app = QApplication.instance() or QApplication([])
gui.apply_theme(app)


def wheel_event(delta=-120):
    return QWheelEvent(
        QPointF(8, 8), QPointF(8, 8), QPoint(0, 0), QPoint(0, delta),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False)


def value_of(widget):
    if isinstance(widget, QSlider):
        return widget.value()
    if isinstance(widget, QComboBox):
        return widget.currentIndex()
    if isinstance(widget, QAbstractSpinBox):
        return widget.text()
    return None  # QListWidget selection is not an option value


def wheel_all(widgets, scrollbar=None):
    for widget in widgets:
        before = value_of(widget)
        before_scroll = scrollbar.value() if scrollbar is not None else None
        QApplication.sendEvent(widget, wheel_event())
        assert value_of(widget) == before, (
            type(widget).__name__, before, value_of(widget))
        assert widget.focusPolicy() == Qt.FocusPolicy.StrongFocus
        if scrollbar is not None:
            assert scrollbar.value() != before_scroll, (
                "page did not scroll over", type(widget).__name__)


with tempfile.TemporaryDirectory() as td:
    cfg_path = os.path.join(td, "config.json")
    cfg = api.load_config(cfg_path)
    cfg["scan_folders"] = [td]
    paths = api.Paths(cfg_path, cfg)

    class Runner:
        def is_encoding(self): return False
        def update_config(self, c): pass
        def scan_once(self): pass

    saved = {}
    original_save = api.save_json
    api.save_json = lambda p, d: saved.update(d)

    # ---- Settings ----
    dialog = gui.SettingsDialog(None, paths, cfg, api, Runner(), lambda *a: None)
    dialog.resize(900, 600)
    dialog.show()
    app.processEvents()
    area = dialog.findChild(QScrollArea)
    scrollbar = area.verticalScrollBar()
    assert scrollbar.maximum() > 0, "settings content must be scrollable"
    control_types = (QSlider, QComboBox, QAbstractSpinBox, QListWidget)
    controls = [w for w in dialog.findChildren(QWidget)
                if isinstance(w, control_types) and not w.isHidden()]
    assert any(isinstance(w, QSlider) for w in controls)
    assert any(isinstance(w, QComboBox) for w in controls)
    wheel_all(controls, scrollbar)
    print("Settings: wheel left every value unchanged and scrolled the page",
          f"({len(controls)} controls)")

    # Open combo popup keeps wheel handling (filter must not consume it).
    combo = next(w for w in controls if isinstance(w, QComboBox))
    combo.showPopup()
    app.processEvents()
    if combo.view() is not None and combo.view().isVisible():
        filters = [f for f in app.findChildren(gui.WheelScrollFilter)]
        assert len(filters) == 1, filters
        assert filters[0].eventFilter(combo, wheel_event()) is False
    combo.hidePopup()

    # Click and keyboard still change values.
    slider = next(w for w in controls if isinstance(w, QSlider))
    focus_combo = next(w for w in controls
                       if isinstance(w, QComboBox) and w is not combo)
    slider.setFocus()
    before = slider.value()
    QTest.keyClick(slider, Qt.Key_Right)
    assert slider.value() != before, "keyboard must still move the slider"
    focus_combo.setFocus()
    before = focus_combo.currentIndex()
    QTest.keyClick(focus_combo, Qt.Key_Down)
    assert focus_combo.currentIndex() != before, "keyboard must still change a combo"
    # Clicking still works: combo opens its popup, slider jumps to the click.
    focus_combo.setFocus()
    QTest.mouseClick(focus_combo, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    app.processEvents()
    assert focus_combo.view() is not None and focus_combo.view().isVisible()
    focus_combo.hidePopup()
    slider.setValue(slider.minimum())
    QTest.mouseClick(slider, Qt.MouseButton.LeftButton,
                     pos=QPoint(max(1, slider.width() - 6), slider.height() // 2))
    assert slider.value() > slider.minimum(), "click must still move the slider"

    slider_val, combo_val = slider.value(), focus_combo.currentIndex()

    try:
        dialog.save()
    finally:
        api.save_json = original_save
    assert saved["cpu_usage"] == dialog.cpu_levels[slider_val]
    reloaded = api.load_config(cfg_path)
    reloaded.update(saved)
    dialog2 = gui.SettingsDialog(None, paths, reloaded, api, Runner(),
                                 lambda *a: None)
    assert dialog2.cpu_slider.value() == slider_val
    print("Settings: keyboard edits still save and reload")

    # ---- Wizard ----
    wizard = ZabraWizard(cfg_path, api, existing=reloaded)
    wizard_controls = [w for w in wizard.findChildren(QWidget)
                       if isinstance(w, control_types)]
    assert any(isinstance(w, QAbstractSpinBox) for w in wizard_controls)
    wheel_all(wizard_controls)
    print("Wizard: wheel left every value unchanged",
          f"({len(wizard_controls)} controls)")

    wcombo = wizard.wiz_combos["quality"]
    wcombo.setFocus()
    wcombo.setCurrentIndex(0)
    key_before = wcombo.currentIndex()
    QTest.keyClick(wcombo, Qt.Key_Down)
    assert wcombo.currentIndex() != key_before
    assert collect_config(wizard)["quality"] == wcombo.currentData()
    print("Wizard: keyboard selection still changes and saves options")

print("WHEEL SCROLL QA OK")
