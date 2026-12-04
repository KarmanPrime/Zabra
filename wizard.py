#!/usr/bin/env python3
"""First-run setup wizard for Zabra (product plan Task 2.4).

Shown automatically when no user config exists; also reachable from
Settings -> "Run setup wizard again". Writes a complete config.json and
optionally enables logon autostart.

PySide6 + the injected api module (zabra). No pipeline logic lives here.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTime
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QMessageBox, QPushButton, QSlider, QTimeEdit,
    QVBoxLayout, QWizard, QWizardPage,
)

DARK = """
QWizard, QWizardPage { background:#101216; }
QLabel { color:#E8EAED; background:transparent; }
QLabel#muted { color:#9AA3B2; }
QLineEdit, QListWidget, QComboBox, QTimeEdit {
    background:#16181D; color:#E8EAED; border:1px solid #2A2E37;
    border-radius:6px; padding:4px;
}
QPushButton { background:#232733; color:#E8EAED; border:1px solid #2A2E37;
    border-radius:6px; padding:6px 12px; }
QPushButton:hover { border-color:#6C9BFF; }
QCheckBox { color:#E8EAED; spacing:8px; margin:0px; padding:0px; }
QSlider { background:transparent; }
QSlider::groove:horizontal { background:#2A2E37; height:6px; border-radius:3px; }
QSlider::sub-page:horizontal { background:#6C9BFF; border-radius:3px; }
QSlider::add-page:horizontal { background:#2A2E37; border-radius:3px; }
QSlider::handle:horizontal { background:#E8EAED; border:1px solid #6C9BFF;
    width:12px; margin:-5px 0px; border-radius:7px; }
"""


def _page(title, subtitle):
    p = QWizardPage()
    p.setTitle(title)
    p.setSubTitle(subtitle)
    lay = QVBoxLayout(p)
    lay.setSpacing(8)
    return p, lay


def _muted(text):
    lbl = QLabel(text)
    lbl.setObjectName("muted")
    lbl.setWordWrap(True)
    return lbl


class ZabraWizard(QWizard):
    def __init__(self, config_path, api, existing=None, parent=None):
        super().__init__(parent)
        self.api = api
        self.config_path = Path(config_path)
        cfg = dict(api.DEFAULT_CONFIG)
        if existing:
            cfg.update(existing)
            self._folders_confirmed = True
        else:
            # New users must choose their own folders; no personal defaults.
            self._folders_confirmed = False
            cfg["scan_folders"] = []
            cfg["output_dir"] = ""
            cfg["incomplete_dir"] = ""
        self.cfg = cfg

        self.setWindowTitle("Zabra setup")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setStyleSheet(DARK)
        self.setMinimumSize(560, 480)
        self.setButtonText(QWizard.WizardButton.FinishButton, "Save setup")

        # ---- 0: welcome ----
        p, lay = _page("Welcome to Zabra",
                       "Automatic movie/TV cleanup and encoding.")
        from pyside6_gui import logo_pixmap
        logo_lbl = QLabel()
        logo_lbl.setPixmap(logo_pixmap(self.api, 80))
        logo_lbl.setAlignment(Qt.AlignCenter)
        lay.insertWidget(0, logo_lbl)
        lay.addWidget(QLabel(
            "Zabra watches your download folders, renames scene releases to\n"
            "\"Title Year\" / \"Title Year S01E05\", encodes them to AV1, and\n"
            "keeps whichever file is smaller."))
        lay.addWidget(_muted(
            "Safety: originals are removed only after a verified encode, to the\n"
            "Recycle Bin or a folder you choose; unknown files are never cleaned.\n"
            "Ebook folders and unfinished downloads are never touched."))
        lay.addWidget(_muted(
            "This wizard sets your folders and preferences. Everything can be\n"
            "changed later in Settings."))
        lay.addStretch(1)
        self.addPage(p)

        # ---- 1: folders ----
        p, lay = _page("Folders", "Where downloads arrive and where finished files go.")
        lay.addWidget(QLabel("Watch folders (downloads arrive here):"))
        self.watch_list = QListWidget()
        for f in cfg.get("scan_folders") or []:
            self.watch_list.addItem(str(f))
        lay.addWidget(self.watch_list)
        row = QHBoxLayout()
        add = QPushButton("Add folder…")
        add.clicked.connect(self._add_watch)
        rem = QPushButton("Remove selected")
        rem.clicked.connect(self._remove_watch)
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("Output folder (finished encodes):"))
        self.out_edit = QLineEdit(str(cfg.get("output_dir") or ""))
        self.out_edit.setPlaceholderText(str(Path.home() / "Videos" / "Zabra"))
        self.out_edit.textEdited.connect(self._folders_chosen)
        lay.addLayout(self._browse_row(self.out_edit))
        lay.addWidget(QLabel("Incomplete folder (never touched):"))
        self.inc_edit = QLineEdit(str(cfg.get("incomplete_dir") or ""))
        self.inc_edit.setPlaceholderText("Choose a subfolder to leave untouched")
        lay.addLayout(self._browse_row(self.inc_edit))
        lay.addWidget(_muted(
            "Choose at least one watch folder and an output folder with Browse\n"
            "before you can continue."))
        lay.addWidget(_muted(
            "Files in the incomplete folder are never scanned, read, renamed,\n"
            "moved, or deleted."))
        self.remove_check = QCheckBox(
            "Remove the original after a successful encode")
        self.remove_check.setChecked(bool(cfg.get("remove_original", True)))
        lay.addWidget(self.remove_check)
        lay.addWidget(QLabel("Send removed originals to:"))
        self.remove_combo = QComboBox()
        self.remove_combo.addItem("Recycle Bin", "recycle")
        self.remove_combo.addItem("A folder I choose", "folder")
        self.remove_combo.setCurrentIndex(max(
            0, self.remove_combo.findData(cfg.get("remove_destination", "recycle"))))
        lay.addWidget(self.remove_combo)
        self.removed_edit = QLineEdit(str(cfg.get("removed_folder") or ""))
        lay.addLayout(self._browse_row(self.removed_edit))
        lay.addStretch(1)
        self.addPage(p)

        # ---- 2: quality ----
        p, lay = _page("Quality", "How much CPU each encode may use.")
        lay.addWidget(_muted(
            "AV1 encodes use the bundled factory preset. The next page lets you\n"
            "choose resolution, quality, speed, audio and subtitles."))
        lay.addWidget(_muted(
            "Encoding is CPU-heavy and runs only inside your active hours."))
        lay.addWidget(QLabel("Encoding speed"))
        self.cpu_levels = list(self.api.CPU_LEVELS)
        self.cpu_slider = QSlider(Qt.Orientation.Horizontal)
        self.cpu_slider.setRange(0, len(self.cpu_levels) - 1)
        self.cpu_slider.setSingleStep(1)
        self.cpu_slider.setPageStep(1)
        self.cpu_slider.setTickInterval(1)
        self.cpu_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.cpu_slider.setFixedHeight(34)
        self.cpu_slider.setValue(self.cpu_levels.index(
            self.api.normalize_cpu_usage(cfg.get("cpu_usage"))))
        lay.addWidget(self.cpu_slider)
        ticks = QHBoxLayout()
        ticks.setContentsMargins(8, 0, 8, 0)
        for i, name in enumerate(("Low", "Medium", "High", "Max")):
            if i:
                ticks.addStretch(1)
            lab = QLabel(name)
            lab.setObjectName("muted")
            lab.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            ticks.addWidget(lab, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addLayout(ticks)
        self.cpu_desc = _muted("")
        lay.addWidget(self.cpu_desc)
        self.cpu_slider.valueChanged.connect(self._on_cpu_changed)
        self._on_cpu_changed()
        lay.addStretch(1)
        self.addPage(p)

        # ---- 3: encode options ----
        p, lay = _page(
            "Encode options",
            "Sensible defaults are already selected — click Next to keep them.")
        wizard_labels = self.api.ENCODE_OPTION_LABELS
        wizard_options = self.api.normalize_encode_options(cfg)
        self.wiz_combos = {}
        option_rows = (
            ("max_resolution", "Max resolution"),
            ("quality", "Quality"),
            ("speed_preset", "Encode speed vs. compression"),
            ("audio_mode", "Audio"),
            ("subtitle_mode", "Subtitles"),
        )
        for key, title in option_rows:
            lay.addWidget(QLabel(title))
            combo = QComboBox()
            for value in self.api.ENCODE_OPTION_CHOICES[key]:
                combo.addItem(wizard_labels[key].get(value, str(value)), value)
            combo.setCurrentIndex(max(0, combo.findData(wizard_options[key])))
            lay.addWidget(combo)
            lay.addWidget(_muted(self.api.ENCODE_OPTION_DESCRIPTIONS[key]))
            self.wiz_combos[key] = combo
        lay.addStretch(1)
        self.addPage(p)

        # ---- 4: schedule ----
        p, lay = _page("Schedule", "When encodes may run, and startup behaviour.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Active hours:"))
        self.start_time = QTimeEdit()
        self.start_time.setDisplayFormat("HH:mm")
        self.end_time = QTimeEdit()
        self.end_time.setDisplayFormat("HH:mm")
        st = QTime.fromString(str(cfg.get("active_start", "08:00")), "HH:mm")
        en = QTime.fromString(str(cfg.get("active_end", "23:00")), "HH:mm")
        self.start_time.setTime(st if st.isValid() else QTime(8, 0))
        self.end_time.setTime(en if en.isValid() else QTime(23, 0))
        row.addWidget(self.start_time)
        row.addWidget(QLabel("to"))
        row.addWidget(self.end_time)
        row.addStretch(1)
        lay.addLayout(row)
        self.watch_check = QCheckBox("Watch folders automatically")
        self.watch_check.setChecked(bool(cfg.get("auto_watch", True)))
        lay.addWidget(self.watch_check)
        self.autostart_check = QCheckBox("Start Zabra when I log on")
        try:
            self.autostart_check.setChecked(bool(api.autostart_installed()))
        except Exception:
            self.autostart_check.setChecked(False)
        lay.addWidget(self.autostart_check)
        lay.addWidget(_muted(
            "Autostart uses a per-user Startup-folder shortcut — no administrator\n"
            "rights required. Scanning continues outside active hours; only encoding\n"
            "is restricted."))
        lay.addStretch(1)
        self.addPage(p)

    # ---- helpers ----
    def _on_cpu_changed(self, _value=None):
        self.cpu_desc.setText(
            self.api.CPU_DESCRIPTIONS[self.cpu_levels[self.cpu_slider.value()]])

    def _browse_row(self, edit):
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        b = QPushButton("Browse…")
        b.clicked.connect(lambda: self._browse(edit))
        row.addWidget(b)
        return row

    def _folders_chosen(self, _text=None):
        self._folders_confirmed = True

    def _browse(self, edit):
        d = QFileDialog.getExistingDirectory(self, "Choose folder", edit.text() or str(Path.home()))
        if d:
            edit.setText(d)
            self._folders_confirmed = True

    def _add_watch(self):
        d = QFileDialog.getExistingDirectory(self, "Choose watch folder", str(Path.home()))
        if not d:
            return
        self._folders_confirmed = True
        existing = [self.watch_list.item(i).text() for i in range(self.watch_list.count())]
        if d not in existing:
            self.watch_list.addItem(d)
            if not self.inc_edit.text().strip():
                self.inc_edit.setText(str(Path(d) / "Incomplete"))

    def _remove_watch(self):
        r = self.watch_list.currentRow()
        if r >= 0:
            self.watch_list.takeItem(r)

    def validateCurrentPage(self):
        if self.currentId() == 1:
            if not self._folders_confirmed:
                QMessageBox.warning(
                    self, "Folders",
                    "Choose a watch folder and an output folder with Browse.")
                return False
            watches = [self.watch_list.item(i).text() for i in range(self.watch_list.count())]
            if not watches:
                QMessageBox.warning(self, "Folders", "Add at least one watch folder.")
                return False
            if not self.out_edit.text().strip():
                QMessageBox.warning(self, "Folders", "Choose an output folder.")
                return False
            if self.remove_combo.currentData() == "folder":
                target = self.removed_edit.text().strip()
                if not target:
                    QMessageBox.warning(
                        self, "Folders",
                        "Choose a folder for removed originals.")
                    return False
                if self.api.inside_watch_folder(target, watches):
                    QMessageBox.warning(
                        self, "Folders",
                        "Removed originals cannot go inside a watch folder.")
                    return False
            dirs = watches + [self.out_edit.text().strip(), self.inc_edit.text().strip()]
            missing = [d for d in dirs if d and not Path(d).exists()]
            if missing:
                r = QMessageBox.question(
                    self, "Create folders?",
                    "These folders don't exist yet:\n\n" + "\n".join(missing) + "\n\nCreate them?")
                if r != QMessageBox.StandardButton.Yes:
                    return False
                for d in missing:
                    try:
                        Path(d).mkdir(parents=True, exist_ok=True)
                    except OSError as e:
                        QMessageBox.warning(self, "Folders", f"Could not create {d}:\n{e}")
                        return False
        return True


def collect_config(wiz):
    """Assemble the config dict from wizard fields (pure; unit-testable)."""
    cfg = dict(wiz.api.DEFAULT_CONFIG)
    cfg["scan_folders"] = [wiz.watch_list.item(i).text() for i in range(wiz.watch_list.count())]
    cfg["output_dir"] = wiz.out_edit.text().strip()
    cfg["incomplete_dir"] = wiz.inc_edit.text().strip()
    cfg["rename_and_tidy"] = bool(wiz.cfg.get("rename_and_tidy", True))
    cfg["remove_original"] = wiz.remove_check.isChecked()
    cfg["remove_destination"] = wiz.remove_combo.currentData()
    cfg["removed_folder"] = wiz.removed_edit.text().strip()
    cfg["active_start"] = wiz.start_time.time().toString("HH:mm")
    cfg["active_end"] = wiz.end_time.time().toString("HH:mm")
    cfg["auto_watch"] = wiz.watch_check.isChecked()
    cfg["cpu_usage"] = wiz.cpu_levels[wiz.cpu_slider.value()]
    cfg.update({key: combo.currentData()
                for key, combo in wiz.wiz_combos.items()})
    cfg.update(wiz.api.normalize_encode_options(cfg))
    return cfg


def run_wizard(config_path, api, existing=None):
    """Show the wizard; on accept, save config + create folders + autostart.
    Returns True when a config was written, False when cancelled."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        # Standalone wizard gets the same checkbox painter/theme as Settings.
        from pyside6_gui import apply_theme
        apply_theme(app)
    from pyside6_gui import set_app_icon
    set_app_icon(app, api)
    wiz = ZabraWizard(config_path, api, existing)
    if wiz.exec() != QWizard.DialogCode.Accepted:
        return False
    cfg = collect_config(wiz)
    api.save_json(config_path, cfg)
    for d in cfg["scan_folders"] + [cfg["output_dir"], cfg["incomplete_dir"]]:
        if d:
            try:
                Path(d).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
    try:
        if wiz.autostart_check.isChecked():
            ok, msg = api.install_autostart()
            if not ok:
                api.log.warning("wizard autostart: %s", msg)
        elif api.autostart_installed():
            api.remove_autostart()
    except Exception as e:
        api.log.warning("wizard autostart: %s", e)
    return True
