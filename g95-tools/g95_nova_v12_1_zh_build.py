#!/usr/bin/env python3
"""G95 NOVA v12.1-zh — Fixes BOTH v12.0 Hardware Findings (Rule 13: non-overwriting new builder).

Fixes over locked v12.0-zh (95d0a2ab):
  1. Stage 9 `vid_apply_v121` AAPCS Fix (Eliminates soft-reboot on '原厂菜单解锁'):
     - Pushes/pops callee-saved `r8` (`push {r3-r8, lr}` / `pop {r3-r8, pc}`) and moves ALL 4
       Stage-9 loop counters (`nat_r0`, `nat_re`, `nat_we`, `nat_w0`) from caller-saved `r3` to
       callee-saved `r8` across `blx r6` (`DCACHE_CLEAN` at 0x8434AF3C clobbers r3!).
     - Reloads `r1` inside `nat_r0` right before `str r1, [r4]` (zero caller-saved state live across `blx r6`).
  2. Bank-0 + Bank-1 Full Dial / Control Wheel Navigation & 0% Leak Mute:
     - Extends `MUTE_MASK` from `0x45F` -> `0x0C00045F` (adding Bank-0 bits 26/27: `0x04000000` CW /
       `0x08000000` CCW written by `0x0426FB94` for dial #0 / rear Control Wheel!).
     - `io_run:` polls BOTH Bank-0 (`[KEY_STATE+0x00]` `0x04000000` -> DOWN, `0x08000000` -> UP)
       AND Bank-1 (`[KEY_STATE+0x10]` `0x55` -> DOWN, `0xAA` -> UP), covering Control Wheel +
       Front Dial + Rear Dial with 0% leak to old Panasonic menu or ISO!
  3. STATE_MAGIC = 'N121', About text = 'NOVA V12.1' (clean cold reload over v12.0 without battery pull).
"""
from __future__ import annotations

import inspect
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_nova_v11_0_zh_build as V110                            # noqa: E402
import g95_nova_v12_0_zh_build as V120                            # noqa: E402

# Re-export everything from V120, overriding ONLY v12.1 constants & fixed functions!
for _k, _v in vars(V120).items():
    if not _k.startswith("__") and _k not in ("main", "OUT_DIR", "OUT", "OUT_FONT"):
        globals()[_k] = _v

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v12_1_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N121", "little")                   # 'N121' clean cold reload over v12.0!
DIAL_B0_CW  = 0x04000000                                          # Bank-0 bit 26 (0x0426FB94: dial #0 delta > 0)
DIAL_B0_CCW = 0x08000000                                          # Bank-0 bit 27 (0x0426FB94: dial #0 delta < 0)
MUTE_MASK   = V110.MUTE_MASK | DIAL_B0_CW | DIAL_B0_CCW           # 0x0C00045F: mutes buttons + Bank-0 control wheel!

V121_STRINGS: dict[str, str] = {
    **V120.V120_STRINGS,
    "about_v": "NOVA V12.1",
    "ht4_0":   "NOVA V12.1",
}

_ORIG_BUILD_VID_V120 = V120.build_vid_apply_v120
_ORIG_BUILD_KEY_V120 = V120.build_key_stub_v120


