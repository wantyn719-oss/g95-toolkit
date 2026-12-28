#!/usr/bin/env python3
"""Static Binary Contract Audit for G95 NOVA v7.0 ZH (Rule 14 + Rule 15.2)."""
from __future__ import annotations

import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402


def main() -> None:
    blob = open(V70.OUT, "rb").read()
    rep = json.load(open(V70.REPORT, encoding="utf-8"))
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and sz == len(blob) == V70.PLUGIN_SIZE and load == V70.PLUGIN_LOAD
    assert load + sz <= 0x847F0000, "Plugin overflows 128 KiB window!"
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored, "CRC32 mismatch!"

    # Rule 15.2: Verify text_aa embeds exact WIDTH_VA and FONT_VA
    def has_movw_movt(code: bytes, val: int) -> bool:
        lo, hi = val & 0xFFFF, (val >> 16) & 0xFFFF
        # Search for 16-bit halves encoded in Thumb-2 movw/movt (check via capstone)
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        seen_lo, seen_hi = False, False
        for ins in md.disasm(code, 0):
            if ins.mnemonic == "movw" and f"#{hex(lo)}" in ins.op_str:
                seen_lo = True
            if ins.mnemonic == "movt" and f"#{hex(hi)}" in ins.op_str:
                seen_hi = True
        return seen_lo and seen_hi

    text_code = blob[V70.TEXT_OFF:V70.TEXT_OFF + V70.TEXT_MAX]
    assert has_movw_movt(text_code, V70.WIDTH_VA), f"text_aa missing WIDTH_VA {hex(V70.WIDTH_VA)}"
    assert has_movw_movt(text_code, V70.FONT_VA), f"text_aa missing FONT_VA {hex(V70.FONT_VA)}"

    # Verify 4K clamp (0x840CC2B6) is NEVER referenced in vid_apply
    vid_code = blob[V70.VID_APPLY_OFF:V70.VID_APPLY_OFF + V70.VID_APPLY_MAX]
    assert not has_movw_movt(vid_code, V60.BR_CLAMP_SITE), "vid_apply must NOT touch 4K 96M clamp!"

    # Verify BG task embeds DLY_TSK and CARD_MOUNT_STATE
    bg_code = blob[V70.BG_TASK_OFF:V70.BG_TASK_OFF + V70.BG_TASK_MAX]
    assert has_movw_movt(bg_code, V70.DLY_TSK), "bg_task missing DLY_TSK!"
    assert has_movw_movt(bg_code, V70.CARD_MOUNT_STATE), "bg_task missing CARD_MOUNT_STATE!"

    # Verify installer embeds ACRE_TSK, TASK_PTR_ARR, BG_STACK_VA
    inst_code = blob[V70.INST_OFF:V70.INST_OFF + V70.INST_MAX]
    assert has_movw_movt(inst_code, V70.ACRE_TSK), "installer missing ACRE_TSK!"
    assert has_movw_movt(inst_code, V70.TASK_PTR_ARR), "installer missing TASK_PTR_ARR!"
    assert has_movw_movt(inst_code, V70.BG_STACK_VA), "installer missing BG_STACK_VA!"

    # Verify RAM non-overlap
    assert V70.BG_STACK_VA + V70.BG_STACK_SIZE <= V70.WORK_LUT_VA
    assert V70.WORK_LUT_VA + V70.TABLE_BYTES <= V70.LUT2_TMP_VA
    assert V70.LUT2_TMP_VA + V70.TABLE_BYTES <= V70.STOCK_BUF_VA
    assert V70.STOCK_BUF_VA + 2 * V70.SECTION_BYTES <= 0x847D0000

    print(f"NOVA v7.0 ZH AUDIT PASS ({len(blob)} B, crc={crc_stored:08x}, WIDTH_VA/FONT_VA=OK, 4K_CLAMP_UNTOUCHED=OK, BG_RTOS=OK)")


if __name__ == "__main__":
    main()
