#!/usr/bin/env python3
"""G95 Wizard backend: base build, SD-card safety, camera service mode, LUT pack.

This module is deliberately GUI-free so it can be unit-tested headlessly and
reused by the PyInstaller EXE.
"""
from __future__ import annotations

import ctypes
import glob
import hashlib
import json
import os
import shutil
import struct
import sys
import threading
import time
import webbrowser
import zipfile
import zlib

WIZARD_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(WIZARD_DIR)
TOOLS = os.path.join(ROOT, "g95-tools")
LIB = os.path.join(WIZARD_DIR, "lib")
ASSETS = os.path.join(WIZARD_DIR, "assets")
PATCHES = os.path.join(WIZARD_DIR, "patches")
sys.path.insert(0, TOOLS)
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(WIZARD_DIR, "tools"))

import g95_sdcard as SD                                            # noqa: E402

OFFICIAL_SHA = "b9a1511d72765dcd7c31f964802a99b8e8e2d86ff6a333762af46b541d8f572c"
BASE_SHA = "68eb2f0a3ef3f36291ff3c5c685ba0415e7392b5105a9dee336cb8e99cec823c"
LDR_SHA = "2a465e059785f6ae2ba416bb34bfe87f538f18b225cc779be982d447244cab02"
FONT_SHA = "7f706a1be4931d4fe0f59e0551dd3d06e012f98fdf9fa1e7f8c49c543eab74fe"
LUT_PACK_SHA = "1d38b1832100f6c4e3b6ccda70ac9fc8d3745977e8d982e765b29cf3961a7812"
# Experimental Film-Luts 24 edition: names and tables are baked into this plugin;
# the matching pack has the same 24 tables for the card. No pack-name reader needed.
LDR_FILMLUTS_SHA = "fd77493ed336d2ee47cd224a6ec117950d01abccb8d6bd470453fca5f0163832"
FONT_FILMLUTS_SHA = "affb6a060c4d9933f7ed5daa3421c9aa615ebca63dc0b08e845596cfd8e7bc9b"
LUT_PACK_FILMLUTS_SHA = "2a559b03612c9a2d4feafba157e0d72b795ce26665a5694f1b8a8abdfb2cfdc4"
# General per-slot names edition: reads A:\G95NAMES.BIN; names are no longer baked.
LDR_NAMES_SHA = "22d0f073f7a3d2521f7e0357d99656028708daafb6fd472fff47a02886118eb3"
FONT_NAMES_SHA = "53d6ffe37747fcfe7faffc6976ff490526c3bbaab5271ba277a713b3b192ba41"
NAMES_FILE = "G95NAMES.BIN"
OFFICIAL_PAGE = "https://av.jpn.support.panasonic.com/support/global/cs/dsc/download/fts/dl/g95_dl.html"

BASE_NAME = "G95__V13.bin"
RESCUE_NAME = "MC381.upd"
OFFICIAL_BIN_NAME = "G95__V12.bin"
PLUGIN_NAMES = ("G95LDR.BIN", "G95FONT.BIN", "G95LUTS.BIN", "G95NAMES.BIN")
FORBIDDEN_ALWAYS = ("MC381e.upd",)

SERVICE_CONTROL_ADDR = 0x80208000
SERVICE_CONTROL_VALUE = 0x2BFE
POSTBOOT_HOOK_RT = 0x847F0030
POSTBOOT_HOOK_EXPECT = bytes.fromhex("cff7e6ff")

# Auto-find and manual zip-pick can run at the same time (the install page
# starts a background scan).  Serialize official-file extraction/caching so
# they cannot read/write the same cached MC381.upd concurrently.
_OFFICIAL_LOCK = threading.RLock()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def asset(name: str) -> str:
    return os.path.join(ASSETS, name)


def user_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    p = os.path.join(base, "G95Wizard")
    os.makedirs(p, exist_ok=True)
    return p


# ---------------------------------------------------------------------------
# Official firmware: find/download/cache (never redistributed with the tool)
# ---------------------------------------------------------------------------
def official_dirs() -> list[str]:
    home = os.path.expanduser("~")
    out = []
    for name in ("Downloads", "Desktop", "Documents"):
        p = os.path.join(home, name)
        if os.path.isdir(p):
            out.append(p)
    # Let users drop the official file next to the EXE / app.
    out.append(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))
    out.append(os.getcwd())
    return out


