# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the G95 工具箱 (onedir folder build).

The app is intentionally packaged as a folder, not one-file: launching does
not unpack 40+ MB to a temp directory, so open/close is much faster.
"""
import os
from PyInstaller.utils.hooks import collect_all

HERE = os.path.dirname(os.path.abspath(SPEC))
WIZ = HERE
TOOLS = os.path.join(os.path.dirname(HERE), "g95-tools")

datas = [
    (os.path.join(WIZ, "assets"), "assets"),
    (os.path.join(WIZ, "patches"), "patches"),
    (os.path.join(WIZ, "lib"), "lib"),
]
binaries = []
hiddenimports = [
    "core", "luts", "cube", "preview", "preview_window", "base_build", "install_common",
    "g95_sdcard", "g95_native", "g95_service", "g95_policy_probe",
    "g95_addr", "g95_addr_audit", "g95_build_base",
    "lumix_upd", "lumix_aes5", "g95_lut_select", "g95_lut_compose",
    "capstone", "usb", "usb.core", "usb.util", "libusb_package",
]
for pkg in ("customtkinter", "usb", "libusb_package"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [os.path.join(WIZ, "app.py")],
    pathex=[WIZ, TOOLS],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="G95Wizard",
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
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="G95Wizard",
)
