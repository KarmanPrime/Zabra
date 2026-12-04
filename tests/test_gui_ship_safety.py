#!/usr/bin/env python3
"""Offscreen tests for folder choice, wizard-again refresh, About / licences."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel,
                               QMessageBox, QPushButton, QWidget)
import zabra as api
import pyside6_gui as gui
import wizard as wizard_mod

app = QApplication.instance() or QApplication([])
gui.apply_theme(app)


class Runner:
    def is_encoding(self): return False
    def update_config(self, c): pass
    def scan_once(self): pass


with tempfile.TemporaryDirectory() as td:
    cfg_path = Path(td) / "config.json"
    cfg = api.load_config(cfg_path)
    paths = api.Paths(cfg_path, cfg)
    dlg = gui.SettingsDialog(None, paths, cfg, api, Runner(), lambda *a: None)
    assert dlg.rename_check.isChecked() and dlg.remove_check.isChecked()
    assert dlg.remove_combo.currentData() == "recycle"
    assert "removed_folder" in dlg.fields
    texts = [w.text() for w in dlg.findChildren(QWidget) if hasattr(w, "text")]
    assert not any("set its path" in t.lower() for t in texts)
    assert any("About / licences" in t for t in texts)
    print("Settings has rename/remove cards and About button")

    # About / licences
    about = gui.LicensesDialog(None, api)
    assert len(about.COMPONENTS) == 6
    assert any("Zabra 0.4.0" in w.text()
               for w in about.findChildren(QLabel))
    assert any("Encoder: built in (AV1)" in w.text()
               for w in about.findChildren(QLabel))
    for row, (_name, _lic, filename) in enumerate(about.COMPONENTS):
        licence_file = about.licence_root / filename
        assert licence_file.is_file(), licence_file
        about.component_list.setCurrentRow(row)
        about._show_licence(about.component_list.item(row))
        assert len(about.licence_text.toPlainText()) > 500, filename
    spec = (ROOT / "Zabra.product.spec").read_text(encoding="utf-8")
    assert "('licenses', 'licenses')" in spec
    print("About shows every licence and all six files exist")

    # Wizard: folders must be chosen.
    wiz = wizard_mod.ZabraWizard(cfg_path, api)
    wiz.currentId = lambda: 1  # offscreen wizard has no live current page
    warnings = []
    with patch.object(QMessageBox, "warning", side_effect=lambda *a, **k: warnings.append(a)), \
         patch.object(QMessageBox, "question",
                      return_value=QMessageBox.StandardButton.Yes):
        assert wiz.validateCurrentPage() is False
    assert warnings
    watch = Path(td) / "watch"
    output = Path(td) / "output"
    watch.mkdir()
    output.mkdir()
    with patch.object(QFileDialog, "getExistingDirectory", return_value=str(watch)):
        add = next(b for b in wiz.findChildren(QPushButton)
                   if "Add folder" in b.text())
        add.click()
    with patch.object(QFileDialog, "getExistingDirectory", return_value=str(output)):
        wiz._browse(wiz.out_edit)
    with patch.object(QMessageBox, "question",
                      return_value=QMessageBox.StandardButton.Yes):
        assert wiz.validateCurrentPage() is True
    collected = wizard_mod.collect_config(wiz)
    assert collected["scan_folders"] == [str(watch)]
    assert collected["output_dir"] == str(output)
    assert collected["rename_and_tidy"] is True
    assert collected["remove_original"] is True
    assert collected["remove_destination"] == "recycle"
    print("Wizard requires chosen folders and saves cleanup defaults")

    # Wizard-again refresh + Save round-trip for scan folders.
    folders = [str(watch), str(output)]
    new_cfg = dict(cfg)
    new_cfg["scan_folders"] = folders
    new_cfg["output_dir"] = str(output)
    new_cfg["rename_and_tidy"] = False
    with patch.object(wizard_mod, "run_wizard",
                      side_effect=lambda p, a, existing=None: (
                          api.save_json(p, new_cfg), True)[1]), \
         patch.object(QMessageBox, "information"):
        dlg.run_wizard_again()
    assert dlg.fields["scan_folders"].text() == ";".join(folders), \
        dlg.fields["scan_folders"].text()
    assert not dlg.rename_check.isChecked()
    saved = {}
    with patch.object(api, "save_json", side_effect=lambda p, d: saved.update(d)):
        dlg.save()
    assert saved["scan_folders"] == folders, saved["scan_folders"]
    print("Wizard-again refresh + Save round-trips scan folders")

    # collect_config keeps the existing rename toggle.
    cfg_false = dict(cfg)
    cfg_false["rename_and_tidy"] = False
    wiz2 = wizard_mod.ZabraWizard(cfg_path, api, existing=cfg_false)
    assert wizard_mod.collect_config(wiz2)["rename_and_tidy"] is False
    print("Wizard-again keeps rename toggle off")

    # Settings: folder destination cannot be blank or inside a watch folder.
    bad_cfg = dict(cfg)
    bad_cfg["remove_destination"] = "folder"
    bad_cfg["removed_folder"] = ""
    bad_cfg["scan_folders"] = [str(watch)]
    d2 = gui.SettingsDialog(None, api.Paths(cfg_path, bad_cfg), bad_cfg,
                            api, Runner(), lambda *a: None)
    warnings = []
    saved = {}
    with patch.object(QMessageBox, "warning",
                      side_effect=lambda *a, **k: warnings.append(a)), \
         patch.object(api, "save_json",
                      side_effect=lambda p, d: saved.update(d)):
        d2.save()
    assert warnings and not saved, warnings
    warnings.clear()
    d2.fields["removed_folder"].setText(str(watch))
    with patch.object(QMessageBox, "warning",
                      side_effect=lambda *a, **k: warnings.append(a)), \
         patch.object(api, "save_json",
                      side_effect=lambda p, d: saved.update(d)):
        d2.save()
    assert warnings and not saved, warnings
    print("Settings refuses blank or watch-internal removed-origins folder")

    # Wizard: same validation on the folders page.
    wcfg = dict(cfg)
    wcfg["scan_folders"] = [str(watch)]
    wcfg["output_dir"] = str(output)
    wcfg["remove_destination"] = "folder"
    wcfg["removed_folder"] = ""
    wiz3 = wizard_mod.ZabraWizard(cfg_path, api, existing=wcfg)
    wiz3.currentId = lambda: 1
    warnings = []
    with patch.object(QMessageBox, "warning",
                      side_effect=lambda *a, **k: warnings.append(a)), \
         patch.object(QMessageBox, "question",
                      return_value=QMessageBox.StandardButton.Yes):
        assert wiz3.validateCurrentPage() is False
    assert warnings
    warnings.clear()
    wiz3.removed_edit.setText(str(watch / "sub"))
    with patch.object(QMessageBox, "warning",
                      side_effect=lambda *a, **k: warnings.append(a)), \
         patch.object(QMessageBox, "question",
                      return_value=QMessageBox.StandardButton.Yes):
        assert wiz3.validateCurrentPage() is False
    assert warnings
    print("Wizard refuses blank or watch-internal removed-origins folder")

print("GUI SHIP SAFETY OK")