def cache_official(src: str) -> str:
    """Copy a verified official file into the app data dir and verify again."""
    if sha256_file(src) != OFFICIAL_SHA:
        raise RuntimeError("不是官方 V1.2 文件（SHA 不匹配）")
    dst_dir = os.path.join(user_data_dir(), "official")
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, RESCUE_NAME)
    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copy2(src, dst)
    if sha256_file(dst) != OFFICIAL_SHA:
        raise RuntimeError("缓存官方固件后 SHA 不匹配")
    return dst


def resolve_official_file(path: str) -> str:
    """Accept a .zip / .bin / .upd and return a verified cached official file.

    Novices usually download G95__V12.zip and do not know how to unzip it, so
    the file picker accepts the zip directly and extracts the matching .bin.
    """
    with _OFFICIAL_LOCK:
        if not os.path.isfile(path):
            raise RuntimeError("文件不存在")
        if path.lower().endswith(".zip"):
            got = _scan_zip(path)
            if not got:
                raise RuntimeError(
                    "这个 ZIP 里没有找到官方 G95 V1.2 固件。\n"
                    "请确认下载的是 G95 的 G95__V12.zip（不是别的机型/别的版本），"
                    "或者重新下载一次。")
            return cache_official(got)
        if sha256_file(path) != OFFICIAL_SHA:
            raise RuntimeError(
                "这不是官方 G95 V1.2 固件（SHA 不匹配）。\n"
                "请确认文件没有下错、没有损坏；也可以直接选官网下载的 G95__V12.zip。")
        return cache_official(path)


def _scan_zip(path: str) -> str | None:
    """Extract a matching .bin/.upd from a Panasonic firmware zip."""
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir() or not info.filename.lower().endswith((".bin", ".upd")):
                    continue
                if info.file_size > 110 * 1024 * 1024:
                    continue
                tmp_dir = os.path.join(user_data_dir(), "official_tmp")
                os.makedirs(tmp_dir, exist_ok=True)
                out = os.path.join(tmp_dir, os.path.basename(info.filename))
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if sha256_file(out) == OFFICIAL_SHA:
                    return out
                os.remove(out)
    except Exception:
        return None
    return None


def find_official_file(dirs: list[str] | None = None) -> dict:
    with _OFFICIAL_LOCK:
        return _find_official_file(dirs)


def _find_official_file(dirs: list[str] | None = None) -> dict:
    """Scan common folders for a file whose SHA is the official V1.2.

    Returns {'path': verified path or '', 'scanned': [...], 'candidates': [...]}.
    """
    folders = dirs or official_dirs()
    scanned, candidates = [], []
    cached = os.path.join(user_data_dir(), "official", RESCUE_NAME)
    if os.path.isfile(cached):
        try:
            if sha256_file(cached) == OFFICIAL_SHA:
                return {"path": cached, "scanned": folders, "candidates": [cached]}
        except Exception:
            pass
    for d in folders:
        if not os.path.isdir(d):
            continue
        found = []
        for pat in ("*.upd", "*.bin", "*.zip"):
            found += glob.glob(os.path.join(d, pat))
            # Browsers often extract into a subfolder such as
            # Downloads/G95__V12/G95__V12.bin; scan one level down.
            found += glob.glob(os.path.join(d, "*", pat))
        seen = set()
        for p in found:
            if p in seen or not os.path.isfile(p):
                continue
            seen.add(p)
            scanned.append(p)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            low = p.lower()
            if low.endswith(".zip"):
                got = _scan_zip(p)
                if got:
                    return {"path": cache_official(got), "scanned": scanned,
                            "candidates": [p, got]}
                continue
            if not (90 * 1024 * 1024 <= size <= 110 * 1024 * 1024):
                candidates.append(p)
                continue
            try:
                if sha256_file(p) == OFFICIAL_SHA:
                    return {"path": cache_official(p), "scanned": scanned,
                            "candidates": [p]}
            except Exception:
                pass
            candidates.append(p)
    return {"path": "", "scanned": scanned, "candidates": candidates}


def open_official_page() -> None:
    webbrowser.open(OFFICIAL_PAGE)


# ---------------------------------------------------------------------------
# Volume / card helpers
# ---------------------------------------------------------------------------
DRIVE_REMOVABLE = 2


