#!/usr/bin/env python3
"""PySide6 GUI for Zabra.

The pipeline logic stays in zabra.py.  This module only renders the
window and forwards Runner events through a Qt signal so worker threads never
touch widgets directly.

The layout and stylesheet are visual only.  Button actions, settings keys,
credential handling, queue reordering, and file operations are unchanged.
Activity starts collapsed; that is not written into the settings file.
"""
from __future__ import annotations

import base64
import html
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QByteArray, QEasingCurve, QEvent, QLineF, QObject, QPoint, QPointF, QRect,
    QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontDatabase, QFontMetrics, QGuiApplication,
    QHelpEvent, QIcon, QPainter,
    QPainterPath, QPalette, QPen, QPixmap, QTextCharFormat, QTextCursor,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QCheckBox, QComboBox,
    QDialog, QDialogButtonBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar,
    QProxyStyle,
    QPushButton,
    QScrollArea, QSizePolicy, QSlider, QStyledItemDelegate, QStyle,
    QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QTextEdit,
    QToolTip, QVBoxLayout, QWidget,
)

import savings

COLS = ("name", "status", "progress", "orig", "enc", "saved")
HEADERS = ("Name Year", "Status", "Progress", "Original", "Encode", "Saved")


def set_app_icon(app, api):
    """Set the Zabra icon once app-wide so every dialog inherits it."""
    path = api.app_asset("icon.ico")
    if path.is_file():
        app.setWindowIcon(QIcon(str(path)))
    return not app.windowIcon().isNull()


def _ui_pixel_ratio():
    """Screen device pixel ratio, defaulting to 1 when unavailable."""
    try:
        screen = QGuiApplication.primaryScreen()
        return float(screen.devicePixelRatio()) if screen is not None else 1.0
    except Exception:
        return 1.0


def logo_pixmap(api, size=80):
    """Load the bundled PNG at screen pixel density (artwork never edited)."""
    if api is None:
        return QPixmap()
    dpr = _ui_pixel_ratio()
    target = max(1, int(round(size * dpr)))
    names = (("assets/zabra-logo-256.png",) if target > 128
             else ("assets/zabra-logo-128.png",))
    for name in names:
        path = api.app_asset(name)
        if path.is_file():
            pix = QPixmap(str(path))
            if not pix.isNull():
                scaled = pix.scaled(target, target, Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation)
                scaled.setDevicePixelRatio(dpr)
                return scaled
    return QPixmap()

# Near-black surfaces, one accent, and semantic colors.  8px spacing lives in
# the layouts; radii are 8 or 10.
INK = "#E8EAED"
INK_DIM = "#9AA3B2"
MUTED = "#8B93A1"
FAINT = "#5C6573"
ACCENT = "#6C9BFF"
OK = "#3DDC97"
WARN = "#E7B15A"
ERR = "#F07178"
INFO = "#7EB8FF"

UI_FONT = ""
MONO_FONT = ""

# kind -> (text color, rgb for the translucent pill fill)
_STATUS_RGB = {
    "success": (OK, (61, 220, 151)),
    "error": (ERR, (240, 113, 120)),
    "warning": (WARN, (231, 177, 90)),
    "accent": (ACCENT, (108, 155, 255)),
    "info": (INFO, (126, 184, 255)),
    "neutral": ("#C5CAD3", (197, 202, 211)),
}

_SUMMARY_ORDER = (
    ("Queued", "#C5CAD3"),
    ("Encoding", ACCENT),
    ("Starting", ACCENT),
    ("Retry", WARN),
    ("Stopped", WARN),
    ("Clash", WARN),
    ("Done", OK),
    ("Failed", ERR),
    ("Skipped", INFO),
)


def _first_family(candidates):
    try:
        families = list(QFontDatabase.families())
    except Exception:
        families = []
    by_lower = {name.lower(): name for name in families}
    for name in candidates:
        hit = by_lower.get(name.lower())
        if hit:
            return hit
    for name in candidates:
        prefix = name.lower()
        for fam in families:
            if fam.lower().startswith(prefix):
                return fam
    return candidates[-1]


def _choose_fonts():
    """Prefer Segoe UI Variable on Windows, then Inter, then a generic sans."""
    global UI_FONT, MONO_FONT
    UI_FONT = _first_family((
        "Segoe UI Variable Text",
        "Segoe UI Variable",
        "Segoe UI",
        "Inter",
        "Noto Sans",
    ))
    MONO_FONT = _first_family((
        "Cascadia Mono",
        "Cascadia Code",
        "Consolas",
        "JetBrains Mono",
        "DejaVu Sans Mono",
    ))
    return UI_FONT, MONO_FONT


def _fonts():
    if not UI_FONT or not MONO_FONT:
        _choose_fonts()
    return UI_FONT, MONO_FONT


# Lucide "settings" glyph, stroked in the UI ink color. Drawn through Qt's SVG
# renderer so the button icon stays sharp without a font glyph.
_GEAR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="#E8EAED" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round">'
    '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25'
    'a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73'
    'l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73'
    'l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73'
    'V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25'
    'a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73'
    'l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73'
    'l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25'
    'a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/>'
    '<circle cx="12" cy="12" r="3"/>'
    '</svg>'
)


def gear_icon(size=16):
    """QIcon of the embedded gear, rasterized at 2x so it stays crisp."""
    renderer = QSvgRenderer(QByteArray(_GEAR_SVG.encode("utf-8")))
    dpr = 2
    pixmap = QPixmap(size * dpr, size * dpr)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return QIcon(pixmap)


def drag_insertion_order(count, source, drop):
    """Row indexes after moving `source` so it lands in visual slot `drop`."""
    order = [i for i in range(count) if i != source]
    drop = max(0, min(int(drop), len(order)))
    order.insert(drop, source)
    return order


def drag_row_offsets(count, source, drop, height):
    """Pixel delta each row slides so a gap opens at `drop`.

    The dragged row itself stays at 0: its pixels are the floating copy.
    Every other row moves by whole row-strides toward the hole it leaves
    and the hole that opens under the cursor.
    """
    offsets = {}
    for visual, row in enumerate(drag_insertion_order(count, source, drop)):
        if row == source:
            offsets[row] = 0.0
        else:
            offsets[row] = float((visual - row) * height)
    return offsets


# The grip is painted, not a font glyph: three round-capped lines at 1x that
# stay crisp when Qt scales the scene for 150%/200% DPI.  `dpr` is only used
# to snap the edges to device pixels, so the logical size stays constant.
_HANDLE_W = 12.0
_HANDLE_H = 12.0
_HANDLE_PAD = 9.0
_HANDLE_GAP = 8.0


def drag_handle_rect(cell_rect, dpr=1.0):
    """Logical-coordinate grip rect at the far right of a Status cell.

    `cell_rect` and the returned QRectF share one coordinate system.  The
    edges are snapped to whole device pixels so the lines land crisply at
    any platform scale without changing the on-screen size of the grip.
    """
    scale = float(dpr) if dpr else 1.0

    def snap(value):
        return round(value * scale) / scale

    right = snap(float(cell_rect.right()) - _HANDLE_PAD)
    left = snap(right - _HANDLE_W)
    centre = snap(float(cell_rect.center().y()))
    top = snap(centre - _HANDLE_H / 2.0)
    return QRectF(left, top, right - left, _HANDLE_H)


def drag_handle_reserve(dpr=1.0):
    """Logical width reserved at the right of a Status cell for the grip."""
    return round((_HANDLE_W + _HANDLE_PAD + _HANDLE_GAP) * (dpr or 1.0)) / (
        dpr or 1.0)


def _repolish(widget):
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _autostart_label(api):
    status = api.autostart_status()
    if status == "ok":
        return "Autostart: enabled (Startup shortcut)"
    if status == "wrong_target":
        return "Autostart: wrong target (Startup shortcut)"
    return "Autostart: not installed"


def status_parts(text):
    """Split a pipeline status into a badge kind, a short label, and detail.

    The table item keeps the original string.  This only decides how it is
    painted, so reordering still reads the full text back out of the cell.
    """
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        return "neutral", "", ""
    if low.startswith("done"):
        kind, label = "success", "Done"
    elif low.startswith("failed") or low.startswith("fail"):
        kind, label = "error", "Failed"
    elif low.startswith("refused") or low.startswith("missing"):
        kind, label = "error", "Failed"
    elif low.startswith("retry"):
        kind, label = "warning", "Retry"
    elif low.startswith("clash"):
        kind, label = "warning", "Clash"
    elif low.startswith("encoding"):
        kind, label = "accent", "Encoding"
    elif low.startswith("starting"):
        kind, label = "accent", "Starting"
    elif "interrupt" in low:
        kind, label = "warning", "Stopped"
    elif low.startswith("skip"):
        kind, label = "info", "Skipped"
    elif low.startswith("queue"):
        kind, label = "neutral", "Queued"
    else:
        kind = "neutral"
        label = raw.split(":", 1)[0].strip()[:18] or raw[:18]
    detail = ""
    if ":" in raw:
        head, rest = raw.split(":", 1)
        detail = rest.strip()
        if head.lower().startswith(label.lower()):
            extra = head[len(label):].strip(" :-")
            if extra:
                detail = f"{extra}: {detail}" if detail else extra
    elif low.startswith("interrupt"):
        detail = "stays queued" if "queue" in low else ""
    elif label and low.startswith(label.lower()):
        detail = raw[len(label):].strip(" :-")
    return kind, label, detail


def _parse_pct(text):
    text = (text or "").strip().rstrip("%").strip()
    if not text:
        return None
    try:
        return max(0.0, min(100.0, float(text)))
    except ValueError:
        return None


def _log_color(msg):
    text = str(msg).strip()
    low = text.lower()
    if text.startswith("CLASH") or low.startswith("clash"):
        return WARN
    if low.startswith("skipped") or low.startswith("skip "):
        return INFO
    if low.startswith("cleared ") and "failed" in low:
        return MUTED
    if (low.startswith("error") or " error" in low or low.startswith("failed")
            or " failed" in low or "could not" in low or "refused" in low):
        return ERR
    if "kept encode" in low or "kept source" in low:
        return OK
    return MUTED


def _summary_html(table):
    counts = {}
    for row in range(table.rowCount()):
        item = table.item(row, 1)
        _kind, label, _detail = status_parts(item.text() if item else "")
        if not label:
            continue
        counts[label] = counts.get(label, 0) + 1
    parts = []
    seen = set()
    for label, color in _SUMMARY_ORDER:
        n = counts.get(label, 0)
        if not n:
            continue
        seen.add(label)
        parts.append(
            f'<span style="color:{color}">{n}</span>'
            f' <span style="color:{MUTED}">{html.escape(label.lower())}</span>'
        )
    for label, n in counts.items():
        if label in seen:
            continue
        parts.append(
            f'<span style="color:#C5CAD3">{n}</span>'
            f' <span style="color:{MUTED}">{html.escape(label.lower())}</span>'
        )
    return " &nbsp;&middot;&nbsp; ".join(parts)


