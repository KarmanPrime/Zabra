# -*- mode: python ; coding: utf-8 -*-
# Root DEV onefile: do NOT embed the ~74 MB encoder. It would be unpacked into
# %TEMP% on every launch for nothing, because the app uses the renamed copy
# staged next to the exe at tools\ZabraEncoder.exe by build_encoder.ps1.
# The product onedir package (Zabra.product.spec) still bundles the encoder.

_datas = [("assets", "assets"), ("icon.ico", ".")]


a = Analysis(
    ['zabra.py'],
    pathex=[],
    binaries=[],
    datas=_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PySide6.QtQml',
        'PySide6.QtQuick',
        'PySide6.QtQuickWidgets',
        'PySide6.QtPdf',
        'PySide6.QtPdfWidgets',
        'PySide6.QtVirtualKeyboard',
    ],
    noarchive=False,
    optimize=0,
)

# Never ship unused Qt modules; Qt Virtual Keyboard is GPLv3/commercial only.
_QT_DROP = ('qt6virtualkeyboard', 'qtvirtualkeyboardplugin', 'qt6quick', 'qt6qml', 'qt6pdf', 'qpdf.dll')
def _keep(entry):
    name = entry[0].replace('\\', '/').rsplit('/', 1)[-1].lower()
    return not any(k in name for k in _QT_DROP)
a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Zabra',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
