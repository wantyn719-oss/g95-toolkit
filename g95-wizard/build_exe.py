"""Build the onedir Windows app with PyInstaller.

Usage:  python g95-wizard/build_exe.py
Output: g95-wizard/dist/G95Wizard/G95Wizard.exe (+ support files)
"""
import os
import PyInstaller.__main__

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
PyInstaller.__main__.run([
    "G95Wizard.spec",
    "--noconfirm",
    "--distpath=dist",
    "--workpath=build",
])
print("built dist/G95Wizard/G95Wizard.exe (onedir)")
