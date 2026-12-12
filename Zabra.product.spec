# -*- mode: python ; coding: utf-8 -*-
# Zabra PRODUCT package: onedir, bundled renamed Zabra encoder
# + license texts + factory preset + compliance docs. UPX OFF (AV heuristics).
# Build via build-product.ps1. PyInstaller 6 puts datas in _internal/ (DATA_DIR).

a = Analysis(
    ['zabra.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('build-tools/encoder/ZabraEncoder.exe', 'backend'),
        ('tools/HandBrakeCLI/doc', 'backend/doc'),
        ('presets/zabra-standard.json', 'presets'),
        ('licenses', 'licenses'),
        ('LICENSE', '.'),
        ('NOTICE', '.'),
        ('THIRD-PARTY-NOTICES.md', '.'),
        ('SOURCE-OFFER.md', '.'),
        ('config.default.json', '.'),
        ('icon.ico', '.'),
        ('assets', 'assets'),
    ],
    hiddenimports=['hb_backend', 'platform_ops', 'wizard', 'savings'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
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
    [],
    exclude_binaries=True,
    name='Zabra',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
    version='app_version_info.txt',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Zabra',
)