def build_vid_apply_v121() -> bytes:
    """v12.1 9-Stage Video Apply: fixes Stage-9 DCACHE_CLEAN r3 clobber by using callee-saved r8!"""
    src_text = inspect.getsource(_ORIG_BUILD_VID_V120)

    old_done = '    old_done = \'        "vid_done:",\\n        "pop {r3-r7, pc}",\''
    new_done = (
        '    assert src_text.count(\'"push {r3-r7, lr}",\') == 1, "Missing push {r3-r7, lr}"\n'
        '    assert src_text.count(\'"pop {r3-r7, pc}",\') == 1, "Missing pop {r3-r7, pc}"\n'
        '    src_text = src_text.replace(\'"push {r3-r7, lr}",\', \'"push {r3-r8, lr}",\', 1)\n'
        '    old_done = \'        "vid_done:",\\n        "pop {r3-r7, pc}",\''
    )
    assert old_done in src_text, "Missing old_done anchor in V120 vid_apply"
    src_text = src_text.replace(old_done, new_done, 1)

    replacements = [
        (
            '        "adr r7, nat_refs_tbl", "movs r3, #%d" % len(NAT_MENU_ALL_REFS),\n'
            '        *S.mm("r1", NAT_MENU_ORIG_VA),\n'
            '        "nat_r0:", "ldr r4, [r7], #4", "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        *S.mm("r1", NAT_MENU_ORIG_VA),\n'
            '        "subs r3, #1", "bne nat_r0",',
            '        "adr r7, nat_refs_tbl", "mov.w r8, #%d" % len(NAT_MENU_ALL_REFS),\n'
            '        "nat_r0:", "ldr r4, [r7], #4", *S.mm("r1", NAT_MENU_ORIG_VA), "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs.w r8, r8, #1", "bne nat_r0",',
        ),
        (
            '        "adr r7, nat_enc_tbl", "movs r3, #%d" % len(NAT_ENC_FMT_VAS),\n'
            '        "nat_re:", "ldr r4, [r7], #4", "movs r1, #3", "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs r3, #1", "bne nat_re",',
            '        "adr r7, nat_enc_tbl", "mov.w r8, #%d" % len(NAT_ENC_FMT_VAS),\n'
            '        "nat_re:", "ldr r4, [r7], #4", "movs r1, #3", "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs.w r8, r8, #1", "bne nat_re",',
        ),
        (
            '        "adr r7, nat_enc_tbl", "movs r3, #%d" % len(NAT_ENC_FMT_VAS),\n'
            '        "nat_we:", "ldr r4, [r7], #4", "movs r1, #1", "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs r3, #1", "bne nat_we",',
            '        "adr r7, nat_enc_tbl", "mov.w r8, #%d" % len(NAT_ENC_FMT_VAS),\n'
            '        "nat_we:", "ldr r4, [r7], #4", "movs r1, #1", "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs.w r8, r8, #1", "bne nat_we",',
        ),
        (
            '        "adr r7, nat_refs_tbl", "movs r3, #%d" % len(NAT_MENU_ALL_REFS),\n'
            '        "nat_w0:", "ldr r4, [r7], #4", *S.mm("r1", NAT_MENU_CM), "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs r3, #1", "bne nat_w0",',
            '        "adr r7, nat_refs_tbl", "mov.w r8, #%d" % len(NAT_MENU_ALL_REFS),\n'
            '        "nat_w0:", "ldr r4, [r7], #4", *S.mm("r1", NAT_MENU_CM), "str r1, [r4]",\n'
            '        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",\n'
            '        "subs.w r8, r8, #1", "bne nat_w0",',
        ),
        (
            '        "vid_done:",\n'
            '        "pop {r3-r7, pc}",\'\'\'',
            '        "vid_done:",\n'
            '        "pop {r3-r8, pc}",\'\'\'',
        ),
    ]
    for old_s, new_s in replacements:
        assert old_s in src_text, f"Missing Stage-9 r3->r8 anchor: {old_s[:60]}"
        src_text = src_text.replace(old_s, new_s, 1)

    ns = dict(vars(V120))
    ns.update(globals())
    exec(src_text, ns)
    return ns["build_vid_apply_v120"]()


