"""Shared install/uninstall helpers (shortcuts + Add/Remove Programs entry)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

APP_NAME = "G95 工具箱"
APP_EXE = "G95Wizard.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\G95Wizard"


def default_install_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    # Keep program files separate from %LOCALAPPDATA%\G95Wizard, which stores
    # the user's LUT library/backups.  Uninstall must never delete user data.
    return os.path.join(base, "Programs", "G95Wizard")


def user_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "G95Wizard")


def installed_exe() -> str:
    return os.path.join(default_install_dir(), APP_EXE)


def registered_install_dir() -> str:
    """Return the actual install folder from the uninstall registry entry."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            target = winreg.QueryValueEx(k, "InstallLocation")[0]
            if target:
                return str(target)
    except Exception:
        pass
    return default_install_dir()


def is_installed() -> bool:
    return os.path.isfile(installed_exe())


def _ps_shortcut(lnk: str, target: str, workdir: str) -> None:
    os.makedirs(os.path.dirname(lnk), exist_ok=True)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{lnk}'); "
        f"$s.TargetPath = '{target}'; "
        f"$s.WorkingDirectory = '{workdir}'; "
        f"$s.IconLocation = '{target},0'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True, creationflags=0x08000000,  # CREATE_NO_WINDOW
    )


def start_menu_shortcut() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu",
                        "Programs", f"{APP_NAME}.lnk")


def desktop_shortcut() -> str:
    home = os.path.expanduser("~")
    desktop = os.path.join(home, "Desktop")
    if not os.path.isdir(desktop):
        # OneDrive-redirected Desktop fallback
        od = os.environ.get("OneDrive")
        if od:
            desktop = os.path.join(od, "Desktop")
    return os.path.join(desktop, f"{APP_NAME}.lnk")


def create_shortcuts(target: str, desktop: bool = True) -> list[str]:
    workdir = os.path.dirname(target)
    made = []
    _ps_shortcut(start_menu_shortcut(), target, workdir)
    made.append(start_menu_shortcut())
    if desktop:
        _ps_shortcut(desktop_shortcut(), target, workdir)
        made.append(desktop_shortcut())
    return made


def remove_shortcuts() -> None:
    for p in (start_menu_shortcut(), desktop_shortcut()):
        try:
            if os.path.isfile(p):
                os.remove(p)
        except Exception:
            pass


def write_uninstall_registry(version: str = "1.0", target: str | None = None) -> None:
    import winreg
    target = target or installed_exe()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, "G95 NOVA project")
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ,
                          os.path.dirname(target))
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, target)
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ,
                          f'"{target}" --uninstall')
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def remove_uninstall_registry() -> None:
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except FileNotFoundError:
        pass


def schedule_self_delete(folder: str) -> None:
    """Delete the install folder after this process exits (with retries)."""
    bat = os.path.join(tempfile.gettempdir(), "g95wizard_uninstall.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write("@echo off\r\n")
        # Should ideally take 1-2 s.  Do not use `timeout`: it fails immediately
        # in a hidden/no-console process, so the retry loop would spin and quit
        # before the app has exited.
        f.write("ping -n 3 127.0.0.1 >nul\r\n")
        f.write("for /l %%i in (1,1,30) do (\r\n")
        f.write(f'  if not exist "{folder}" goto done\r\n')
        f.write(f'  rmdir /s /q "{folder}" 2>nul\r\n')
        f.write(f'  if not exist "{folder}" goto done\r\n')
        f.write("  ping -n 2 127.0.0.1 >nul\r\n")
        f.write(")\r\n")
        f.write(":done\r\n")
        f.write('del "%~f0"\r\n')
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000)
