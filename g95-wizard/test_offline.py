#!/usr/bin/env python3
"""Offline regression for the G95 Wizard backend.

Usage:
  python g95-wizard/test_offline.py            # fast checks + simulated card
  python g95-wizard/test_offline.py --full     # also rebuild the base (≈1 min)
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "g95-tools"))

import core
import luts
import preview


def check_assets() -> None:
    assert core.sha256_file(core.asset("G95LDR.BIN")) == core.LDR_SHA
    assert core.sha256_file(core.asset("G95FONT.BIN")) == core.FONT_SHA
    assert core.sha256_file(core.asset("G95LUTS.BIN")) == core.LUT_PACK_SHA
    assert core.sha256_file(core.asset("G95LDR_FILMLUTS.BIN")) == core.LDR_FILMLUTS_SHA
    assert core.sha256_file(core.asset("G95FONT_FILMLUTS.BIN")) == core.FONT_FILMLUTS_SHA
    assert core.sha256_file(core.asset("G95LUTS_FILMLUTS.BIN")) == core.LUT_PACK_FILMLUTS_SHA
    assert core.sha256_file(core.asset("G95LDR_NAMES.BIN")) == core.LDR_NAMES_SHA
    assert core.sha256_file(core.asset("G95FONT_NAMES.BIN")) == core.FONT_NAMES_SHA
    assert os.path.isfile(core.asset("GLYPH_MAP.json"))
    for n in ("bridge.bin", "payload.bin", "postboot1_hook.bin"):
        assert os.path.isfile(os.path.join(core.PATCHES, n)), n
    print("assets PASS")


def check_official_zip() -> None:
    official = os.path.join(os.path.dirname(HERE), "firmware/official/MC381.upd")
    tmp = tempfile.mkdtemp(prefix="g95zip_")
    cached = os.path.join(core.user_data_dir(), "official", "MC381.upd")
    backup = cached + ".testbak"
    try:
        zp = os.path.join(tmp, "G95__V12.zip")
        with zipfile.ZipFile(zp, "w") as z:
            z.write(official, "G95__V12.bin")
            z.writestr("readme.txt", "official package")
        got = core.resolve_official_file(zp)
        assert core.sha256_file(got) == core.OFFICIAL_SHA

        bad = os.path.join(tmp, "wrong.zip")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("fake.bin", b"not a firmware")
        try:
            core.resolve_official_file(bad)
            raise AssertionError("wrong zip should be rejected")
        except RuntimeError as e:
            assert "没有找到官方" in str(e)

        # Auto-find must also look one level down (browser extract folder).
        sub = os.path.join(tmp, "G95__V12")
        os.makedirs(sub)
        shutil.copy2(zp, os.path.join(sub, "G95__V12.zip"))
        if os.path.isfile(cached):
            os.replace(cached, backup)
        r = core.find_official_file([tmp])
        assert r["path"] and core.sha256_file(r["path"]) == core.OFFICIAL_SHA
    finally:
        if os.path.isfile(backup):
            os.replace(backup, cached)
        shutil.rmtree(tmp, ignore_errors=True)
    print("official zip PASS")


def check_backup_restore() -> None:
    core.is_removable = lambda root: True
    tmp = tempfile.mkdtemp(prefix="g95bak_")
    bk = {}
    try:
        pack = luts.read_pack(luts.default_pack())
        luts.write_card_pack(tmp, pack["slots"], lambda *a, **k: None)
        bk = luts.backup_pack(tmp)
        # Change slot 0, then restore the backup.
        slots = [dict(s) for s in pack["slots"]]
        slots[0]["packed"] = pack["tables"][1]
        luts.write_card_pack(tmp, slots, lambda *a, **k: None)
        changed = luts.read_pack(os.path.join(tmp, "G95LUTS.BIN"))["crc32"]
        r = luts.restore_backup(tmp, bk["path"], bk.get("names_path"),
                                lambda *a, **k: None)
        back = luts.read_pack(os.path.join(tmp, "G95LUTS.BIN"))["crc32"]
        assert back == r["crc32"] == luts.read_pack(bk["path"])["crc32"]
        assert back != changed
        assert luts.read_names(os.path.join(tmp, "G95NAMES.BIN"))
    finally:
        for k in ("path", "names_path"):
            p = bk.get(k)
            if p and os.path.isfile(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        shutil.rmtree(tmp, ignore_errors=True)
    print("backup/restore PASS")


def check_forbidden_guard() -> None:
    """MC381e.upd must block every normal write path, but rescue must clear it."""
    core.is_removable = lambda root: True
    tmp = tempfile.mkdtemp(prefix="g95bad_")
    try:
        open(os.path.join(tmp, "MC381e.upd"), "wb").write(b"bad")
        try:
            core.write_plugin_card(tmp, lambda *a, **k: None,
                                   ldr=core.asset("G95LDR.BIN"),
                                   font=core.asset("G95FONT.BIN"))
            raise AssertionError("plugin write should be blocked")
        except RuntimeError as e:
            assert "MC381e" in str(e)
        assert not os.path.exists(os.path.join(tmp, "G95LDR.BIN"))

        pack = luts.read_pack(luts.default_pack())
        try:
            luts.write_card_pack(tmp, pack["slots"], lambda *a, **k: None)
            raise AssertionError("LUT write should be blocked")
        except RuntimeError as e:
            assert "MC381e" in str(e)

        # The rescue writer is allowed to clear the dangerous file.
        r = core.write_rescue_card(
            tmp, os.path.join(os.path.dirname(HERE), "firmware/official/MC381.upd"),
            log=lambda *a, **k: None)
        assert r["sha256"] == core.OFFICIAL_SHA
        assert not os.path.exists(os.path.join(tmp, "MC381e.upd"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("MC381e guard PASS")


def check_preview() -> None:
    # The real-time preview depends on Pillow's C 3D-LUT filter.  Exercise
    # both the packed Nova path and an external Film-Luts .cube path.
    assert preview._HAS_COLOR3D
    im = preview.load_source("landscape_snow", 380)
    gp = luts.read_pack(luts.default_pack())
    entry = {"id": "preview-builtin", "name": gp["slots"][0]["name"],
             "kind": "builtin", "slot": 0}
    out = preview.apply_entry(entry, im)
    assert out.size == im.size and out.tobytes() != im.tobytes()
    cubes = sorted(f for f in os.listdir(core.asset("film_luts")) if f.endswith(".cube"))
    assert cubes
    cube_entry = {"id": "preview-cube", "name": cubes[0], "kind": "cube",
                  "path": core.asset(os.path.join("film_luts", cubes[0]))}
    out = preview.apply_entry(cube_entry, im)
    assert out.size == im.size and out.tobytes() != im.tobytes()
    print("preview fast path PASS")


def check_recommended() -> None:
    entries = luts._builtin_entries()
    for i, name in enumerate(sorted(
            f for f in os.listdir(core.asset("film_luts")) if f.endswith(".cube"))):
        p = core.asset(os.path.join("film_luts", name))
        e = {"id": f"test-cube-{i}", "name": name, "kind": "cube", "path": p,
             "category": "uncategorized", "flags": 7}
        entries.append({**e, **luts.meta_for_entry(e)})
    recs = luts.recommended_entries(entries)
    assert len(recs) == luts.SLOTS
    assert recs[0]["name"] == "富士 Velvia 50"
    assert recs[-1]["name"] == "Agfa Vista 200"
    names = [e["name"] for e in recs]
    assert "Kodak 2393" not in names
    assert "Agfa Ultra Color 100" in names
    for e in recs:
        luts.encode_name(e["name"])
    assert luts.camera_name({"name": "ilford_delta_3200",
                             "family": "Ilford Delta 3200"}) == "Ilford Delta 3200"
    slots = luts.recommended_slots()
    names = [s["name"] for s in slots]
    assert len(slots) == luts.SLOTS
    assert names[0] == "富士 Velvia 50"
    assert "Kodak 2383" in names
    assert "Kodak 2393" not in names
    print("recommended 24 PASS")


def check_full_base() -> None:
    official = os.path.join(os.path.dirname(HERE), "firmware/official/MC381.upd")
    out = os.path.join(core.user_data_dir(), "offline_base.bin")
    rep = core.build_base_image(official, out, print)
    assert rep["output"]["sha256"] == core.BASE_SHA
    print("base rebuild PASS", rep["output"]["sha256"])


def check_card_flow() -> None:
    # Simulate a removable exFAT camera card without touching a real drive.
    core.is_removable = lambda root: True
    core.volume_info = lambda root: {"root": root, "free": 1 << 30,
                                     "total": 2 << 30, "fs": "exFAT"}
    tmp = tempfile.mkdtemp(prefix="g95card_")
    try:
        os.makedirs(os.path.join(tmp, "DCIM"))
        for n in ("G95LDR.BIN", "G95FONT.BIN", "G95FONT.LOG"):
            open(os.path.join(tmp, n), "wb").write(b"old")
        base = os.path.join(core.user_data_dir(), "G95__V13.bin")
        if not os.path.isfile(base):
            base = os.path.join(core.user_data_dir(), "offline_base.bin")
        if not os.path.isfile(base):
            raise RuntimeError("base image missing; run --full first")
        r = core.write_base_card(tmp, base, print)
        assert r["sha256"] == core.BASE_SHA
        assert core.root_firmware_files(tmp) == [core.BASE_NAME]

        r = core.write_plugin_card(tmp, print,
                                   ldr=core.asset("G95LDR.BIN"),
                                   font=core.asset("G95FONT.BIN"),
                                   lut_pack=core.asset("G95LUTS.BIN"),
                                   remove_firmware=True)
        assert r["G95LDR.BIN"] == core.LDR_SHA
        assert r["G95FONT.BIN"] == core.FONT_SHA
        assert r["G95LUTS.BIN"] == core.LUT_PACK_SHA
        # Once the camera has been flashed, the base firmware must be removed;
        # otherwise every playback shows the firmware-update prompt.
        assert core.BASE_NAME not in core.root_firmware_files(tmp)

        # Experimental Film-Luts 24 profile switch, then restore stable NOVA.
        r = core.write_plugin_card(tmp, print,
                                   ldr=core.asset("G95LDR_FILMLUTS.BIN"),
                                   font=core.asset("G95FONT_FILMLUTS.BIN"),
                                   lut_pack=core.asset("G95LUTS_FILMLUTS.BIN"))
        assert r["G95LDR.BIN"] == core.LDR_FILMLUTS_SHA
        assert r["G95FONT.BIN"] == core.FONT_FILMLUTS_SHA
        assert r["G95LUTS.BIN"] == core.LUT_PACK_FILMLUTS_SHA
        fp = luts.read_pack(os.path.join(tmp, "G95LUTS.BIN"))
        assert fp["slots"][0]["name"] == "Kodak 2383"
        assert fp["slots"][23]["name"] == "Kodak T-Max 100"
        r = core.write_plugin_card(tmp, print,
                                   ldr=core.asset("G95LDR.BIN"),
                                   font=core.asset("G95FONT.BIN"),
                                   lut_pack=core.asset("G95LUTS.BIN"))
        assert r["G95LDR.BIN"] == core.LDR_SHA

        # General custom-name profile: arbitrary 24 tables + per-slot names.
        gp = luts.read_pack(luts.default_pack())
        gslots = [dict(s) for s in gp["slots"]]
        gslots[0]["name"] = "Kodak 2383"
        gslots[1]["name"] = "Portra 400"
        gp_tmp = os.path.join(core.user_data_dir(), "general_test_pack.bin")
        gn_tmp = os.path.join(core.user_data_dir(), "general_test_names.bin")
        luts.write_pack(gp_tmp, gslots)
        luts.write_names(gn_tmp, gslots)
        r = core.write_plugin_card(tmp, print,
                                   ldr=core.asset("G95LDR_NAMES.BIN"),
                                   font=core.asset("G95FONT_NAMES.BIN"),
                                   lut_pack=gp_tmp, names=gn_tmp)
        assert r["G95LDR.BIN"] == core.LDR_NAMES_SHA
        assert r["G95FONT.BIN"] == core.FONT_NAMES_SHA
        assert r["G95NAMES.BIN"] == core.sha256_bytes(luts.names_blob(gslots))
        assert luts.read_names(os.path.join(tmp, "G95NAMES.BIN"))[:2] == ["Kodak 2383", "Portra 400"]

        # Assignment must not inherit the target slot's builtin description.
        gp2 = luts.read_pack(luts.default_pack())
        lib = {e["id"]: e for e in luts.load_library()}
        luts.assign_to_slot(gp2["slots"], 0, lib["builtin-7"])
        assert gp2["slots"][0]["name"] == "富士 Pro 400H"
        assert gp2["slots"][0]["desc"] == list(luts.BUILTIN_DESCRIPTIONS[7])
        assert luts.meta_for_entry({**gp2["slots"][0], "slot": 0})["desc"] == \
            list(luts.BUILTIN_DESCRIPTIONS[7])

        r = core.write_plugin_card(tmp, print,
                                   ldr=core.asset("G95LDR.BIN"),
                                   font=core.asset("G95FONT.BIN"),
                                   lut_pack=core.asset("G95LUTS.BIN"))

        pack, _ = luts.read_card_pack(tmp)
        slots = [dict(s) for s in pack["slots"]]
        slots[0]["packed"] = pack["tables"][2]
        slots[0]["source"] = "offline-test"
        res = luts.write_card_pack(tmp, slots, print)
        q = luts.read_pack(os.path.join(tmp, "G95LUTS.BIN"))
        assert q["crc32"] == res["crc32"]
        assert q["tables"][0] == pack["tables"][2]

        r = core.write_rescue_card(tmp, os.path.join(
            os.path.dirname(HERE), "firmware/official/MC381.upd"), log=print)
        assert r["sha256"] == core.OFFICIAL_SHA
        assert core.root_firmware_files(tmp) == [core.RESCUE_NAME]

        # Regression 2026-12-26: the official MC381.upd may itself be on the
        # card root.  The old writer deleted it before reading, leaving an
        # empty card.  It must read/verify first, then clean and rewrite.
        open(os.path.join(tmp, "MC381e.upd"), "wb").write(b"bad")
        open(os.path.join(tmp, "G95LDR.BIN"), "wb").write(b"old")
        r = core.write_rescue_card(tmp, os.path.join(tmp, core.RESCUE_NAME), log=print)
        assert r["sha256"] == core.OFFICIAL_SHA
        assert core.root_firmware_files(tmp) == [core.RESCUE_NAME]
        assert core.sha256_file(os.path.join(tmp, core.RESCUE_NAME)) == core.OFFICIAL_SHA

        # Normal "restore official" card uses G95__V12.bin, not MC381.upd.
        r = core.write_rescue_card(
            tmp, os.path.join(os.path.dirname(HERE), "firmware/official/MC381.upd"),
            core.OFFICIAL_BIN_NAME, print)
        assert r["sha256"] == core.OFFICIAL_SHA
        assert core.root_firmware_files(tmp) == [core.OFFICIAL_BIN_NAME]

        # Same class of bug for the base card: the source may be the card's
        # G95__V13.bin.  Read first, then clean the other firmware files.
        shutil.copy2(base, os.path.join(tmp, core.BASE_NAME))
        r = core.write_base_card(tmp, os.path.join(tmp, core.BASE_NAME), print)
        assert r["sha256"] == core.BASE_SHA
        assert core.root_firmware_files(tmp) == [core.BASE_NAME]
        print("card simulation PASS")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_ui_flow_copy() -> None:
    """Guard against the 2026-12-27 circular rescue-card flow returning."""
    src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
    # Ignore the selftest body: it intentionally asserts the old attribute is
    # gone, so the string itself is allowed there.
    code = src.split("def selftest()", 1)[0]
    forbidden = (
        "rescue_card_ready",
        "另一张 SD 卡",
        "必须先用另一张",
        "③ 只是准备救砖卡",
        "去救砖页做救砖卡",
    )
    for s in forbidden:
        assert s not in code, f"旧流程文案/状态又出现了：{s}"
    # The rescue page must only offer the two real situations.
    assert '("restore", "① 相机能开机"' in src
    assert '("brick", "② 相机开不了机/黑屏"' in src
    assert '"prepare", "③' not in src


def check_default_write_paths() -> None:
    """Every "default LUT" write path writes the recommended 24 (2026-12-28).

    User report: the first install and two plugin-page buttons wrote two
    different "defaults" (recommended 24 vs the 24 built-in Fuji tables).
    """
    src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read().split("def selftest()", 1)[0]

    def body(name: str) -> str:
        start = src.index(f"def {name}(")
        end = src.find("\n    def ", start + 1)
        return src[start:end]

    for name in ("do_install_plugin", "do_plugin_general", "do_plugin_write"):
        assert "recommended_slots()" in body(name), f"{name} 没有用推荐 24 槽"
    # The bundled table store must not leak into a default write path again.
    assert 'core.asset("G95LUTS.BIN")' not in body("do_plugin_write"), \
        "「写插件 + 字体 + 推荐 24 槽」写成了内置表库"
    assert "default_pack()" not in body("do_plugin_general"), \
        "「通用版」读不到卡时退回了内置表库"
    # ... it is only the v13.11 rollback pack.
    assert 'core.asset("G95LUTS.BIN")' in body("do_plugin_profile")
    names = [s["name"] for s in luts.recommended_slots()]
    assert len(names) == luts.SLOTS
    assert any("2383" in n for n in names), names
    assert any("Agfa" in n for n in names), names
    assert not any("2393" in n for n in names), names
    # Each call hands out an independent copy.
    a, b = luts.recommended_slots(), luts.recommended_slots()
    a[0]["name"] = "mutated"
    assert b[0]["name"] != "mutated"
    print("default write paths PASS")


def check_ui_clean_copy() -> None:
    """Static rules of the 2026-12-28 text clean-up.

    The behaviour (jumps, folds, nothing clipped at 1000x700) is checked by
    reports/test_ui_clean.py; this keeps the copy rules inside the standard gate.
    """
    src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
    code = src.split("def selftest()", 1)[0]
    # The manual lives in one place: the help page owns the sections other pages jump to.
    assert "self.help_scroll = scroll" in code
    for sec in ("install", "faq", "terms", "safety", "firmware"):
        assert f'self.help_sections["{sec}"]' in code, f"帮助页缺少「{sec}」一节"
    # One name per thing.
    for stale in ("写入临时解锁标记并开始", "帮助 / 常见问题", "从库中删除",
                  "请先在页面顶部选择", "按钮都能点", "蓝色是选中"):
        assert stale not in code, f"界面改版前的旧文案又出现了：{stale}"
    # Key warnings are plain labels, not folded away.
    for must in ("卡根绝对不能放 MC381e.upd", "安全红线（每一条都必须遵守）",
                 "⚠ 高风险：这一步会真正刷入底座",
                 "插件开着时，颜色由插件决定", "关掉「胶片开关」",
                 "https://zadig.akeo.ie/", "打开 Zadig 下载页"):
        assert must in code, must
    print("ui clean copy PASS")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    check_assets()
    check_official_zip()
    check_backup_restore()
    check_forbidden_guard()
    luts.selftest()
    check_preview()
    check_recommended()
    check_ui_flow_copy()
    check_default_write_paths()
    check_ui_clean_copy()
    if a.full:
        check_full_base()
    check_card_flow()
    print("G95 WIZARD OFFLINE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