def build_style(ui_font, mono_font):
    ui = ui_font.replace('"', "")
    mono = mono_font.replace('"', "")
    return f"""
QMainWindow, QDialog, QMessageBox, QWidget#root, QWidget#settingsBody {{
    background: #0E0F12;
    color: {INK};
    font-family: "{ui}";
    font-size: 10pt;
}}
QLabel {{
    background: transparent;
    color: {INK};
    font-family: "{ui}";
}}
QLabel#cardTitle {{
    font-size: 11pt;
    font-weight: 600;
    color: #F4F6F8;
}}
QLabel#fieldLabel {{
    color: {INK_DIM};
    font-size: 9pt;
}}
QLabel#muted {{
    color: {MUTED};
    font-size: 9pt;
}}
QLabel#checkText {{
    color: {INK};
    font-size: 10pt;
}}
QLabel#queueCount {{
    color: {INK};
    font-weight: 600;
    font-size: 10pt;
}}
QLabel#encodeName {{
    color: #C5CAD3;
    font-size: 10pt;
}}
QLabel#progressPct {{
    color: {INK};
    font-weight: 600;
    font-size: 10pt;
}}
QLabel#emptyTitle {{
    color: #F4F6F8;
    font-size: 13pt;
    font-weight: 600;
}}
QLabel#emptyBody {{
    color: {MUTED};
    font-size: 10pt;
}}
QLabel#monoPath {{
    color: #C5CAD3;
    font-family: "{mono}";
    font-size: 9pt;
    background: #0E0F12;
    border: 1px solid #2A2E37;
    border-radius: 8px;
    padding: 6px 10px;
}}
QLabel#autoOk {{ color: {OK}; font-weight: 600; background: transparent; }}
QLabel#autoWarn {{ color: {WARN}; font-weight: 600; background: transparent; }}
QLabel#autoOff {{ color: {INK_DIM}; font-weight: 600; background: transparent; }}
QLabel#pillOk, QLabel#pillErr, QLabel#pillWarn, QLabel#pillOff {{
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 9pt;
    font-weight: 600;
}}
QLabel#pillOk {{
    background: rgba(61, 220, 151, 0.14);
    color: {OK};
    border: 1px solid rgba(61, 220, 151, 0.34);
}}
QLabel#pillErr {{
    background: rgba(240, 113, 120, 0.14);
    color: {ERR};
    border: 1px solid rgba(240, 113, 120, 0.38);
}}
QLabel#pillWarn {{
    background: rgba(231, 177, 90, 0.14);
    color: {WARN};
    border: 1px solid rgba(231, 177, 90, 0.38);
}}
QLabel#pillOff {{
    background: #1E2128;
    color: {INK_DIM};
    border: 1px solid #2A2E37;
}}
QLabel#savedCounter {{
    background: transparent;
    color: {INK};
    font-size: 10pt;
}}
QFrame#card, QFrame#logcard, QFrame#statusbar {{
    background: #16181D;
    border: 1px solid #2A2E37;
    border-radius: 10px;
}}
QFrame#logcard {{
    background: #12141A;
}}
QFrame#vsep {{
    background: #2A2E37;
    border: none;
    max-width: 1px;
}}
QFrame#footer {{
    background: #0E0F12;
    border: none;
    border-top: 1px solid #2A2E37;
}}
QPushButton {{
    background: #1E2128;
    color: {INK};
    border: 1px solid #2A2E37;
    border-radius: 8px;
    padding: 7px 14px;
    font-family: "{ui}";
    font-size: 10pt;
}}
QPushButton:hover {{ background: #262A33; }}
QPushButton:pressed {{ background: #2E3440; }}
QPushButton:disabled {{ color: #6E7787; background: #16181D; }}
QPushButton:default {{
    background: {ACCENT};
    color: #0E0F12;
    border-color: {ACCENT};
    font-weight: 600;
}}
QPushButton#primary {{
    background: {ACCENT};
    color: #0E0F12;
    border: 1px solid {ACCENT};
    border-radius: 8px;
    padding: 7px 16px;
    font-weight: 600;
    min-height: 18px;
}}
QPushButton#primary:hover {{ background: #86B0FF; border-color: #86B0FF; }}
QPushButton#primary:pressed {{ background: #5588EE; border-color: #5588EE; }}
QPushButton#secondary {{
    background: #1E2128;
    color: {INK};
    border: 1px solid #2A2E37;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 500;
    min-height: 18px;
}}
QPushButton#secondary:hover {{ background: #262A33; }}
QPushButton#secondary:pressed {{ background: #2E3440; }}
QPushButton#ghost {{
    background: transparent;
    color: #C5CAD3;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 12px;
    min-height: 18px;
}}
QPushButton#ghost:hover {{
    background: #1E2128;
    border-color: #2A2E37;
    color: {INK};
}}
QPushButton#warn {{
    background: transparent;
    color: {WARN};
    border: 1px solid rgba(231, 177, 90, 0.40);
    border-radius: 8px;
    padding: 7px 12px;
    min-height: 18px;
}}
QPushButton#warn:hover {{ background: rgba(231, 177, 90, 0.12); }}
QPushButton#warn:pressed {{ background: rgba(231, 177, 90, 0.20); }}
QPushButton#watch {{
    background: #1E2128;
    color: {INK_DIM};
    border: 1px solid #2A2E37;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
    min-height: 18px;
}}
QPushButton#watch:hover {{ background: #262A33; }}
QPushButton#watch:checked {{
    background: rgba(61, 220, 151, 0.12);
    color: {OK};
    border: 1px solid rgba(61, 220, 151, 0.40);
}}
QPushButton#watch:checked:hover {{ background: rgba(61, 220, 151, 0.18); }}
QMenu {{
    background: #1E2128;
    color: {INK};
    border: 1px solid #2A2E37;
    border-radius: 8px;
    padding: 6px;
    font-family: "{ui}";
    font-size: 10pt;
}}
QMenu::item {{
    padding: 8px 18px;
    border-radius: 6px;
    background: transparent;
}}
QMenu::item:selected {{ background: #2A3142; }}
QTableWidget {{
    background: #16181D;
    alternate-background-color: #16181D;
    color: {INK};
    border: 1px solid #2A2E37;
    border-radius: 10px;
    gridline-color: transparent;
    selection-background-color: transparent;
    selection-color: {INK};
    outline: none;
    font-family: "{ui}";
    font-size: 10pt;
}}
QTableWidget::item {{
    border: none;
    padding: 0px;
}}
QHeaderView {{
    background: transparent;
    border: none;
}}
QHeaderView::section {{
    background: #1E2128;
    color: {MUTED};
    padding: 0px 12px;
    border: none;
    border-bottom: 1px solid #2A2E37;
    font-size: 9pt;
    font-weight: 600;
}}
QHeaderView::section:first {{
    border-top-left-radius: 9px;
}}
QHeaderView::section:last {{
    border-top-right-radius: 9px;
}}
QProgressBar {{
    border: none;
    border-radius: 4px;
    background: #2A2E37;
    min-height: 8px;
    max-height: 8px;
    text-align: center;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 4px;
}}
QTextEdit#log {{
    background: transparent;
    color: {MUTED};
    border: none;
    border-top: 1px solid #2A2E37;
    font-family: "{mono}";
    font-size: 9pt;
    padding: 8px 12px;
    selection-background-color: #243044;
    selection-color: {INK};
}}
QLineEdit {{
    background: #0E0F12;
    color: {INK};
    border: 1px solid #2A2E37;
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 18px;
    font-family: "{ui}";
    font-size: 10pt;
    selection-background-color: {ACCENT};
    selection-color: #0E0F12;
}}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled {{ color: #6E7787; }}
QCheckBox {{
    color: {INK};
    spacing: 8px;
    background: transparent;
    font-size: 10pt;
    margin: 0px;
    padding: 0px;
}}
/* Geometry is pinned in ThemeStyle.pixelMetric/subElementRect so the
   stylesheet painter never takes over the custom checked-state artwork. */
QSlider {{ background: transparent; }}
QSlider::groove:horizontal {{
    background: #2A2E37;
    height: 6px;
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::add-page:horizontal {{ background: #2A2E37; border-radius: 3px; }}
QSlider::handle:horizontal {{
    background: {INK};
    border: 1px solid {ACCENT};
    width: 12px;
    margin: -5px 0px;
    border-radius: 7px;
}}
QComboBox {{
    background: #16181D;
    color: {INK};
    border: 1px solid #2A2E37;
    border-radius: 6px;
    padding: 4px 6px;
    min-height: 22px;
}}
QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    background: #16181D;
    color: {INK};
    border: 1px solid #2A2E37;
    selection-background-color: {ACCENT};
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 2px 4px 0px;
}}
QScrollBar::handle:vertical {{
    background: #2E3440;
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: #3A4150; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; background: none; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0px 4px 2px 4px;
}}
QScrollBar::handle:horizontal {{
    background: #2E3440;
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{ background: #3A4150; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; background: none; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}
QToolTip {{
    background: #1E2128;
    color: {INK};
    border: 1px solid #2A2E37;
    padding: 6px 8px;
    border-radius: 6px;
}}
"""


