# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for G95WizardSetup.exe (installer containing the app EXE)."""
import os
from PyInstaller.utils.hooks import collect_all

HERE = os.path.dirname(os.path.abspath(SPEC))
datas = [(os.path.join(HERE, "payload"), "payload")]
binaries = []
hiddenimports = ["install_common", "customtkinter"]
d, b, h = collect_all("customtkinter")
datas += d
binaries += b
hiddenimports += h

a = Analysis(
    [os.path.join(HERE, "installer_app.py")],
    pathex=[HERE],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="G95WizardSetup", debug=False, bootloader_ignore_signals=False,
    strip=False, upx=True, upx_exclude=[], runtime_tmpdir=None,
    console=False, disable_windowed_traceback=False, argv_emulation=False,
    target_arch=None, codesign_identity=None, entitlements_file=None,
)