def drive_type(root: str) -> int:
    try:
        return int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except Exception:
        return 0


def is_removable(root: str) -> bool:
    return drive_type(root) == DRIVE_REMOVABLE


def volume_info(root: str) -> dict:
    root = root.rstrip("\\/") + "\\"
    free = ctypes.c_ulonglong(0)
    total = ctypes.c_ulonglong(0)
    try:
        ctypes.windll.kernel32.GetDiskFreeSpaceExW(
            ctypes.c_wchar_p(root), ctypes.byref(free), ctypes.byref(total), None)
    except Exception:
        pass
    fs = ""
    try:
        name = ctypes.create_unicode_buffer(64)
        fsname = ctypes.create_unicode_buffer(64)
        ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), name, 64, None, None, None, fsname, 64)
        fs = fsname.value
    except Exception:
        pass
    return {"root": root, "free": free.value, "total": total.value, "fs": fs}


def find_cards() -> list[dict]:
    out = []
    for root, names in SD.find_cards():
        info = volume_info(root)
        info["names"] = names
        out.append(info)
    return out


def root_firmware_files(root: str) -> list[str]:
    root = root.rstrip("\\/") + "\\"
    out = []
    try:
        for n in os.listdir(root):
            if n.lower().endswith((".bin", ".upd")):
                out.append(n)
    except OSError:
        pass
    return sorted(out)


def forbidden_firmware(root: str) -> list[str]:
    return [f for f in root_firmware_files(root)
            if f.lower() in {x.lower() for x in FORBIDDEN_ALWAYS}]


def ensure_no_forbidden_firmware(root: str) -> None:
    bad = forbidden_firmware(root)
    if bad:
        raise RuntimeError(
            "卡根有 MC381e.upd：这个文件会永久抹掉机身工厂校准，已拒绝写入。\n"
            "请先把 MC381e.upd 从卡根删除；做救砖卡时工具会自动清除它。")


def preflight_base_card(root: str) -> dict:
    """Return {'ok': bool, 'problems': [...], 'warnings': [...], ...}."""
    problems, warnings = [], []
    if not is_removable(root):
        problems.append("这个盘不是可移动 SD 卡（拒绝写入）")
    info = volume_info(root)
    if info["free"] and info["free"] < 120 * 1024 * 1024:
        problems.append(f"SD 卡剩余空间不足 120 MB（当前 {info['free']/1e6:.1f} MB）")
    if info["fs"] and info["fs"].upper() not in ("EXFAT",):
        warnings.append(f"文件系统是 {info['fs']}，建议 exFAT（相机对旧卡/非 exFAT 兼容性差）")
    files = root_firmware_files(root)
    if "MC381e.upd" in [f.lower() for f in files]:
        problems.append("卡上有 MC381e.upd：绝对不能用（会永久抹掉工厂校准）")
    others = [f for f in files if f != BASE_NAME]
    if others:
        warnings.append("刷底座前会删除卡上的其他固件文件：" + ", ".join(others))
    if "G95LDR.BIN" in files or "G95FONT.BIN" in files:
        warnings.append("卡上有插件文件；刷底座会把它们删掉（底座装好后要重新写插件）")
    return {"ok": not problems, "problems": problems, "warnings": warnings,
            "files": files, "info": info}


def _atomic_write(dst: str, data: bytes, chunk: int = 1 << 16) -> None:
    tmp = dst + ".NEW"
    with open(tmp, "wb") as f:
        for i in range(0, len(data), chunk):
            f.write(data[i:i + chunk])
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, dst)


def write_bytes_verified(root: str, data: bytes, name: str) -> str:
    root = root.rstrip("\\/") + "\\"
    if not is_removable(root):
        raise RuntimeError(f"{root} 不是可移动 SD 卡，拒绝写入")
    ensure_no_forbidden_firmware(root)
    dst = os.path.join(root, name)
    _atomic_write(dst, data)
    back = open(dst, "rb").read()
    if back != data:
        raise RuntimeError(f"写入校验失败：{name}")
    return sha256_bytes(data)


def write_file_verified(root: str, src: str, name: str) -> str:
    # Read the source before touching the card: the source may itself be a
    # firmware file that the caller is about to clean from the card root.
    data = open(src, "rb").read()
    return write_bytes_verified(root, data, name)


