#!/usr/bin/env python3
"""Offscreen round-trip test: Settings and wizard persist every encode option."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PySide6.QtWidgets import QApplication, QWidget
import zabra as api
import pyside6_gui as gui
from wizard import ZabraWizard, collect_config

app = QApplication.instance() or QApplication([])
gui.apply_theme(app)

CHOICES = api.ENCODE_OPTION_CHOICES
TARGET = {
    "max_resolution": "720",
    "quality": "higher",
    "speed_preset": "faster",
    "audio_mode": "stereo_aac",
    "audio_bitrate": 256,
    "audio_languages": "eng, por",
    "subtitle_mode": "languages",
    "subtitle_languages": "por, spa",
    "container": "mp4",
    "deinterlace": "off",
}

with tempfile.TemporaryDirectory() as td:
    cfg_path = Path(td) / "config.json"
    cfg = api.load_config(cfg_path)
    paths = api.Paths(cfg_path, cfg)

    class Runner:
        def is_encoding(self): return True
        def update_config(self, c): pass
        def scan_once(self): pass

    saved = {}
    original_save = api.save_json
    api.save_json = lambda p, d: saved.update(d)
    try:
        dlg = gui.SettingsDialog(None, paths, cfg, api, Runner(), lambda *a: None)
        assert dlg.advanced_body.isHidden(), "Advanced must start collapsed"
        texts = [w.text() for w in dlg.findChildren(QWidget) if hasattr(w, "text")]
        assert not any("Active preset" in t or "encodes are refused" in t
                       for t in texts), texts
        assert "handbrake_cli" not in dlg.fields
        adv_texts = [w.text() for w in dlg.advanced_body.findChildren(QWidget)
                     if hasattr(w, "text")]
        assert any("Encoder: built in (AV1)" in t for t in adv_texts)
        assert not any("Encoder path" in t or "Backend:" in t
                       for t in adv_texts)
        dlg.advanced_toggle.click()
        assert not dlg.advanced_body.isHidden(), "Advanced must expand"

        for key, value in TARGET.items():
            if key in dlg.option_combos:
                combo = dlg.option_combos[key]
                index = combo.findData(value)
                assert index >= 0, (key, value)
                combo.setCurrentIndex(index)
            elif key == "audio_languages":
                dlg.audio_lang_edit.setText(value)
            elif key == "subtitle_languages":
                dlg.sub_lang_edit.setText(value)
        dlg.save()
    finally:
        api.save_json = original_save

    for key, value in TARGET.items():
        expected = (["eng", "por"] if key == "audio_languages" else
                    ["por", "spa"] if key == "subtitle_languages" else value)
        assert saved[key] == expected, (key, saved.get(key), expected)
    print("Settings saved every option:", saved["max_resolution"],
          saved["quality"], saved["audio_mode"], saved["container"])

    reloaded = api.load_config(cfg_path)  # no file -> defaults, use saved dict
    reloaded.update(saved)
    dlg2 = gui.SettingsDialog(None, paths, reloaded, api, Runner(), lambda *a: None)
    for key, value in TARGET.items():
        if key in dlg2.option_combos:
            assert dlg2.option_combos[key].currentData() == value, key
        elif key == "audio_languages":
            assert dlg2.audio_lang_edit.text().replace(" ", "") == value.replace(" ", "")
        elif key == "subtitle_languages":
            assert dlg2.sub_lang_edit.text().replace(" ", "") == value.replace(" ", "")
    assert dlg2.options_next.text() == "Applies to the next file."
    print("Settings reloaded every option; running-encode hint present")

    wiz = ZabraWizard(cfg_path, api, existing=reloaded)
    wizard_texts = [w.text() for w in wiz.findChildren(QWidget)
                    if hasattr(w, "text")]
    assert not any("preset 4" in t or "2-pass turbo" in t
                   or "Zabra Standard (recommended)" in t
                   for t in wizard_texts), wizard_texts
    assert "Encode options" in [wiz.page(i).title()
                                for i in wiz.pageIds()]
    for key, value in TARGET.items():
        if key in wiz.wiz_combos:
            combo = wiz.wiz_combos[key]
            combo.setCurrentIndex(combo.findData(value))
    wcfg = collect_config(wiz)
    assert wcfg["max_resolution"] == "720"
    assert wcfg["quality"] == "higher"
    assert wcfg["speed_preset"] == "faster"
    assert wcfg["audio_mode"] == "stereo_aac"
    assert wcfg["subtitle_mode"] == "languages"
    print("Wizard saved all five options on the Encode options page")

print("GUI OPTION ROUND-TRIP OK")