class ThemeStyle(QProxyStyle):
    """Fusion with a visible dark-theme checkbox.  Everything else is stock."""

    def pixelMetric(self, metric, option=None, widget=None):
        # Reserve the same square for the indicator with or without a style sheet.
        if metric in (QStyle.PixelMetric.PM_IndicatorWidth,
                      QStyle.PixelMetric.PM_IndicatorHeight):
            return 16
        return super().pixelMetric(metric, option, widget)

    def subElementRect(self, element, option, widget=None):
        rect = super().subElementRect(element, option, widget)
        if element == QStyle.SubElement.SE_CheckBoxIndicator:
            # Always a square, anchored at the widget's left edge (no negative
            # offsets that could push the box under a card border).
            side = 16
            return QRect(rect.left(), rect.center().y() - side // 2, side, side)
        return rect

    def drawPrimitive(self, element, option, painter, widget=None):
        if element != QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            super().drawPrimitive(element, option, painter, widget)
            return
        rect = QRectF(option.rect)
        side = min(rect.width(), rect.height())
        if side <= 0:
            return
        # Draw inside the rect Qt reserved for the indicator.  The 1.3px pen
        # needs a half-pen inset so no side of the square is clipped.
        box = QRectF(rect.left() + 0.65,
                     rect.top() + (rect.height() - side) / 2 + 0.65,
                     side - 1.3, side - 1.3)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        checked = bool(option.state & QStyle.StateFlag.State_On)
        painter.setPen(QPen(QColor(ACCENT if checked else "#8B95A7"), 1.3))
        painter.setBrush(QColor(ACCENT if checked else "#0E0F12"))
        painter.drawRoundedRect(box, 3.5, 3.5)
        if checked:
            painter.setPen(QPen(
                QColor("#0E0F12"), 1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin))
            s = box.width()
            path = QPainterPath()
            path.moveTo(box.left() + s * 0.26, box.center().y() + s * 0.02)
            path.lineTo(box.center().x() - s * 0.03, box.top() + s * 0.72)
            path.lineTo(box.right() - s * 0.23, box.top() + s * 0.31)
            painter.drawPath(path)
        painter.restore()


class WheelScrollFilter(QObject):
    """One app-level filter: wheel scrolls the page, never a control.

    Sliders, combos, spin boxes and time edits are set to StrongFocus (hover
    cannot focus them) and their wheel events are forwarded to the nearest
    scroll area. An open combo popup keeps its own wheel handling. Clicking
    and keyboard editing are untouched.
    """

    WHEEL_CONTROLS = (QSlider, QComboBox, QAbstractSpinBox, QListWidget)

    def __init__(self, app):
        super().__init__(app)
        app.installEventFilter(self)

    def eventFilter(self, obj, event):
        if not isinstance(obj, self.WHEEL_CONTROLS):
            return False
        if obj.focusPolicy() != Qt.FocusPolicy.StrongFocus:
            obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if event.type() != QEvent.Type.Wheel:
            return False
        if (isinstance(obj, QComboBox) and obj.view() is not None
                and obj.view().isVisible()):
            return False  # wheel inside an open dropdown scrolls its list
        viewport = self._scroll_viewport(obj)
        if viewport is not None:
            QApplication.sendEvent(viewport, event)
        return True

    @staticmethod
    def _scroll_viewport(widget):
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                return parent.viewport() or parent
            parent = parent.parentWidget()
        return None


def apply_theme(app):
    """Install the dark Fusion theme.  Called once when the real app starts."""
    app.setStyle(ThemeStyle("Fusion"))
    ui, mono = _choose_fonts()
    app.setStyleSheet(build_style(ui, mono))
    font = QFont(ui)
    font.setPointSize(10)
    app.setFont(font)
    pal = app.palette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0E0F12"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(INK))
    pal.setColor(QPalette.ColorRole.Base, QColor("#0E0F12"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#16181D"))
    pal.setColor(QPalette.ColorRole.Text, QColor(INK))
    pal.setColor(QPalette.ColorRole.Button, QColor("#1E2128"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(INK))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#0E0F12"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1E2128"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(INK))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#6E7787"))
    app.setPalette(pal)
    if not app.property("_mcWheelFilter"):
        WheelScrollFilter(app)  # parented to app; stays alive for the session
        app.setProperty("_mcWheelFilter", True)
    return ui, mono


class Bridge(QObject):
    """Carries Runner events from worker threads into the Qt GUI thread."""
    sig = Signal(tuple)


class QueueDelegate(QStyledItemDelegate):
    """Paints status badges and inline progress without changing item text."""

    def __init__(self, table):
        super().__init__(table)
        self.table = table
        self._offsets = {}
        self._anim = None
        self._anim_from = {}
        self._anim_to = {}

    def offset_for(self, row):
        return self._offsets.get(row, 0.0)

    def clear_offsets(self):
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        self._offsets.clear()
        self._anim_from = {}
        self._anim_to = {}

    def animate_offsets(self, targets):
        """Slide each row to `targets` (row -> pixels) over ~180ms ease-out."""
        targets = {int(row): float(dy) for row, dy in targets.items()}
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        start = {}
        for row in set(self._offsets) | set(targets):
            start[row] = float(self._offsets.get(row, 0.0))
            targets.setdefault(row, 0.0)
        self._anim_from = start
        self._anim_to = targets
        if all(abs(start[row] - targets[row]) < 0.5 for row in start):
            self._offsets = dict(targets)
            overlay = getattr(self.table, "_overlay", None)
            if overlay is not None:
                overlay.update()
            return
        anim = QVariantAnimation(self)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(self._on_offset_tick)
        anim.start()
        self._anim = anim

    def _on_offset_tick(self, value):
        if self._anim is None:
            return
        t = float(value)
        for row, start in self._anim_from.items():
            end = self._anim_to.get(row, 0.0)
            self._offsets[row] = start + (end - start) * t
        overlay = getattr(self.table, "_overlay", None)
        if overlay is not None:
            overlay.update()

    def paint(self, painter, option, index):
        table = self.table
        dragging = table.is_dragging()
        overlay = bool(table.overlay_pass)
        snapshot = bool(table.snapshot_pass)
        # The real cells stay a flat canvas while the overlay paints the
        # sliding rows. The snapshot pass is the floating copy, unshifted.
        if dragging and not overlay and not snapshot:
            painter.fillRect(option.rect, QColor("#16181D"))
            return
        dy = int(round(self.offset_for(index.row()))) if overlay else 0
        painter.save()
        if dy:
            painter.translate(0, dy)
        painter.setClipRect(option.rect)
        row = index.row()
        col = index.column()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = getattr(self.table, "_hover_row", -1) == row
        if selected:
            bg = QColor("#243044")
        elif hover:
            bg = QColor("#1C2028")
        elif row % 2 == 1:
            bg = QColor("#13151A")
        else:
            bg = QColor("#16181D")
        painter.fillRect(option.rect, bg)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if col == 1:
            self._paint_status(painter, option, index)
        elif col == 2:
            self._paint_progress(painter, option, index)
        else:
            self._paint_text(painter, option, index)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QColor("#22262E"))
        y = option.rect.bottom()
        painter.drawLine(option.rect.left(), y, option.rect.right(), y)
        painter.restore()

    def _paint_text(self, painter, option, index):
        raw = index.data(Qt.ItemDataRole.DisplayRole)
        text = "" if raw is None else str(raw)
        col = index.column()
        rect = option.rect.adjusted(12, 0, -12, 0)
        font = QFont(option.font)
        painter.setFont(font)
        if col == 0:
            color = QColor(INK)
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        else:
            color = QColor("#C5CAD3") if text else QColor("#3A4150")
            align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            if not text:
                text = "—"
        painter.setPen(color)
        elided = QFontMetrics(font).elidedText(
            text, Qt.TextElideMode.ElideRight, max(0, rect.width()))
        painter.drawText(rect, align, elided)

    def _pill_font(self, option):
        font = QFont(option.font)
        font.setPointSizeF(8.5)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _paint_status(self, painter, option, index):
        raw = index.data(Qt.ItemDataRole.DisplayRole)
        kind, label, detail = status_parts("" if raw is None else str(raw))
        if not label:
            return
        color, rgb = _STATUS_RGB.get(kind, _STATUS_RGB["neutral"])
        rect = option.rect
        dpr = self.table.devicePixelRatioF()
        # Reserve the grip's slot before laying out the pill and detail, so a
        # narrow Status column can never let them overlap the handle.
        show_handle = self.table.shows_drag_handle(index.row())
        right_limit = rect.right() - (
            drag_handle_reserve(dpr) if show_handle else 10)
        font = self._pill_font(option)
        fm = QFontMetrics(font)
        pill_w = fm.horizontalAdvance(label) + 16
        pill_h = 20
        if show_handle and rect.left() + 12 + pill_w > right_limit:
            # Not enough room for both: hide the hint rather than overlap.
            show_handle = False
            right_limit = rect.right() - 10
        pill_left = rect.left() + 12
        pill = QRect(pill_left, rect.center().y() - pill_h // 2,
                     min(pill_w, max(0, right_limit - pill_left)), pill_h)
        painter.setPen(QPen(QColor(rgb[0], rgb[1], rgb[2], 90)))
        painter.setBrush(QColor(rgb[0], rgb[1], rgb[2], 36))
        painter.drawRoundedRect(pill, 10, 10)
        painter.setPen(QColor(color))
        painter.setFont(font)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)
        if detail:
            painter.setFont(option.font)
            painter.setPen(QColor(INK_DIM))
            left = pill.right() + 8
            drect = QRect(left, rect.top(), max(0, right_limit - left),
                          rect.height())
            if drect.width() >= 12:
                elided = QFontMetrics(option.font).elidedText(
                    detail, Qt.TextElideMode.ElideRight, drect.width())
                painter.drawText(
                    drect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    elided)
        if show_handle:
            self._paint_drag_handle(painter, rect, index.row(), dpr)

    def _paint_drag_handle(self, painter, cell_rect, row, dpr=1.0):
        """Three muted, round-capped lines at the right of a Status cell."""
        rect = drag_handle_rect(cell_rect, dpr)
        hovered = (self.table._hover_row == row
                   or getattr(self.table, "_handle_hover_row", -1) == row)
        color = QColor(MUTED)
        color.setAlpha(210 if hovered else 120)
        pen = QPen(color, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        mid = rect.center().y()
        for dy in (-3.0, 0.0, 3.0):
            painter.drawLine(QLineF(rect.left(), mid + dy,
                                    rect.right(), mid + dy))

    def _paint_progress(self, painter, option, index):
        raw = index.data(Qt.ItemDataRole.DisplayRole)
        pct = _parse_pct("" if raw is None else str(raw))
        rect = option.rect
        font = QFont(option.font)
        fm = QFontMetrics(font)
        label = "" if pct is None else f"{int(round(pct))}%"
        # Always reserve the percent column so the bars line up down the row.
        label_w = fm.horizontalAdvance("100%") + 2
        bar_h = 6
        left_pad = 12
        right_pad = 12
        gap = 8
        bar_w = rect.width() - left_pad - right_pad - gap - label_w
        bar = QRect(
            rect.left() + left_pad,
            rect.center().y() - bar_h // 2,
            max(8, bar_w),
            bar_h,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2A2E37"))
        painter.drawRoundedRect(bar, 3, 3)
        if pct is not None and pct > 0:
            if pct >= 100:
                chunk_w = bar.width()
                painter.setBrush(QColor(OK))
            else:
                chunk_w = max(4, int(bar.width() * (pct / 100.0)))
                painter.setBrush(QColor(ACCENT))
            chunk = QRect(bar.left(), bar.top(), min(bar.width(), chunk_w), bar.height())
            painter.drawRoundedRect(chunk, 3, 3)
        if label:
            painter.setPen(QColor("#C5CAD3"))
            painter.setFont(font)
            lrect = QRect(bar.right() + gap, rect.top(), label_w, rect.height())
            painter.drawText(
                lrect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)


class ActivityHeader(QWidget):
    """The Activity title row. The whole row toggles the log.

    Chevron points right while collapsed and down while open. A small count
    appears only for lines that arrived while the log was closed.
    """

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("activityHeader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._open = False
        self._hover = False
        self._unread = 0
        self._preview = ""
        self._right_reserved = 0
        self.setToolTip("Show activity")

    def set_state(self, open_, unread, preview):
        self._open = bool(open_)
        self._unread = max(0, int(unread))
        self._preview = preview or ""
        if self._open:
            tip = "Hide activity"
        elif self._unread:
            tip = f"Show activity ({self._unread} new)"
        else:
            tip = "Show activity"
        self.setToolTip(tip)
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.pos())):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 14))
            painter.drawRoundedRect(self.rect().adjusted(2, 1, -2, -1), 8, 8)
        chevron = QRect(10, 0, 14, self.height())
        color = QColor(INK if self._hover else INK_DIM)
        self._paint_chevron(painter, chevron, self._open, color)

        title_font = QFont(self.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(INK))
        fm = QFontMetrics(title_font)
        title = "Activity"
        title_w = fm.horizontalAdvance(title)
        title_x = chevron.right() + 2
        painter.drawText(
            QRect(title_x, 0, title_w + 2, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title)
        x = title_x + title_w + 10
        if not self._open and self._unread > 0:
            x = self._paint_badge(painter, x)
        if not self._open and self._preview:
            preview_font = QFont(self.font())
            preview_font.setPointSize(9)
            painter.setFont(preview_font)
            painter.setPen(QColor(MUTED))
            avail = self.width() - x - 12 - self._right_reserved
            if avail > 24:
                elided = QFontMetrics(preview_font).elidedText(
                    self._preview, Qt.TextElideMode.ElideRight, avail)
                painter.drawText(
                    QRect(x, 0, avail, self.height()),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    elided)
        painter.end()

    def _paint_badge(self, painter, x):
        badge = "99+" if self._unread > 99 else str(self._unread)
        font = QFont(self.font())
        font.setPointSizeF(8)
        font.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetrics(font)
        width = fm.horizontalAdvance(badge) + 12
        height = 16
        rect = QRect(x, (self.height() - height) // 2, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(108, 155, 255, 40))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setFont(font)
        painter.setPen(QColor(ACCENT))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, badge)
        return rect.right() + 10

    def _paint_chevron(self, painter, box, open_, color):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx = box.center().x() + 0.5
        cy = box.center().y() + 0.5
        path = QPainterPath()
        if open_:
            path.moveTo(cx - 4.2, cy - 1.8)
            path.lineTo(cx, cy + 2.4)
            path.lineTo(cx + 4.2, cy - 1.8)
        else:
            path.moveTo(cx - 1.8, cy - 4.2)
            path.lineTo(cx + 2.6, cy)
            path.lineTo(cx - 1.8, cy + 4.2)
        painter.drawPath(path)
        painter.restore()


class FloatingRow(QWidget):
    """Lifted, slightly scaled copy of the row under the cursor."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._pixmap = QPixmap()
        self.pad = 18
        # Narrower than the row so the drop slot stays visible beside it,
        # and a touch taller so the copy feels lifted rather than flat.
        self.inset_x = 22
        self.scale_y = 1.06

    def pixmap_is_null(self):
        return self._pixmap.isNull()

    def set_pixmap(self, pixmap):
        self._pixmap = pixmap
        if pixmap.isNull():
            return
        card_w, card_h = self.card_size()
        self.setFixedSize(int(round(card_w)) + self.pad * 2,
                          int(round(card_h)) + self.pad * 2)
        self.update()

    def card_size(self):
        if self._pixmap.isNull():
            return 0.0, 0.0
        return (max(40.0, self._pixmap.width() - self.inset_x * 2),
                self._pixmap.height() * self.scale_y)

    def card_origin(self):
        width, height = self.card_size()
        return (self.width() - width) / 2.0, (self.height() - height) / 2.0

    def paintEvent(self, _event):
        if self._pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width, height = self.card_size()
        card = QRectF((self.width() - width) / 2.0,
                      (self.height() - height) / 2.0, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        for grow, alpha, dy in ((11, 55, 11), (6, 90, 6), (2.5, 120, 3)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(
                card.adjusted(-grow, dy, grow, dy + grow), 12, 12)
        path = QPainterPath()
        path.addRoundedRect(card, 8, 8)
        painter.setClipPath(path)
        painter.setOpacity(0.96)
        painter.drawPixmap(card, self._pixmap, QRectF(self._pixmap.rect()))
        painter.setClipping(False)
        painter.setOpacity(1.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        painter.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        painter.end()


class QueueDragOverlay(QWidget):
    """Covers the viewport while a row is lifted. Rows slide underneath it."""

    def __init__(self, table):
        super().__init__(table.viewport())
        self.table = table
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.table.paint_drag_frame(painter)
        painter.end()


class QueueTable(QTableWidget):
    """Queue table with animated click-hold-drag reordering.

    Qt's InternalMove is not used: it rearranges cells on its own and can
    leave the visible text out of sync with the key map. Press, move, and
    release stay on this view. While the button is down the grabbed row is a
    floating overlay and the delegate slides every other row to open a gap.
    On release the new key order is handed to MainWindow, which asks the
    runner to persist it and rebuilds the table from that result.
    """

    _DRAG_SLOP = 12
    _LIFT = 8
    _SCROLL_EDGE = 42

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_reorder = None
        # Optional (key) -> bool. True means the backend would not keep this
        # row where a drop shows it, so the row cannot be picked up.
        self.drag_blocked = None
        self.overlay_pass = False
        self.snapshot_pass = False
        self._drag_key = None
        self._drag_row = -1
        self._press_pos = None
        self._dragging = False
        self._drop_index = -1
        self._grab_dy = 0
        self._last_pointer = None
        self._hover_row = -1
        self._handle_hover_row = -1
        self._overlay = None
        self._float = None
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setDragEnabled(False)
        self.setAcceptDrops(False)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self._delegate = QueueDelegate(self)
        self.setItemDelegate(self._delegate)
        self._autoscroll = QTimer(self)
        self._autoscroll.setInterval(70)
        self._autoscroll.timeout.connect(self._autoscroll_tick)
        self.verticalScrollBar().valueChanged.connect(self._on_drag_scroll)
        self.horizontalScrollBar().valueChanged.connect(self._on_hscroll)
        self._empty = QWidget(self.viewport())
        self._empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        empty_lay = QVBoxLayout(self._empty)
        empty_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lay.setSpacing(6)
        title = QLabel("Nothing queued")
        title.setObjectName("emptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body = QLabel("Finished downloads and files you add will show up here.")
        body.setObjectName("emptyBody")
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setWordWrap(True)
        body.setMinimumWidth(460)
        empty_lay.addWidget(title)
        empty_lay.addWidget(body)
        self._empty.setVisible(False)

    def is_dragging(self):
        return self._dragging

    def refresh_empty(self):
        show = self.rowCount() == 0
        self._empty.setVisible(show)
        if show:
            self._place_empty()

    def _place_empty(self):
        vp = self.viewport()
        self._empty.setGeometry(0, 0, vp.width(), vp.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_empty()
        if self._overlay is not None:
            self._overlay.setGeometry(self.viewport().rect())
        if self._dragging and self._float is not None and self._drag_row >= 0:
            self._float.set_pixmap(self._render_row_pixmap(self._drag_row))
            self._position_float(self._pointer())

    def hideEvent(self, event):
        self.cancel_drag()
        super().hideEvent(event)

    def viewportEvent(self, event):
        if (event.type() == QEvent.Type.ToolTip
                and isinstance(event, QHelpEvent)):
            pos = self.viewport().mapFromGlobal(event.globalPos())
            index = self.indexAt(pos)
            if (index.isValid() and index.column() == 1
                    and self.shows_drag_handle(index.row())):
                cell = self.visualRect(index)
                grip = drag_handle_rect(cell, self.devicePixelRatioF())
                if grip.contains(QPointF(pos)):
                    QToolTip.showText(event.globalPos(), "Drag to reorder", self)
                    return True
            if not index.isValid():
                QToolTip.hideText()
                return True
            item = self.item(index.row(), index.column())
            if (not self.shows_drag_handle(index.row())
                    and (item is None or not item.toolTip())):
                QToolTip.hideText()
                return True
        if (event.type() == QEvent.Type.Leave and self._hover_row != -1
                and not self._dragging):
            self._hover_row = -1
            self._handle_hover_row = -1
            self.viewport().unsetCursor()
            self.viewport().update()
        return super().viewportEvent(event)

    def keyPressEvent(self, event):
        if self._dragging and event.key() == Qt.Key.Key_Escape:
            self.cancel_drag()
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        super().wheelEvent(event)
        if self._dragging:
            pos = self._pointer()
            self._update_drop_index(pos)
            self._position_float(pos)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self._dragging:
            index = self.indexAt(event.pos())
            if index.isValid() and self._row_can_drag(index.row()):
                self._drag_row = index.row()
                self._drag_key = self._key_at(index.row())
                self._press_pos = QPoint(event.pos())
                self._drop_index = index.row()
            else:
                self._clear_press()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        armed = (self._drag_key is not None and self._press_pos is not None
                 and bool(event.buttons() & Qt.MouseButton.LeftButton))
        if not armed and not self._dragging:
            index = self.indexAt(event.pos())
            row = index.row() if index.isValid() else -1
            handle_row = -1
            if row >= 0 and self.shows_drag_handle(row):
                cell = self.visualRect(index)
                grip = drag_handle_rect(cell, self.devicePixelRatioF())
                if grip.contains(QPointF(event.pos())):
                    handle_row = row
            if (row != self._hover_row
                    or handle_row != self._handle_hover_row):
                self._hover_row = row
                self._handle_hover_row = handle_row
                self.viewport().update()
            self._update_hover_cursor(event.pos())
            super().mouseMoveEvent(event)
            return
        if armed and not self._dragging:
            if (event.pos() - self._press_pos).manhattanLength() > self._DRAG_SLOP:
                self._begin_drag(event.pos())
        if self._dragging:
            self._drag_to(event.pos())
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._dragging and self._drag_key:
            self._finish_drag(commit=True)
            event.accept()
            return
        self._clear_press()
        super().mouseReleaseEvent(event)

    def cancel_drag(self):
        if self._dragging or self._drag_key is not None or self._overlay is not None:
            self._teardown_drag()

    def _row_can_drag(self, row):
        key = self._key_at(row)
        if not key:
            return False
        blocked = self.drag_blocked(key) if self.drag_blocked else False
        return not blocked

    def shows_drag_handle(self, row):
        """True for rows the grip hint applies to (never for active encodes).

        The grip is a visual cue only: it follows the same draggability check
        the press/drag path uses, and skips the row that is encoding right
        now. Reordering itself is untouched.
        """
        if row < 0 or not self._row_can_drag(row):
            return False
        cell = self.item(row, COLS.index("status"))
        label = status_parts(cell.text() if cell is not None else "")[1]
        return label not in ("Encoding", "Starting")

    def _update_hover_cursor(self, pos):
        index = self.indexAt(pos)
        row = index.row() if index.isValid() else -1
        if row >= 0 and self._row_can_drag(row):
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.viewport().unsetCursor()

    def _key_at(self, row):
        cell = self.item(row, 0)
        if cell is None:
            return None
        return cell.data(Qt.ItemDataRole.UserRole)

    def _clear_press(self):
        self._drag_key = None
        self._drag_row = -1
        self._press_pos = None
        self._drop_index = -1

    def _begin_drag(self, pos):
        row = self._drag_row
        if row < 0 or row >= self.rowCount() or not self._row_can_drag(row):
            self._clear_press()
            return
        rect = self.visualRect(self.model().index(row, 0))
        if rect.height() <= 0 or self.viewport().width() <= 1:
            self._clear_press()
            return
        self._dragging = True
        self._hover_row = -1
        self._handle_hover_row = -1
        self._drop_index = row
        self._grab_dy = self._press_pos.y() - rect.top()
        self._delegate.clear_offsets()
        self._last_pointer = QPoint(pos)
        self._ensure_overlay()
        self._ensure_float()
        self._position_float(pos)
        # Offscreen has no pointer grab; a real session grabs so the drag
        # keeps receiving moves when the cursor leaves the rows.
        if QApplication.platformName() != "offscreen":
            self.viewport().grabMouse()
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._overlay is not None:
            self._overlay.update()
        self.viewport().update()

    def _pointer(self):
        if self._last_pointer is not None:
            return self._last_pointer
        return self.viewport().mapFromGlobal(QCursor.pos())

    def _drag_to(self, pos):
        self._last_pointer = QPoint(pos)
        self._update_drop_index(pos)
        self._position_float(pos)
        self._consider_autoscroll(pos.y())
        if self._overlay is not None:
            self._overlay.update()

    def _finish_drag(self, commit):
        keys = None
        if (commit and self._dragging and self._drag_row >= 0
                and self._drag_key):
            order = drag_insertion_order(
                self.rowCount(), self._drag_row, self._drop_index)
            keys = []
            for row in order:
                key = self._key_at(row)
                if key:
                    keys.append(key)
        callback = self.on_reorder
        self._teardown_drag()
        if keys and callback:
            callback(keys)

    def _teardown_drag(self):
        self._dragging = False
        self._clear_press()
        self._last_pointer = None
        self._delegate.clear_offsets()
        self._autoscroll.stop()
        grabber = QWidget.mouseGrabber()
        if grabber is self.viewport():
            self.viewport().releaseMouse()
        self.viewport().unsetCursor()
        self._handle_hover_row = -1
        if QApplication.platformName() != "offscreen":
            self._update_hover_cursor(
                self.viewport().mapFromGlobal(QCursor.pos()))
        if self._overlay is not None:
            self._overlay.hide()
            self._overlay.deleteLater()
            self._overlay = None
        if self._float is not None:
            self._float.hide()
            self._float.deleteLater()
            self._float = None
        self.overlay_pass = False
        self.snapshot_pass = False
        self.viewport().update()

    def _row_stride(self):
        if self.rowCount() >= 2:
            top0 = self.visualRect(self.model().index(0, 0)).top()
            top1 = self.visualRect(self.model().index(1, 0)).top()
            stride = top1 - top0
            if stride > 0:
                return stride
        if self.rowCount() >= 1:
            height = self.rowHeight(0)
            if height > 0:
                return height
        return self.verticalHeader().defaultSectionSize() or 38

    def _slot_top(self, slot):
        if self.rowCount() <= 0:
            return 0
        origin = self.visualRect(self.model().index(0, 0)).top()
        return origin + int(slot) * self._row_stride()

    def _dragged_center_y(self, pos):
        return pos.y() - self._grab_dy + self._row_stride() / 2.0

    def _drop_slot_for_center(self, center_y):
        count = self.rowCount()
        if count <= 0:
            return 0
        origin = self.visualRect(self.model().index(0, 0)).top()
        stride = self._row_stride()
        if stride <= 0:
            return 0
        slot = int(round((center_y - origin - stride / 2.0) / stride))
        return max(0, min(count - 1, slot))

    def _update_drop_index(self, pos):
        if not self._dragging or self._drag_row < 0:
            return
        slot = self._drop_slot_for_center(self._dragged_center_y(pos))
        if slot == self._drop_index:
            return
        self._drop_index = slot
        targets = drag_row_offsets(
            self.rowCount(), self._drag_row, slot, self._row_stride())
        self._delegate.animate_offsets(targets)

    def _ensure_overlay(self):
        if self._overlay is None:
            self._overlay = QueueDragOverlay(self)
        self._overlay.setGeometry(self.viewport().rect())
        self._overlay.show()
        self._overlay.raise_()

    def _ensure_float(self):
        parent = self.window() or self
        if self._float is None or self._float.parentWidget() is not parent:
            if self._float is not None:
                self._float.hide()
                self._float.deleteLater()
            self._float = FloatingRow(parent)
        self._float.set_pixmap(self._render_row_pixmap(self._drag_row))
        self._float.show()
        self._float.raise_()

    def _position_float(self, pos):
        if self._float is None or self._drag_row < 0 or self._float.pixmap_is_null():
            return
        card_w, _card_h = self._float.card_size()
        card_x, card_y = self._float.card_origin()
        desired_x = (self.viewport().width() - card_w) / 2.0
        desired_y = pos.y() - self._grab_dy - self._LIFT
        parent = self._float.parentWidget()
        origin = self.viewport().mapTo(parent, QPoint(0, 0))
        x = origin.x() + desired_x - card_x
        y = origin.y() + desired_y - card_y
        # Keep the lifted card inside the window. The shadow pad may clip.
        if parent is not None:
            card_left = x + card_x
            card_right = card_left + card_w
            if card_left < 6:
                x += 6 - card_left
            limit = parent.width() - 6
            if card_right > limit:
                x -= card_right - limit
        self._float.move(int(round(x)), int(round(y)))
        self._float.raise_()

    def _render_row_pixmap(self, row):
        width = max(1, self.viewport().width())
        sample = self.visualRect(self.model().index(row, 0))
        height = max(1, sample.height())
        pixmap = QPixmap(width, height)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.snapshot_pass = True
        try:
            for col in range(self.columnCount()):
                index = self.model().index(row, col)
                rect = self.visualRect(index)
                option = self._item_option(QRect(rect.x(), 0, rect.width(), height))
                self._delegate.paint(painter, option, index)
        finally:
            self.snapshot_pass = False
            painter.end()
        return pixmap

    def _item_option(self, rect):
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        option.rect = rect
        option.state = option.state & ~QStyle.StateFlag.State_Selected
        option.state = option.state & ~QStyle.StateFlag.State_MouseOver
        return option

    def paint_drag_frame(self, painter):
        painter.fillRect(self.viewport().rect(), QColor("#16181D"))
        # Gap first, then the sliding rows, so a row crossing the slot covers
        # the placeholder until it has moved out of the way.
        self._paint_gap(painter)
        rows = [row for row in range(self.rowCount()) if row != self._drag_row]
        rows.sort(key=lambda row: self.visualRect(self.model().index(row, 0)).top()
                  + self._delegate.offset_for(row))
        self.overlay_pass = True
        try:
            for row in rows:
                self._paint_shifted_row(painter, row)
        finally:
            self.overlay_pass = False

    def _paint_shifted_row(self, painter, row):
        dy = self._delegate.offset_for(row)
        top = self.visualRect(self.model().index(row, 0)).top() + dy
        height = self.visualRect(self.model().index(row, 0)).height()
        if top + height < 0 or top > self.viewport().height():
            return
        for col in range(self.columnCount()):
            index = self.model().index(row, col)
            rect = self.visualRect(index)
            option = self._item_option(rect)
            self._delegate.paint(painter, option, index)

    def _paint_gap(self, painter):
        if self._drop_index < 0 or self.rowCount() <= 0:
            return
        stride = self._row_stride()
        top = self._slot_top(self._drop_index)
        rect = QRectF(8, top + 3, max(0, self.viewport().width() - 16),
                      max(8, stride - 6))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(108, 155, 255, 42))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setPen(QPen(QColor(ACCENT), 1.25))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(0.6, 0.6, -0.6, -0.6), 8, 8)
        painter.restore()

    def _autoscroll_delta(self, y):
        height = self.viewport().height()
        if y < self._SCROLL_EDGE:
            return -1
        if y > height - self._SCROLL_EDGE:
            return 1
        return 0

    def _consider_autoscroll(self, y):
        if self._autoscroll_delta(y):
            if not self._autoscroll.isActive():
                self._autoscroll.start()
        elif self._autoscroll.isActive():
            self._autoscroll.stop()

    def _autoscroll_tick(self):
        if not self._dragging:
            self._autoscroll.stop()
            return
        pos = self._pointer()
        delta = self._autoscroll_delta(pos.y())
        if not delta:
            self._autoscroll.stop()
            return
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + delta)

    def _on_drag_scroll(self, _value):
        if not self._dragging:
            return
        pos = self._pointer()
        self._update_drop_index(pos)
        self._position_float(pos)
        if self._overlay is not None:
            self._overlay.update()

    def _on_hscroll(self, value):
        if not self._dragging:
            return
        if self._float is not None and self._drag_row >= 0:
            self._float.set_pixmap(self._render_row_pixmap(self._drag_row))
        self._on_drag_scroll(value)


APP_VERSION = "0.4.0"


class LicensesDialog(QDialog):
    """Read-only About / third-party licence browser."""

    COMPONENTS = (
        ("Zabra " + APP_VERSION, "Apache-2.0", "Apache-2.0.txt"),
        ("Zabra Encoder (HandBrakeCLI 1.11.2, renamed, resources edited)", "GPLv2", "GPL-2.0.txt"),
        ("PySide6 / Qt 6 (LGPL)", "LGPL-3.0", "LGPL-3.0.txt"),
        ("Qt (GPL, which LGPLv3 builds on)", "GPL-3.0", "GPL-3.0.txt"),
        ("Python runtime", "PSF License", "Python-PSF.txt"),
        ("PyInstaller bootloader", "GPLv2 with Bootloader Exception",
         "PyInstaller-COPYING.txt"),
    )

    def __init__(self, parent=None, api=None):
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("About Zabra")
        self.setMinimumSize(720, 520)
        layout = QVBoxLayout(self)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(logo_pixmap(self.api, 80))
        head.addWidget(logo)
        head.addWidget(QLabel(f"Zabra {APP_VERSION}"), 1)
        layout.addLayout(head)
        layout.addWidget(QLabel("Encoder: built in (AV1)"))
        layout.addWidget(QLabel("Third-party components and licences:"))
        body = QHBoxLayout()
        self.component_list = QListWidget()
        for name, licence, _filename in self.COMPONENTS:
            item = QListWidgetItem(f"{name} — {licence}")
            self.component_list.addItem(item)
        self.component_list.itemClicked.connect(self._show_licence)
        body.addWidget(self.component_list, 1)
        self.licence_text = QTextEdit()
        self.licence_text.setReadOnly(True)
        body.addWidget(self.licence_text, 2)
        layout.addLayout(body)
        self.licence_root = self._find_licenses()
        self.component_list.setCurrentRow(0)
        self._show_licence(self.component_list.item(0))

    def _find_licenses(self):
        bases = []
        if self.api is not None:
            bases += [getattr(self.api, "DATA_DIR", None),
                      getattr(self.api, "APP_DIR", None)]
        bases.append(Path(__file__).resolve().parent)
        for base in bases:
            if base is None:
                continue
            folder = Path(base) / "licenses"
            if folder.is_dir():
                return folder
        return Path("licenses")

    def _show_licence(self, item):
        if item is None:
            return
        row = self.component_list.row(item)
        filename = self.COMPONENTS[row][2]
        path = self.licence_root / filename
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = f"Licence file not found: {path}"
        self.licence_text.setPlainText(text)


class SettingsDialog(QDialog):
    def __init__(self, parent, paths, cfg, api, runner, emit):
        super().__init__(parent)
        self.paths = paths
        self.cfg = cfg
        self.api = api
        self.runner = runner
        self.emit = emit
        self.setWindowTitle("Zabra Settings")
        self.setMinimumSize(880, 640)
        self.resize(980, 760)
        self.fields = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("settingsBody")
        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        page = QVBoxLayout(body)
        page.setContentsMargins(16, 14, 16, 12)
        page.setSpacing(10)

        schedule_card, schedule_lay = self._card(
            "Schedule",
            "New encodes start only inside this window. Scanning continues outside it.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.addWidget(self._labeled(
            "Watch interval (s)", self._line("watch_interval_s")), 0, 0)
        grid.addWidget(self._labeled(
            "Min video size (MB, 0 = all)", self._line("min_video_mb")), 0, 1)
        grid.addWidget(self._labeled(
            "Active hours start (HH:MM)", self._line("active_start")), 1, 0)
        grid.addWidget(self._labeled(
            "Active hours end (HH:MM)", self._line("active_end")), 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        schedule_lay.addLayout(grid)
        schedule_lay.addStretch(1)

        page.addWidget(schedule_card)

        folders_card, folders_lay = self._card(
            "Folders",
            "The incomplete folder is never scanned, read, renamed, moved, or deleted.")
        folders_lay.addWidget(self._labeled("Output folder", self._line("output_dir")))
        folders_lay.addWidget(self._labeled(
            "Scan folders (;-separated)", self._line("scan_folders")))
        folders_lay.addWidget(self._labeled(
            "Incomplete folder (never touched)", self._line("incomplete_dir")))
        page.addWidget(folders_card)

        files_card, files_lay = self._card(
            "Files",
            "Renaming and original cleanup can be turned off; removals are safe by default.")
        self.rename_check = QCheckBox("Rename and tidy downloaded files")
        files_lay.addWidget(self.rename_check)
        files_lay.addWidget(self._muted_hint(
            "On: downloads get a clean Title (Year) name and release leftovers are tidied."))
        self.remove_check = QCheckBox("Remove the original after a successful encode")
        files_lay.addWidget(self.remove_check)
        files_lay.addWidget(self._muted_hint(
            "Off: the original stays exactly where it is; both files are kept."))
        files_lay.addWidget(QLabel("Send removed originals to:"))
        self.remove_combo = QComboBox()
        self.remove_combo.addItem("Recycle Bin", "recycle")
        self.remove_combo.addItem("A folder I choose", "folder")
        files_lay.addWidget(self.remove_combo)
        removed_row = QHBoxLayout()
        removed_row.addWidget(self._line("removed_folder"), 1)
        browse_removed = QPushButton("Browse…")
        browse_removed.setObjectName("secondary")
        browse_removed.clicked.connect(self._browse_removed_folder)
        removed_row.addWidget(browse_removed)
        files_lay.addLayout(removed_row)
        self.removed_hint = self._muted_hint(
            "Used only when 'A folder I choose' is selected.")
        files_lay.addWidget(self.removed_hint)
        self.remove_combo.currentIndexChanged.connect(self._sync_removed_visibility)
        page.addWidget(files_card)

        # Encoding speed is the single source of CPU settings. The backend
        # maps the stored level to SVT-AV1 lp + process priority.
        speed_card, speed_lay = self._card(
            "Encoding speed",
            "How much CPU an encode may use. Changes apply to the next file.")
        self.cpu_levels = list(self.api.CPU_LEVELS)
        self.cpu_slider = QSlider(Qt.Orientation.Horizontal)
        self.cpu_slider.setRange(0, len(self.cpu_levels) - 1)
        self.cpu_slider.setSingleStep(1)
        self.cpu_slider.setPageStep(1)
        self.cpu_slider.setTickInterval(1)
        self.cpu_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.cpu_slider.setFixedHeight(34)
        self.cpu_slider.setValue(self.cpu_levels.index(
            self.api.normalize_cpu_usage(self.cfg.get("cpu_usage"))))
        speed_lay.addWidget(self.cpu_slider)
        ticks = QHBoxLayout()
        ticks.setContentsMargins(8, 0, 8, 0)
        for i, name in enumerate(("Low", "Medium", "High", "Max")):
            if i:
                ticks.addStretch(1)
            lab = QLabel(name)
            lab.setObjectName("fieldLabel")
            lab.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            ticks.addWidget(lab, 0, Qt.AlignmentFlag.AlignHCenter)
        speed_lay.addLayout(ticks)
        self.cpu_desc = QLabel()
        self.cpu_desc.setObjectName("muted")
        self.cpu_desc.setWordWrap(True)
        speed_lay.addWidget(self.cpu_desc)
        self.cpu_next = QLabel("")
        self.cpu_next.setObjectName("autoWarn")
        self.cpu_next.setWordWrap(True)
        speed_lay.addWidget(self.cpu_next)
        self.cpu_slider.valueChanged.connect(self._on_cpu_changed)
        self._on_cpu_changed()
        # Keep the "Applies to the next file." hint accurate if an encode
        # starts or finishes while Settings is open.
        self.cpu_hint_timer = QTimer(self)
        self.cpu_hint_timer.setInterval(1000)
        self.cpu_hint_timer.timeout.connect(self._on_cpu_changed)
        self.cpu_hint_timer.start()
        page.addWidget(speed_card)

        # ---- encode options: all values are backend-normalised, all argv is
        # built in hb_backend.encode_options_args(). The preset is untouched.
        self.option_combos = {}
        self.opt_defaults = self.api.normalize_encode_options(self.cfg)
        labels = self.api.ENCODE_OPTION_LABELS
        descriptions = self.api.ENCODE_OPTION_DESCRIPTIONS

        output_card, output_lay = self._card(
            "Output",
            "Quality, resolution and compression. Changes apply to the next file.")
        output_lay.addWidget(self._option_field(
            "Max resolution",
            self._encode_combo("max_resolution",
                               self.api.ENCODE_OPTION_CHOICES["max_resolution"],
                               labels["max_resolution"]),
            descriptions["max_resolution"]))
        output_lay.addWidget(self._option_field(
            "Quality",
            self._encode_combo("quality",
                               self.api.ENCODE_OPTION_CHOICES["quality"],
                               labels["quality"]),
            descriptions["quality"]))
        output_lay.addWidget(self._option_field(
            "Encode speed vs. compression",
            self._encode_combo("speed_preset",
                               self.api.ENCODE_OPTION_CHOICES["speed_preset"],
                               labels["speed_preset"]),
            descriptions["speed_preset"]))
        self.options_next = QLabel("")
        self.options_next.setObjectName("autoWarn")
        self.options_next.setWordWrap(True)
        output_lay.addWidget(self.options_next)
        page.addWidget(output_card)

        av_card, av_lay = self._card(
            "Audio & subtitles",
            "Choose which tracks to keep. Subtitles stay separate — never burned in.")
        av_lay.addWidget(self._option_field(
            "Audio", self._encode_combo("audio_mode",
                                        self.api.ENCODE_OPTION_CHOICES["audio_mode"],
                                        labels["audio_mode"]),
            descriptions["audio_mode"]))

        self.audio_bitrate_combo = self._encode_combo(
            "audio_bitrate", self.api.ENCODE_OPTION_CHOICES["audio_bitrate"],
            {v: f"{v} kbit/s" for v in self.api.ENCODE_OPTION_CHOICES["audio_bitrate"]})
        self.audio_bitrate_row = self._option_field(
            "AAC bitrate", self.audio_bitrate_combo, descriptions["audio_bitrate"])
        av_lay.addWidget(self.audio_bitrate_row)

        self.audio_lang_edit = QLineEdit()
        self.audio_lang_row = self._option_field(
            "Audio languages", self.audio_lang_edit, descriptions["audio_languages"])
        av_lay.addWidget(self.audio_lang_row)

        av_lay.addWidget(self._option_field(
            "Subtitles",
            self._encode_combo("subtitle_mode",
                               self.api.ENCODE_OPTION_CHOICES["subtitle_mode"],
                               labels["subtitle_mode"]),
            descriptions["subtitle_mode"]))
        self.sub_lang_edit = QLineEdit()
        self.sub_lang_row = self._option_field(
            "Subtitle languages", self.sub_lang_edit,
            descriptions["subtitle_languages"])
        av_lay.addWidget(self.sub_lang_row)
        self.option_combos["audio_mode"].currentIndexChanged.connect(
            self._sync_option_visibility)
        self.option_combos["subtitle_mode"].currentIndexChanged.connect(
            self._sync_option_visibility)
        page.addWidget(av_card)

        advanced_card, advanced_lay = self._card(
            "Advanced", "Optional container and filter settings.")
        self.advanced_toggle = QPushButton("Show advanced options  ▸")
        self.advanced_toggle.setObjectName("secondary")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.clicked.connect(self._toggle_advanced)
        advanced_lay.addWidget(self.advanced_toggle)
        self.advanced_body = QWidget()
        adv_body = QVBoxLayout(self.advanced_body)
        adv_body.setContentsMargins(0, 0, 0, 0)
        adv_body.setSpacing(8)
        adv_body.addWidget(self._option_field(
            "Output format",
            self._encode_combo("container",
                               self.api.ENCODE_OPTION_CHOICES["container"],
                               labels["container"]),
            descriptions["container"]))
        encoder_lbl = QLabel(
            "Encoder: built in (AV1)")
        encoder_lbl.setObjectName("muted")
        encoder_lbl.setWordWrap(True)
        adv_body.addWidget(encoder_lbl)
        adv_body.addWidget(self._option_field(
            "Deinterlace",
            self._encode_combo("deinterlace",
                               self.api.ENCODE_OPTION_CHOICES["deinterlace"],
                               labels["deinterlace"]),
            descriptions["deinterlace"]))
        advanced_lay.addWidget(self.advanced_body)
        self.advanced_body.setVisible(False)
        page.addWidget(advanced_card)
        self._load_encode_options(self.cfg)
        self.rename_check.setChecked(bool(self.cfg.get("rename_and_tidy", True)))
        self.remove_check.setChecked(bool(self.cfg.get("remove_original", True)))
        idx = self.remove_combo.findData(
            self.cfg.get("remove_destination", "recycle"))
        self.remove_combo.setCurrentIndex(max(0, idx))
        self._sync_removed_visibility()
        self._on_cpu_changed()  # now the shared next-file hint label exists

        startup_card, startup_lay = self._card(
            "Startup",
            "Per-user Startup folder shortcut. No administrator rights.")
        self.auto_lbl = QLabel(_autostart_label(api))
        self._paint_auto_label()
        startup_lay.addWidget(self.auto_lbl)
        auto_row = QHBoxLayout()
        auto_row.setSpacing(8)
        enable = QPushButton("Enable autostart")
        enable.setObjectName("secondary")
        enable.clicked.connect(self.enable_autostart)
        disable = QPushButton("Disable autostart")
        disable.setObjectName("secondary")
        disable.clicked.connect(self.disable_autostart)
        auto_row.addWidget(enable)
        auto_row.addWidget(disable)
        auto_row.addStretch(1)
        startup_lay.addLayout(auto_row)
        wizard_btn = QPushButton("Run setup wizard again")
        wizard_btn.setObjectName("secondary")
        wizard_btn.clicked.connect(self.run_wizard_again)
        startup_lay.addWidget(wizard_btn)
        about_btn = QPushButton("About / licences")
        about_btn.setObjectName("secondary")
        about_btn.clicked.connect(self.show_about)
        startup_lay.addWidget(about_btn)
        startup_lay.addStretch(1)

        page.addWidget(startup_card)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_lay = QHBoxLayout(footer)
        footer_lay.setContentsMargins(16, 12, 16, 12)
        footer_lay.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if save_btn is not None:
            save_btn.setObjectName("primary")
            save_btn.setText("Save")
            save_btn.setDefault(True)
            save_btn.setAutoDefault(True)
            save_btn.setMinimumWidth(96)
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if cancel_btn is not None:
            cancel_btn.setObjectName("secondary")
            cancel_btn.setText("Cancel")
            cancel_btn.setAutoDefault(False)
            cancel_btn.setMinimumWidth(96)
            cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        footer_lay.addWidget(buttons)
        root.addWidget(footer)
        # Tall enough to show every section, including the preset warning,
        # on a typical laptop without relying on word-wrap size hints.
        self.resize(1000, 920)

    def _card(self, title, subtitle=None):
        frame = QFrame()
        frame.setObjectName("card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        lay.addWidget(heading)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("muted")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        return frame, lay

    def _labeled(self, label, widget):
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lab = QLabel(label)
        lab.setObjectName("fieldLabel")
        lay.addWidget(lab)
        lay.addWidget(widget)
        return box

    def _muted_hint(self, text):
        label = QLabel(text)
        label.setObjectName("muted")
        label.setWordWrap(True)
        return label

    def _set_line(self, key, value):
        """One loader for every text field, used at startup and after the wizard."""
        line = self.fields.get(key)
        if line is None:
            return
        if key == "scan_folders":
            line.setText(";".join(str(x) for x in (value or [])))
        else:
            line.setText("" if value is None else str(value))

    def _line(self, key):
        line = QLineEdit()
        self.fields[key] = line
        self._set_line(key, self.cfg.get(key, ""))
        return line

    def _sync_removed_visibility(self):
        use_folder = self.remove_combo.currentData() == "folder"
        self.fields["removed_folder"].setEnabled(use_folder)
        self.removed_hint.setText(
            "Originals are moved here with their name; collisions get ' (2)'."
            if use_folder else "Used only when 'A folder I choose' is selected.")

    def _browse_removed_folder(self):
        chosen = QFileDialog.getExistingDirectory(
            self, "Choose folder for removed originals",
            self.fields["removed_folder"].text() or str(Path.home()))
        if chosen:
            self.fields["removed_folder"].setText(chosen)

    def _on_cpu_changed(self, _value=None):
        level = self.cpu_levels[self.cpu_slider.value()]
        self.cpu_desc.setText(self.api.CPU_DESCRIPTIONS[level])
        running = False
        try:
            running = bool(self.runner and self.runner.is_encoding())
        except Exception:
            pass
        hint = "Applies to the next file." if running else ""
        self.cpu_next.setText(hint)
        if hasattr(self, "options_next"):
            self.options_next.setText(hint)

    def _option_field(self, title, widget, description):
        box = self._labeled(title, widget)
        desc = QLabel(description)
        desc.setObjectName("muted")
        desc.setWordWrap(True)
        box.layout().addWidget(desc)
        return box

    def _encode_combo(self, key, values, labels=None):
        combo = QComboBox()
        for value in values:
            text = labels.get(value, str(value)) if labels else str(value)
            combo.addItem(text, value)
        self.option_combos[key] = combo
        return combo

    def _load_encode_options(self, cfg):
        opt = self.api.normalize_encode_options(cfg)
        for key, combo in self.option_combos.items():
            index = combo.findData(opt.get(key))
            combo.setCurrentIndex(max(0, index))
        langs = opt["audio_languages"]
        self.audio_lang_edit.setText(
            "all" if langs == "all" else ", ".join(langs))
        self.sub_lang_edit.setText(", ".join(opt["subtitle_languages"]))
        self._sync_option_visibility()

    def _sync_option_visibility(self, _value=None):
        if not hasattr(self, "audio_bitrate_row"):
            return
        audio = self.option_combos["audio_mode"].currentData()
        subs = self.option_combos["subtitle_mode"].currentData()
        self.audio_bitrate_row.setVisible(audio == "stereo_aac")
        self.audio_lang_row.setVisible(True)  # filter applies to both audio modes
        self.sub_lang_row.setVisible(subs == "languages")

    def _toggle_advanced(self, checked):
        self.advanced_body.setVisible(bool(checked))
        self.advanced_toggle.setText(
            "Hide advanced options  ▾" if checked else "Show advanced options  ▸")

    def _paint_auto_label(self):
        status = self.api.autostart_status()
        name = {"ok": "autoOk", "wrong_target": "autoWarn"}.get(status, "autoOff")
        self.auto_lbl.setObjectName(name)
        _repolish(self.auto_lbl)

    def refresh_auto(self):
        self.auto_lbl.setText(_autostart_label(self.api))
        self._paint_auto_label()

    def enable_autostart(self):
        if QMessageBox.question(
                self, "Zabra",
                "Create a per-user Startup shortcut so Zabra starts at logon?") \
                != QMessageBox.StandardButton.Yes:
            return
        ok, msg = self.api.install_autostart()
        QMessageBox.information(self, "Zabra", msg or ("OK" if ok else "Failed"))
        self.refresh_auto()

    def disable_autostart(self):
        ok, msg = self.api.remove_autostart()
        QMessageBox.information(self, "Zabra", msg or ("Removed" if ok else "Failed"))
        self.refresh_auto()

    def show_about(self):
        LicensesDialog(self, self.api).exec()

    def run_wizard_again(self):
        from wizard import run_wizard
        if run_wizard(self.paths.config_path, self.api, existing=self.cfg):
            self.cfg = self.api.load_config(self.paths.config_path)
            for key in self.fields:
                self._set_line(key, self.cfg.get(key, ""))
            self.rename_check.setChecked(
                bool(self.cfg.get("rename_and_tidy", True)))
            self.remove_check.setChecked(
                bool(self.cfg.get("remove_original", True)))
            idx = self.remove_combo.findData(
                self.cfg.get("remove_destination", "recycle"))
            self.remove_combo.setCurrentIndex(max(0, idx))
            self._sync_removed_visibility()
            self.cpu_slider.setValue(self.cpu_levels.index(
                self.api.normalize_cpu_usage(self.cfg.get("cpu_usage"))))
            self._load_encode_options(self.cfg)
            self._on_cpu_changed()
            self.refresh_auto()
            QMessageBox.information(
                self, "Setup",
                "Setup saved. Restart Zabra to apply all changes.")

    def save(self):
        for key, line in self.fields.items():
            val = line.text()
            try:
                if key == "watch_interval_s":
                    val = int(val)
                elif key == "min_video_mb":
                    val = float(val)
            except ValueError:
                QMessageBox.warning(self, "Settings", f"{key} must be a valid number")
                return
            self.cfg[key] = val
        self.cfg["scan_folders"] = [
            x.strip() for x in self.fields["scan_folders"].text().split(";") if x.strip()]
        self.cfg["cpu_usage"] = self.cpu_levels[self.cpu_slider.value()]
        self.cfg["rename_and_tidy"] = self.rename_check.isChecked()
        self.cfg["remove_original"] = self.remove_check.isChecked()
        self.cfg["remove_destination"] = self.remove_combo.currentData()
        self.cfg["removed_folder"] = self.fields["removed_folder"].text().strip()
        if self.cfg["remove_destination"] == "folder":
            if not self.cfg["removed_folder"]:
                QMessageBox.warning(
                    self, "Settings", "Choose a folder for removed originals.")
                return
            if self.api.inside_watch_folder(
                    self.cfg["removed_folder"], self.cfg["scan_folders"]):
                QMessageBox.warning(
                    self, "Settings",
                    "Removed originals cannot go inside a watch folder.")
                return
        for key, combo in self.option_combos.items():
            self.cfg[key] = combo.currentData()
        self.cfg["audio_languages"] = self.audio_lang_edit.text().strip() or "all"
        self.cfg["subtitle_languages"] = [
            x.strip() for x in self.sub_lang_edit.text().split(",") if x.strip()]
        self.cfg.update(self.api.normalize_encode_options(self.cfg))
        try:
            self.api.save_json(self.paths.config_path, self.cfg)
        except Exception as e:
            QMessageBox.critical(self, "Settings", f"Could not save settings:\n{e}")
            return
        self.runner.update_config(self.cfg)
        self.emit("log", "settings saved")
        self.accept()
        self.runner.scan_once()


class MainWindow(QMainWindow):
    def __init__(self, paths, cfg, api):
        super().__init__()
        self.paths = paths
        self.cfg = cfg
        self.api = api
        self.runner = None
        self.emit = lambda *a: None
        self.rows = {}
        self.toasts = []
        self.closing = False
        self._last_log = ""
        self._log_open = False
        self._log_unread = 0
        self._log_open_height = 172
        self._log_anim = None
        self._log_anim_gen = 0

        self.setWindowTitle("Zabra")
        self.resize(1180, 780)
        self.setMinimumSize(960, 620)
        # Window geometry lives with state.json, never in config.json.
        self._state_file = self.paths.state_path.parent / "window_state.json"
        self._normal_geometry = None
        self._maximized = False
        self._state_warned = False
        self._geometry_timer = QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(1000)
        self._geometry_timer.timeout.connect(self._save_window_state)
        self._restore_window_state()
        # Window icon is set app-wide in build_gui().

        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        self.state_lbl = QLabel("Active")
        self.state_lbl.setObjectName("pillOk")
        header_placeholder = QWidget()
        header_placeholder.setFixedSize(
            0, self.state_lbl.minimumSizeHint().height())
        header.addWidget(header_placeholder)
        header.addStretch(1)
        root.addLayout(header)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setObjectName("primary")
        self.pause_btn.setCheckable(True)
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.pause_btn.setToolTip("Pause new encodes")
        self.btn_pause_now = QPushButton("Pause now")
        self.btn_pause_now.setObjectName("warn")
        self.btn_pause_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pause_now.clicked.connect(self.pause_now)
        self.btn_pause_now.setToolTip(
            "Pause and stop the current encode. It stays queued.")
        self.watch_btn = QPushButton("●   Watching")
        self.watch_btn.setObjectName("watch")
        self.watch_btn.setCheckable(True)
        self.watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.watch_btn.clicked.connect(self.toggle_watch)
        self._apply_watch(bool(cfg.get("auto_watch", True)))
        sep = QFrame()
        sep.setObjectName("vsep")
        sep.setFixedSize(1, 20)
        self.btn_scan_now = QPushButton("Scan now")
        self.btn_scan_now.setObjectName("secondary")
        self.btn_scan_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan_now.clicked.connect(self.scan_now)
        self.btn_scan_now.setToolTip("Scan watch folders now")
        self.more_btn = QPushButton("More")
        self.more_btn.setObjectName("secondary")
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setToolTip("Add file, retry failed, open the output folder")
        more = QMenu(self.more_btn)
        more.addAction("Add file...", self.add_file)
        more.addAction("Add folder...", self.add_folder)
        more.addAction("Retry failed", self.retry_failed)
        more.addAction("Open Output", self.open_output)
        self.more_btn.setMenu(more)
        self.btn_settings_ = QPushButton("Settings")
        self.btn_settings_.setObjectName("secondary")
        self.btn_settings_.setIcon(gear_icon(15))
        self.btn_settings_.setIconSize(QSize(15, 15))
        self.btn_settings_.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings_.clicked.connect(self.open_settings)
        self.btn_settings_.setToolTip("Settings")
        btns.addWidget(self.pause_btn)
        btns.addWidget(self.btn_pause_now)
        btns.addSpacing(4)
        btns.addWidget(sep)
        btns.addSpacing(4)
        btns.addWidget(self.watch_btn)
        btns.addStretch(1)
        btns.addWidget(self.state_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        btns.addWidget(self.btn_scan_now)
        btns.addWidget(self.more_btn)
        btns.addWidget(self.btn_settings_)
        root.addLayout(btns)

        # Decorative logo, centred across BOTH header rows in resizeEvent().
        self._header_row = header
        self._btns_row = btns
        # Give the 69px logo a little vertical room in the header block.
        header.setContentsMargins(0, 7, 0, 0)
        btns.setContentsMargins(0, 0, 0, 7)
        self._header_logo_pixmaps = {}
        self.header_logo = QLabel(central)
        self.header_logo.setObjectName("headerLogo")
        self.header_logo.setAccessibleName("Zabra logo")
        self.header_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.header_logo.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.header_logo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.header_logo.hide()
        self._saved_total_bytes = savings.load_total(paths.savings_path,
                                                     paths.events_path)
        self._place_header_logo()

        self.table = QueueTable(self)
        self.table.setColumnCount(len(COLS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.on_reorder = self.apply_reorder
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.drag_blocked = self._queue_drag_blocked
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setFixedHeight(34)
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(COLS)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(1, 248)
        self.table.setColumnWidth(2, 156)
        for col in (3, 4, 5):
            self.table.setColumnWidth(col, 104)
        for col in range(len(COLS)):
            item = self.table.horizontalHeaderItem(col)
            if item is None:
                continue
            align = (Qt.AlignmentFlag.AlignRight if col >= 3
                     else Qt.AlignmentFlag.AlignLeft)
            item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        self.table.setToolTip("Drag a row up or down to change the encode order")
        self.table.refresh_empty()
        root.addWidget(self.table, stretch=1)

        status = QFrame()
        status.setObjectName("statusbar")
        status_lay = QHBoxLayout(status)
        status_lay.setContentsMargins(14, 10, 14, 10)
        status_lay.setSpacing(12)
        self.progress = QProgressBar()
        self.progress.setMaximum(100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(148)
        self.progress.setFixedHeight(8)
        self.progress_lbl = QLabel("0%")
        self.progress_lbl.setObjectName("progressPct")
        self.encode_lbl = QLabel("")
        self.encode_lbl.setObjectName("encodeName")
        self.encode_lbl.setMinimumWidth(0)
        self.encode_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.queue_lbl = QLabel("Queue: 0")
        self.queue_lbl.setObjectName("queueCount")
        self.summary_lbl = QLabel("")
        self.summary_lbl.setObjectName("muted")
        self.summary_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.summary_lbl.setMinimumWidth(0)
        status_lay.addWidget(self.progress, 0, Qt.AlignmentFlag.AlignVCenter)
        status_lay.addWidget(self.progress_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        status_lay.addWidget(self.encode_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        status_lay.addWidget(self.queue_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        status_lay.addWidget(self.summary_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(status)

        self.log_wrap = QFrame()
        self.log_wrap.setObjectName("logcard")
        log_lay = QVBoxLayout(self.log_wrap)
        log_lay.setContentsMargins(4, 3, 4, 0)
        log_lay.setSpacing(0)
        self.activity_header = ActivityHeader()
        self.saved_lbl = QLabel(self.activity_header)
        self.saved_lbl.setObjectName("savedCounter")
        self.saved_lbl.setAccessibleName("All-time saved")
        self.saved_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.saved_lbl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.saved_lbl.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.saved_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.saved_lbl.setToolTip(
            "Total space saved by Zabra encodes (original removed after a "
            "smaller encode). Stored in savings.json next to your app data.")
        self.saved_lbl.hide()
        self.activity_header.installEventFilter(self)
        self.set_saved_total(self._saved_total_bytes)
        self._place_saved_counter()
        self.activity_header.clicked.connect(self._toggle_activity)
        log_lay.addWidget(self.activity_header)
        self.log = QTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(0)
        self.log.setFixedHeight(0)
        self.log.setVisible(False)
        self.log.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.log.document().setDocumentMargin(0)
        self.log.viewport().setAutoFillBackground(False)
        _ui, mono = _fonts()
        log_font = QFont(mono)
        log_font.setPointSize(9)
        self.log.setFont(log_font)
        log_lay.addWidget(self.log)
        root.addWidget(self.log_wrap)
        self._sync_activity_header()

    def _apply_pause(self, paused):
        paused = bool(paused)
        self.pause_btn.setChecked(paused)
        self.pause_btn.setText("Resume" if paused else "Pause")
        self.pause_btn.setToolTip("Resume encoding" if paused else "Pause new encodes")
        self.state_lbl.setText("Paused" if paused else "Active")
        self.state_lbl.setToolTip(
            "New encodes are paused. Scanning continues." if paused
            else "New encodes can start inside the active hours.")
        name = "pillWarn" if paused else "pillOk"
        if self.state_lbl.objectName() != name:
            self.state_lbl.setObjectName(name)
            _repolish(self.state_lbl)

    def _apply_watch(self, watching):
        watching = bool(watching)
        self.watch_btn.setChecked(watching)
        self.watch_btn.setText("●   Watching" if watching else "●   Not watching")
        self.watch_btn.setToolTip(
            "Scanning is on. Click to stop watching." if watching
            else "Scanning is off. Click to start watching.")

    def _append_log(self, msg):
        text = str(msg)
        ts = datetime.now().strftime("%H:%M:%S")
        color = _log_color(text)
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self.log.document().characterCount() > 1:
            cursor.insertBlock()
        ts_fmt = QTextCharFormat()
        ts_fmt.setForeground(QColor(FAINT))
        cursor.setCharFormat(ts_fmt)
        cursor.insertText(ts + "  ")
        msg_fmt = QTextCharFormat()
        msg_fmt.setForeground(QColor(color))
        cursor.setCharFormat(msg_fmt)
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()
        self._last_log = text.replace("\n", " ")
        if not self._log_open:
            self._log_unread += 1
        self._sync_activity_header()

    def _sync_activity_header(self):
        preview = self._last_log
        if len(preview) > 96:
            preview = preview[:94] + "…"
        self.activity_header.set_state(self._log_open, self._log_unread, preview)

    def _toggle_activity(self):
        self._animate_log(not self._log_open)

    def _animate_log(self, open_):
        open_ = bool(open_)
        self._log_open = open_
        if open_:
            self._log_unread = 0
            self.log.setVisible(True)
        self._sync_activity_header()
        if self._log_anim is not None:
            self._log_anim.stop()
        self._log_anim_gen += 1
        generation = self._log_anim_gen
        start = self.log.height() if self.log.isVisible() else 0
        end = self._log_open_height if open_ else 0
        anim = QVariantAnimation(self)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(float(start))
        anim.setEndValue(float(end))
        anim.valueChanged.connect(
            lambda value: self.log.setFixedHeight(max(0, int(value))))

        def finished(generation=generation):
            if generation != self._log_anim_gen:
                return
            if not self._log_open:
                self.log.setVisible(False)
                self.log.setFixedHeight(0)
            else:
                self.log.moveCursor(QTextCursor.MoveOperation.End)
                self.log.ensureCursorVisible()

        anim.finished.connect(finished)
        anim.start()
        self._log_anim = anim

    def _refresh_status_bar(self):
        self.summary_lbl.setText(_summary_html(self.table))
        name = ""
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 1)
            if item and status_parts(item.text())[1] == "Encoding":
                cell = self.table.item(row, 0)
                name = cell.text() if cell else ""
                break
        self.encode_lbl.setToolTip(name)
        self.encode_lbl.setText(name if len(name) <= 42 else name[:40] + "…")
        self.table.refresh_empty()

    # ------------------------------------------------------------------ runner
    def attach_runner(self, runner, emit):
        self.runner = runner
        self.emit = emit
        for item in runner.items:
            self.handle_event(("row", item.get("key", ""),
                               {"name": item.get("clean", ""), "status": "queued"}))
        self.queue_lbl.setText(f"Queue: {runner.pending_count()}")
        self._apply_pause(runner.is_paused())
        if self.cfg.get("auto_watch", True):
            runner.start_watch()
        else:
            self._apply_watch(False)
        runner.start_worker()
        runner.scan_once()

    def handle_event(self, ev):
        if not ev:
            return
        kind = ev[0]
        try:
            if kind == "log":
                self._append_log(ev[1])
            elif kind == "watch":
                self._apply_watch(bool(ev[1]))
            elif kind == "queue":
                self.queue_lbl.setText(f"Queue: {ev[1]}")
            elif kind == "row":
                key, fields = ev[1], ev[2]
                self.update_row(key, fields)
                if "progress" in fields:
                    try:
                        value = int(float(fields["progress"]))
                        self.progress.setValue(value)
                        self.progress_lbl.setText(f"{value}%")
                    except (TypeError, ValueError):
                        pass
            elif kind == "saved_total":
                self.set_saved_total(ev[1])
            elif kind == "toast":
                self.show_toast(str(ev[1]), str(ev[2]))
        except Exception as e:
            self.api.log.warning("GUI event %s failed: %s", kind, e)

    def update_row(self, key, fields):
        # A brand-new row shifts indexes under an in-progress drag.
        if key not in self.rows and self.table.is_dragging():
            self.table.cancel_drag()
        vals = {c: "" for c in COLS}
        if key in self.rows:
            row = self.rows[key]
            for c, name in enumerate(COLS):
                item = self.table.item(row, c)
                if item is not None:
                    vals[name] = item.text()
        else:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.rows[key] = row
            self.table.setRowHeight(row, 38)
        for c, name in enumerate(COLS):
            if name in fields:
                vals[name] = str(fields[name])
        for c, name in enumerate(COLS):
            cell = QTableWidgetItem(vals[name])
            cell.setToolTip(vals[name])
            if c == 0:
                cell.setData(Qt.ItemDataRole.UserRole, key)
            if name in ("orig", "enc", "saved"):
                cell.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            elif name == "progress":
                cell.setTextAlignment(Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, c, cell)
        self._refresh_status_bar()

    def _queue_drag_blocked(self, key):
        """True when a drop of this key would not stick.

        reorder_keys keeps every key that is still queued, including the item
        that is encoding right now, so that row can be picked up. A row whose
        key has already left the queue cannot: the gap would lie about where
        the backend will put it.
        """
        runner = self.runner
        if runner is None or not key:
            return False
        lock = getattr(runner, "lock", None)
        try:
            if lock is not None:
                with lock:
                    keys = {item.get("key") for item in runner.items}
            else:
                keys = {item.get("key") for item in runner.items}
        except Exception:
            return False
        return key not in keys

    def apply_reorder(self, keys):
        """Persist the drag/drop order and rebuild the table from the result."""
        if not self.runner or not keys:
            return
        try:
            changed = self.runner.reorder_keys(keys)
            order = [i.get("key") for i in self.runner.items]
            self.rebuild_table(order)
            if changed:
                self.api.log.info("queue reordered by user")
        except Exception as e:
            self.api.log.warning("could not reorder queue: %s", e)

    def rebuild_table(self, order_keys):
        """Rebuild all rows in the given key order so cells always line up."""
        if self.table.is_dragging():
            self.table.cancel_drag()
        saved = {}
        for key, row in self.rows.items():
            cells = []
            for c in range(len(COLS)):
                cell = self.table.item(row, c)
                cells.append(cell.text() if cell is not None else "")
            saved[key] = cells
        self.table.setRowCount(0)
        self.rows = {}
        for key in order_keys:
            if not key:
                continue
            vals = saved.get(key, [str(key), "", "", "", "", ""])
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setRowHeight(row, 38)
            self.rows[key] = row
            for c, name in enumerate(COLS):
                text = vals[c] if c < len(vals) else ""
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                if c == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, key)
                if name in ("orig", "enc", "saved"):
                    cell.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                elif name == "progress":
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, c, cell)
        self._refresh_status_bar()

    # ------------------------------------------------------------------ buttons
    def toggle_pause(self, checked=None):
        if not self.runner:
            return
        target = checked if checked is not None else not self.runner.is_paused()
        self.runner.set_paused(bool(target))
        self._apply_pause(bool(target))

    def pause_now(self):
        if self.runner:
            self.runner.pause_now()
            self._apply_pause(True)

    def toggle_watch(self, checked=None):
        if not self.runner:
            return
        self.runner.toggle_watch()
        self._apply_watch(self.runner.watching)

    def scan_now(self):
        if self.runner:
            self.runner.scan_once()

    def add_file(self):
        if not self.runner:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Pick a movie or episode file", "",
            "Video (*.mkv *.mp4 *.avi *.mov *.m4v *.ts *.wmv *.webm);;All (*.*)")
        if path:
            self.runner.add_manual(path)

    def add_folder(self):
        if not self.runner:
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Pick a folder of movies or episodes", "")
        if folder:
            self.runner.add_folder(folder)

    def retry_failed(self):
        if self.runner:
            self.runner.retry_failed()

    def open_output(self):
        try:
            os.startfile(self.cfg["output_dir"])
        except Exception as e:
            QMessageBox.critical(self, "Zabra",
                                 f"Could not open output folder:\n{e}")

    def open_settings(self):
        if not self.runner:
            return
        dlg = SettingsDialog(self, self.paths, self.cfg, self.api,
                             self.runner, self.emit)
        dlg.exec()

    def show_toast(self, title, msg):
        try:
            w = QWidget(self, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
            w.setObjectName("toast")
            w.setStyleSheet(
                "QWidget#toast { background:#16181D; border:1px solid #2A2E37;"
                " border-radius:10px; }"
                "QLabel { background: transparent; }")
            lay = QVBoxLayout(w)
            lay.setContentsMargins(14, 12, 14, 12)
            lay.setSpacing(4)
            t = QLabel(title)
            t.setStyleSheet("color:#F4F6F8; font-weight:600; font-size:11pt;")
            m = QLabel(msg)
            m.setWordWrap(True)
            m.setStyleSheet(f"color:{INK_DIM}; font-size:10pt;")
            lay.addWidget(t)
            lay.addWidget(m)
            w.setFixedWidth(380)
            w.adjustSize()
            screen = QApplication.primaryScreen().availableGeometry()
            w.move(screen.right() - w.width() - 20,
                   screen.bottom() - w.height() - 40)
            self.toasts.append(w)
            QTimer.singleShot(12000, lambda: self._close_toast(w))
            w.show()
        except Exception as e:
            self.api.log.warning("toast popup failed: %s", e)

    def _close_toast(self, w):
        try:
            w.close()
        finally:
            if w in self.toasts:
                self.toasts.remove(w)

    # ------------------------------------------------------------------ closing
    def quiet_close(self, session_ending=False):
        if self.closing:
            return
        self.closing = True
        self._save_window_state()
        if self.runner:
            try:
                self.runner.shutdown(fast=session_ending)
            except Exception as e:
                self.api.log.error("shutdown error: %s", e)
        try:
            self.api.save_json(self.paths.config_path, self.cfg)
        except Exception as e:
            self.api.log.error("could not save config on close: %s", e)
        if not session_ending:
            QApplication.instance().quit()

    def _default_centre(self):
        """First-run / fallback geometry: default size, centred on primary."""
        self.setWindowState(Qt.WindowState.WindowNoState)
        self.resize(1180, 780)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - self.width() // 2,
                      area.center().y() - self.height() // 2)

    def _geometry_ok_on_screen(self, rect):
        """True when a title-bar-sized strip of the window is reachable."""
        for screen in QGuiApplication.screens():
            area = screen.availableGeometry()
            overlap = rect.intersected(area)
            if (overlap.width() >= min(rect.width(), 200)
                    and overlap.height() >= 40
                    and area.top() <= rect.top() <= area.bottom() - 40):
                return True
        return False

    def _clamp_geometry(self):
        """Keep a restored window on-screen and within min/max size."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        rect = self.geometry()
        if not self._geometry_ok_on_screen(rect):
            self._default_centre()
            return
        width = min(max(rect.width(), self.minimumWidth()), area.width())
        height = min(max(rect.height(), self.minimumHeight()), area.height())
        if (width, height) != (rect.width(), rect.height()):
            self.resize(width, height)

    def _encode_geometry(self, geo=None):
        data = self.saveGeometry() if geo is None else geo
        return base64.b64encode(bytes(data)).decode("ascii")

    def _restore_window_state(self):
        """Restore geometry before show(); ignore corrupt state safely."""
        if not self._state_file.is_file():
            self._default_centre()
            return
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
            raw = QByteArray(base64.b64decode(data["geometry"], validate=True))
            self._maximized = bool(data.get("maximized", False))
            normal = data.get("normal_geometry")
            if self._maximized and normal:
                raw = QByteArray(base64.b64decode(normal, validate=True))
            self._normal_geometry = QByteArray(raw)
            if not self.restoreGeometry(raw):
                raise ValueError("restoreGeometry failed")
            self._clamp_geometry()
            if self._maximized:
                self.setWindowState(Qt.WindowState.WindowMaximized)
        except Exception as e:
            self._maximized = False
            self._normal_geometry = None
            self._default_centre()
            if not self._state_warned:
                self._state_warned = True
                try:
                    self.api.log.warning("ignoring window state: %s", e)
                except Exception:
                    pass

    def _save_window_state(self):
        """Atomically persist current geometry; never while minimized."""
        if self.isMinimized():
            return
        try:
            if self.isMaximized():
                geo = self._normal_geometry or QByteArray(self.saveGeometry())
                maximized = True
            else:
                geo = QByteArray(self.saveGeometry())
                self._normal_geometry = QByteArray(geo)
                maximized = False
            payload = {"geometry": self._encode_geometry(),
                       "maximized": maximized,
                       "normal_geometry": self._encode_geometry(geo)}
            self.api.save_json(self._state_file, payload)
        except Exception as e:
            try:
                self.api.log.warning("could not save window state: %s", e)
            except Exception:
                pass

    def _queue_state_save(self):
        if not self.isMinimized() and not self._geometry_timer.isActive():
            self._geometry_timer.start()

    def set_saved_total(self, total_bytes):
        self._saved_total_bytes = total_bytes
        saved = getattr(self, "saved_lbl", None)
        if saved is None:
            return
        value = html.escape(savings.format_gb(total_bytes))
        saved.setText(
            f'<span style="color:{MUTED}; font-size:7pt; font-weight:600;">'
            f'ALL-TIME SAVED</span>&nbsp;&nbsp;'
            f'<span style="color:{ACCENT}; font-size:11pt; font-weight:600;">'
            f'{value}</span>')
        self._place_saved_counter()

    def _place_saved_counter(self):
        saved = getattr(self, "saved_lbl", None)
        header = getattr(self, "activity_header", None)
        if saved is None or header is None:
            return
        saved.adjustSize()
        if saved.text():
            header._right_reserved = saved.width() + 16
        else:
            header._right_reserved = 0
        x = header.width() - 12 - saved.width()
        if x < 0:
            x = 0
        y = (header.height() - saved.height()) // 2
        if y < 0:
            y = 0
        saved.setGeometry(x, y, saved.width(), saved.height())
        saved.show()
        header.update()

    def eventFilter(self, obj, event):
        if (obj is getattr(self, "activity_header", None)
                and event.type() == QEvent.Type.Resize):
            self._place_saved_counter()
        return super().eventFilter(obj, event)

    def _place_header_logo(self):
        """Centre the decorative logo between the two header button groups."""
        logo = getattr(self, "header_logo", None)
        central = self.centralWidget()
        if logo is None or central is None:
            return
        left_edge = max(w.geometry().right() for w in
                        (self.pause_btn, self.btn_pause_now, self.watch_btn))
        right_edge = min(w.geometry().left() for w in
                         (self.state_lbl, self.btn_scan_now, self.more_btn,
                          self.btn_settings_))
        gap = right_edge - left_edge
        # 69 = round(60 * 1.15), 37 = round(32 * 1.15)
        if gap >= 69 + 32:
            size = 69
        elif gap >= 37 + 32:
            size = 37
        else:
            logo.hide()
            return
        pix = self._header_logo_pixmaps.get(size)
        if pix is None:
            pix = logo_pixmap(self.api, size)
            self._header_logo_pixmaps[size] = pix
        logo.setPixmap(pix)
        logo.setFixedSize(size, size)
        r1 = self._header_row.geometry()
        r2 = self._btns_row.geometry()
        cy = (min(r1.top(), r2.top()) + max(r1.bottom(), r2.bottom())) // 2
        cx = central.width() // 2
        logo.setGeometry(cx - size // 2, cy - size // 2, size, size)
        logo.show()

    def showEvent(self, event):
        super().showEvent(event)
        self._place_header_logo()

    def moveEvent(self, event):
        super().moveEvent(event)
        if not self.isMaximized():
            self._normal_geometry = QByteArray(self.saveGeometry())
        self._queue_state_save()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_header_logo()
        if not self.isMaximized():
            self._normal_geometry = QByteArray(self.saveGeometry())
        self._queue_state_save()

    def closeEvent(self, event):
        self._save_window_state()
        self.quiet_close(False)
        event.accept()


def build_gui(paths, cfg, api):
    """Render the real Zabra UI with PySide6."""
    app = QApplication.instance() or QApplication(sys.argv)
    apply_theme(app)
    set_app_icon(app, api)
    window = MainWindow(paths, cfg, api)
    bridge = Bridge()
    bridge.sig.connect(window.handle_event)
    emit = lambda *args: bridge.sig.emit(tuple(args))
    runner = api.Runner(paths, cfg, emit)
    window.attach_runner(runner, emit)
    window.show()
    try:
        app.commitDataRequest.connect(
            lambda *_: window.quiet_close(session_ending=True))
        app.aboutToQuit.connect(lambda: window.quiet_close(session_ending=True))
    except Exception as e:
        api.log.warning("could not connect session-end signals: %s", e)
    sys.exit(app.exec())