def write_base_card(root: str, base_path: str, log=print) -> dict:
    pf = preflight_base_card(root)
    for w in pf["warnings"]:
        log("注意：" + w)
    if not pf["ok"]:
        raise RuntimeError("；".join(pf["problems"]))
    data = open(base_path, "rb").read()
    root = root.rstrip("\\/") + "\\"
    # Base-flash rule: the card root must contain only the base image.
    for f in root_firmware_files(root):
        if f == BASE_NAME:
            continue
        os.remove(os.path.join(root, f))
        log(f"已移除卡上旧固件：{f}")
    sha = write_bytes_verified(root, data, BASE_NAME)
    left = root_firmware_files(root)
    if left != [BASE_NAME]:
        raise RuntimeError(f"底座卡清理/写入异常，卡上仍有：{left}")
    log(f"底座卡完成：{BASE_NAME}  {sha[:16]}…（卡上只有这一个固件文件）")
    return {"sha256": sha, "files": left}


def remove_firmware_from_card(root: str, log=print) -> list[str]:
    """Remove official/base firmware files after the camera has been flashed.

    Keep plugin files (G95LDR.BIN etc.) untouched.  Leaving G95__V13.bin on
    the card makes the camera show a firmware-update prompt on every playback.
    """
    root = root.rstrip("\\/") + "\\"
    names = {BASE_NAME.lower(), OFFICIAL_BIN_NAME.lower(), RESCUE_NAME.lower()}
    removed = []
    for f in root_firmware_files(root):
        if f.lower() not in names:
            continue
        try:
            os.remove(os.path.join(root, f))
        except OSError as exc:
            log(f"清理固件失败：{f}（{exc}）")
            continue
        removed.append(f)
        log(f"已删除卡上固件：{f}（防止相机按回放提示更新）")
    return removed


def write_plugin_card(root: str, log=print,
                      ldr: str | None = None, font: str | None = None,
                      lut_pack: str | None = None, names: str | None = None,
                      remove_firmware: bool = False) -> dict:
    root = root.rstrip("\\/") + "\\"
    if not is_removable(root):
        raise RuntimeError(f"{root} 不是可移动 SD 卡，拒绝写入")
    items = []
    if ldr:
        items.append((ldr, "G95LDR.BIN"))
    if font:
        items.append((font, "G95FONT.BIN"))
    if lut_pack:
        items.append((lut_pack, "G95LUTS.BIN"))
    if names:
        items.append((names, NAMES_FILE))
    if not items:
        raise ValueError("没有要写入的插件文件")
    out = {}
    for src, name in items:
        sha = write_file_verified(root, src, name)
        out[name] = sha
        log(f"写入 {name}  {sha[:16]}…")
    if "G95LDR.BIN" in out and "G95FONT.BIN" not in out:
        log("注意：只写了 G95LDR.BIN，没有 G95FONT.BIN；LDR/FONT 必须成对。")
    if remove_firmware:
        remove_firmware_from_card(root, log)
    return out


# ---------------------------------------------------------------------------
# Base build
# ---------------------------------------------------------------------------
def build_base_image(official_path: str, out_path: str, log=print) -> dict:
    import base_build as BB
    log("校验官方 V1.2 …")
    if sha256_file(official_path) != OFFICIAL_SHA:
        raise RuntimeError("这不是官方 V1.2 文件（SHA 不匹配）")
    log("构建底座（解密/打补丁/重加密，约 1 分钟）…")
    report = BB.build(official_path, out_path, PATCHES, os.path.join(LIB, "g95_key.txt"))
    log(f"底座构建完成：{report['output']['sha256'][:16]}…  地址审计 PASS")
    return report


# ---------------------------------------------------------------------------
# Camera service mode
# ---------------------------------------------------------------------------
def find_camera(log=print):
    try:
        import g95_native as native
    except SystemExit as e:
        raise RuntimeError(f"USB 组件缺失：{e}")
    try:
        n = native.Native(enable=True)
    except SystemExit as e:
        raise RuntimeError(f"USB 初始化失败：{e}")
    except Exception as e:
        raise RuntimeError(f"未检测到相机（服务模式/WinUSB 驱动？）：{e}")
    try:
        ctrl = n.read16(SERVICE_CONTROL_ADDR)
    except Exception as e:
        close_camera(n)
        raise RuntimeError(f"读取服务模式控制点失败：{e}")
    if ctrl != SERVICE_CONTROL_VALUE:
        close_camera(n)
        raise RuntimeError(f"控制点不是 0x2BFE（读到 {ctrl:#06x}）——相机不在服务模式")
    log("相机在线：服务模式，控制点 0x2BFE")
    return n


