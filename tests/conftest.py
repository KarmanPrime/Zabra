"""Shared pytest configuration.

The GUI test modules are standalone scripts. Several call
``gui.apply_theme(app)`` at import, which also installs the app-wide
wheel-scroll filter, so the theme must be applied exactly once in a shared
pytest process.

Two modules (``test_header_logo.py`` and ``test_window_geometry.py``) assume
the default font metrics they get when run on their own. Under the offscreen
platform the theme stylesheet forces a UI font family that is not installed,
so button metrics grow and those layout/geometry assertions break in a shared
process. Give just those modules the default metrics (clear the stylesheet and
font for the duration of the module) and restore the theme afterwards.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pyside6_gui as _gui  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_original_apply_theme = _gui.apply_theme
_theme_applied = False
_original_font = None

DEFAULT_METRICS_MODULES = {"test_header_logo", "test_window_geometry",
                           "test_all_time_saved", "test_status_pill_position"}


def _apply_theme_once(app):
    global _theme_applied, _original_font
    if _theme_applied:
        return None
    _theme_applied = True
    _original_font = QFont(app.font())
    return _original_apply_theme(app)


_gui.apply_theme = _apply_theme_once


@pytest.fixture(scope="module")
def default_metrics():
    app = QApplication.instance()
    stylesheet = app.styleSheet() if app is not None else ""
    themed_font = QFont(app.font()) if app is not None else QFont()
    if app is not None:
        app.setStyleSheet("")
        app.setFont(QFont(_original_font) if _original_font is not None
                    else QFont(app.font()))
    try:
        yield
    finally:
        if app is not None:
            app.setStyleSheet(stylesheet)
            app.setFont(themed_font)


def pytest_collection_modifyitems(items):
    for item in items:
        if item.module.__name__ in DEFAULT_METRICS_MODULES:
            if "default_metrics" not in item.fixturenames:
                item.fixturenames.append("default_metrics")