def build_key_stub_v121(sym: dict[str, int]) -> bytes:
    """v12.1 Key Handler: polls BOTH Bank-0 (0x04000000 CW / 0x08000000 CCW Control Wheel!) AND
    Bank-1 (0x55 CW / 0xAA CCW Front/Rear Dials), while MUTE_MASK=0x0C00045F zeroes Bank-0 dial bits!"""
    src_text = inspect.getsource(_ORIG_BUILD_KEY_V120)

    old_dial = (
        r"""        '\'        "tst r5, #0x5f", "bne io_has_key",\\n\'\n'""" + "\n"
        r"""        '        \'        "ldr r1, [r4, #0x10]",\\n\'\n'""" + "\n"
        r"""        '        \'        "tst r1, #0x55", "bne io_dl_dn",\\n\'\n'""" + "\n"
        r"""        '        \'        "tst r1, #0xaa", "beq do_mt",\\n\'\n'""" + "\n"
        r"""        '        \'        "movs r5, #0x04", "b io_dl_cnt",\\n\'\n'""" + "\n"
        r"""        '        \'        "io_dl_dn:", "movs r5, #0x08",\\n\'\n'"""
    )
    new_dial = (
        r"""        '\'        "tst r5, #0x5f", "bne io_has_key",\\n\'\n'""" + "\n"
        r"""        '        \'        "ldr r1, [r4, #0x00]",\\n\'\n'""" + "\n"
        r"""        '        \'        "tst r1, #0x04000000", "bne io_dl_dn",\\n\'\n'""" + "\n"
        r"""        '        \'        "tst r1, #0x08000000", "bne io_dl_up",\\n\'\n'""" + "\n"
        r"""        '        \'        "ldr r1, [r4, #0x10]",\\n\'\n'""" + "\n"
        r"""        '        \'        "tst r1, #0x55", "bne io_dl_dn",\\n\'\n'""" + "\n"
        r"""        '        \'        "tst r1, #0xaa", "beq do_mt",\\n\'\n'""" + "\n"
        r"""        '        \'        "io_dl_up:", "movs r5, #0x04", "b io_dl_cnt",\\n\'\n'""" + "\n"
        r"""        '        \'        "io_dl_dn:", "movs r5, #0x08",\\n\'\n'"""
    )
    assert old_dial in src_text, "Missing v12.0 dial anchor in key_stub_v120"
    src_text = src_text.replace(old_dial, new_dial, 1)

    ns = dict(vars(V120))
    ns.update(globals())
    exec(src_text, ns)
    return ns["build_key_stub_v120"](sym)


def _sync_vas() -> None:
    V120.OUT_DIR, V120.OUT, V120.OUT_FONT = OUT_DIR, OUT, OUT_FONT
    V120.STATE_MAGIC, V120.MUTE_MASK = STATE_MAGIC, MUTE_MASK
    V120.V120_STRINGS = V121_STRINGS
    V120.build_vid_apply_v120 = build_vid_apply_v121
    V120.build_key_stub_v120 = build_key_stub_v121
    V120._sync_vas()
    # Propagate MUTE_MASK into ALL transitive modules (especially V82!)
    for mod in (
        V120.V2, V120.V3, V120.V31, V120.V34, V120.V35, V120.V40, V120.V41, V120.V42, V120.V50,
        V120.V60, V120.V61, V120.V70, V120.V73, V120.V80, V120.V81, V120.V82, V120.V83, V120.V84,
        V120.V85, V120.V86, V120.V87, V120.V88, V120.V89, V120.V90, V120.V91, V120.V92, V120.V93,
        V120.V94, V120.V95, V120.V96, V120.V97, V120.V98, V120.V99, V120.R12, V120.V110, V120.V111, V120,
    ):
        if hasattr(mod, "MUTE_MASK"):
            setattr(mod, "MUTE_MASK", MUTE_MASK)


def main() -> None:
    _sync_vas()
    V120.main()
    # Update build_meta.json version & metadata cleanly to v12.1
    meta_path = os.path.join(OUT_DIR, "build_meta.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    meta["version"] = "NOVA v12.1-zh"
    meta["state_magic"] = "N121"
    meta["mute_mask"] = f"{MUTE_MASK:#010x}"
    open(meta_path, "w", encoding="utf-8").write(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    print(f"FINALIZED NOVA v12.1-zh: STATE_MAGIC=N121  MUTE_MASK={MUTE_MASK:#010x}")


if __name__ == "__main__":
    main()