def close_camera(n) -> None:
    try:
        n.util.dispose_resources(n.dev)
    except Exception:
        pass


def arm_camera(n, log=print) -> dict:
    import g95_policy_probe as probe
    d = user_data_dir()
    probe.SNAPSHOT = os.path.join(d, "policy_snapshot.json")
    probe.UNLOCK_SNAPSHOT = os.path.join(d, "unlock_snapshot.json")
    probe.log = log
    try:
        probe.do_arm2(n)
    except Exception:
        try:
            probe.do_disarm2(n)
            log("arm2 失败，已尝试恢复原值")
        except Exception:
            log("arm2 失败，恢复也失败；请拔电池 5–10 秒")
        raise
    return {"snapshot": probe.UNLOCK_SNAPSHOT}


def verify_camera(n, log=print) -> dict:
    out = {}
    try:
        ctrl = n.read16(SERVICE_CONTROL_ADDR)
        out["control"] = ctrl
        hook = bytes(n.read_block(POSTBOOT_HOOK_RT)[:4])
        out["postboot_hook"] = hook.hex()
        out["hook_ok"] = hook == POSTBOOT_HOOK_EXPECT
        guard = bytes(n.read_block(0x847C0E00)[:4])
        out["guard"] = guard.hex()
    except Exception as e:
        out["error"] = str(e)
        return out
    log(f"服务模式控制点：{ctrl:#06x}")
    log(f"postboot1 挂点：{out['postboot_hook']} "
        f"({'OK' if out['hook_ok'] else '不匹配'})")
    log(f"loader guard：{out['guard']}")
    return out


# ---------------------------------------------------------------------------
# Rescue
# ---------------------------------------------------------------------------
def rescue_preflight(path: str) -> dict:
    if not os.path.isfile(path):
        raise RuntimeError("救砖包文件不存在")
    sha = sha256_file(path)
    if sha != OFFICIAL_SHA:
        raise RuntimeError("救砖包不是官方 MC381.upd（SHA 不匹配）")
    sys.path.insert(0, TOOLS)
    import lumix_upd as upd
    rep = upd.parse(open(path, "rb").read(), strict=True)
    if rep.get("model") != "MC381":
        raise RuntimeError(f"救砖包型号不对：{rep.get('model')!r}")
    return {"sha256": sha, "model": rep.get("model")}


def write_rescue_card(root: str, rescue_path: str,
                      target_name: str = RESCUE_NAME, log=print) -> dict:
    rescue_preflight(rescue_path)
    if target_name not in (RESCUE_NAME, OFFICIAL_BIN_NAME):
        raise ValueError(f"不支持的卡上文件名：{target_name}")
    # Read and verify before deleting anything: users often keep MC381.upd on
    # the SD root itself, and the cleanup below removes every root .bin/.upd.
    data = open(rescue_path, "rb").read()
    if sha256_bytes(data) != OFFICIAL_SHA:
        raise RuntimeError("官方固件不是 G95 V1.2（SHA 不匹配）")
    root = root.rstrip("\\/") + "\\"
    if not is_removable(root):
        raise RuntimeError("不是可移动 SD 卡，拒绝写入")
    files = root_firmware_files(root)
    info = volume_info(root)
    reclaim = 0
    for f in files:
        try:
            reclaim += os.path.getsize(os.path.join(root, f))
        except OSError:
            pass
    if info.get("free") and info["free"] + reclaim < len(data) + 1024 * 1024:
        raise RuntimeError(
            f"SD 卡空间不足：需要约 {len(data) / 1e6:.1f} MB，"
            f"可用约 {(info['free'] + reclaim) / 1e6:.1f} MB")
    for f in files:
        os.remove(os.path.join(root, f))
        log(f"已移除：{f}")
    sha = write_bytes_verified(root, data, target_name)
    left = root_firmware_files(root)
    if left != [target_name]:
        raise RuntimeError(f"卡写入异常，卡上仍有：{left}")
    log(f"卡完成：{target_name}  {sha[:16]}…")
    return {"sha256": sha, "files": left, "name": target_name}
