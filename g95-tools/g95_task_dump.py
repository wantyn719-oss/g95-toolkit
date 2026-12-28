#!/usr/bin/env python3
"""READ-ONLY dump of the G95 RTOS task table + drive manager.

Purpose: identify the media / SD-card task and its entry function, so the
loader-v3 card-mount BL can be located (GX80 0x1A7EE0 analog).

This tool is strictly read-only:
  * only 0x9B (word) and 0x5C (1 KiB block) reads;
  * no writes, no flash, no EEPROM;
  * one pass, stops on the first error;
  * the camera stays in service mode (04da:2370).

Usage:
  python g95_task_dump.py --selftest          # offline parser test, no USB
  python g95_task_dump.py --enable            # live read-only dump

Live preconditions: camera in service mode (DISP + AF/AE LOCK), USB to PC,
control point 0x80208000 reads 0x2BFE.

Output: research/evidence/task_dump.json (raw blocks + decoded task list).
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

CONTROL = 0x80208000
MAXID_PA = 0x85D4C000          # contains max task id at +0x1C (VA 0x05ECC01C)
MAXID_OFF = 0x1C
TASK_TABLE_PA = 0x860D1000     # table base 0x860D1438 is inside
TASK_TABLE_OFF = 0x438
DRIVE_MGR_PA = 0x85D47000      # manager base 0x85D47894 is inside
DRIVE_MGR_OFF = 0x894
HANDLE_TABLE_PA = 0x85D47000   # handle table 0x85D478C4 is inside
HANDLE_TABLE_OFF = 0x8C4
CODE_RANGE = (0x04000000, 0x04970000)
RAM_RANGE = (0x83E80000, 0x87000000)
MAX_TASKS = 0x400
TCB_BYTES = 0x180


def va_to_pa(va: int) -> int | None:
    """Runtime VA -> service-window physical address, or None if not RAM."""
    if 0x84000000 <= va < 0x88000000:
        return va
    if 0x04000000 <= va < 0x07000000:
        return va + 0x7FE80000
    return None


def ascii_name(data: bytes) -> str:
    out = []
    for b in data:
        if b == 0:
            break
        out.append(chr(b) if 32 <= b < 127 else ".")
    return "".join(out)


def parse(maxid_block: bytes, table_block: bytes, drive_block: bytes,
          tcb_blocks: dict[int, bytes], name_blocks: dict[int, bytes]) -> dict:
    maxid = struct.unpack_from("<I", maxid_block, MAXID_OFF)[0]
    tasks = []
    count = maxid if 1 <= maxid <= MAX_TASKS else 0x100
    for tid in range(1, count + 1):
        off = TASK_TABLE_OFF + (tid - 1) * 4
        if off + 4 > len(table_block):
            break
        tcb = struct.unpack_from("<I", table_block, off)[0]
        if not tcb or not (0x84000000 <= tcb < 0x88000000):
            continue
        base = tcb & ~0x3FF
        blk = tcb_blocks.get(base)
        if blk is None:
            continue
        rel = tcb - base
        raw = blk[rel:rel + TCB_BYTES]
        if len(raw) < 0x40:
            continue
        f = lambda o: struct.unpack_from("<I", raw, o)[0] if o + 4 <= len(raw) else 0
        name_ptr = f(0x04)
        name_pa = va_to_pa(name_ptr)
        name = ""
        if name_pa is not None:
            nb = name_blocks.get(name_pa & ~0x3FF)
            if nb is not None:
                name = ascii_name(nb[(name_pa & 0x3FF):(name_pa & 0x3FF) + 32])
        # candidate code pointers anywhere in the first 0x180 bytes
        cands = []
        for o in range(0, min(len(raw), TCB_BYTES) - 4, 4):
            v = struct.unpack_from("<I", raw, o)[0]
            if (v & 1) and ((CODE_RANGE[0] <= (v & ~1) < CODE_RANGE[1])
                            or (RAM_RANGE[0] <= (v & ~1) < RAM_RANGE[1])):
                cands.append({"off": hex(o), "ptr": hex(v)})
        tasks.append({
            "id": tid,
            "tcb": hex(tcb),
            "id_field": f(0x00),
            "name_ptr": hex(name_ptr),
            "name": name,
            "priority": f(0x2C),
            "core": f(0x140) if len(raw) >= 0x144 else None,
            "stack_ptr": hex(f(0x0C)),
            "stack_start": hex(f(0x10)),
            "stack_end": hex(f(0x14)),
            "code_ptrs": cands,
            "raw": raw.hex(),
        })
    drive = drive_block[DRIVE_MGR_OFF:DRIVE_MGR_OFF + 0x100]
    handles = struct.unpack_from("<II", drive_block, HANDLE_TABLE_OFF)
    return {
        "maxid": maxid,
        "task_count": len(tasks),
        "tasks": tasks,
        "drive_mgr_hex": drive.hex(),
        "handles": [hex(handles[0]), hex(handles[1])],
        "drive_mgr_first_dwords": [hex(x) for x in struct.unpack_from("<8I", drive, 0)],
        "handle_table_dwords": [hex(x) for x in struct.unpack_from("<8I", drive_block, HANDLE_TABLE_OFF)],
    }


class FakeReader:
    """Offline synthetic camera for --selftest."""
    def __init__(self):
        self.maxid = 3
        self.table = bytearray(0x1000)
        # task ids 1..3 -> TCBs
        tcbs = {0x86200000: ("sd_task", 0x04600001, 10),
                0x86200400: ("ui_task", 0x04610001, 20),
                0x86200800: ("rec_task", 0x04620001, 30)}
        for i, (tcb, (name, entry, prio)) in enumerate(tcbs.items(), start=1):
            struct.pack_into("<I", self.table, TASK_TABLE_OFF + (i - 1) * 4, tcb)
            blk = bytearray(0x400)
            struct.pack_into("<I", blk, 0x00, i)
            name_ptr = 0x84A00000 + (i - 1) * 0x400
            struct.pack_into("<I", blk, 0x04, name_ptr)
            struct.pack_into("<I", blk, 0x2C, prio)
            struct.pack_into("<I", blk, 0x40, entry)
            self.tcbs = getattr(self, "tcbs", {})
            self.tcbs[tcb & ~0x3FF] = bytes(blk)
            self.tcbs[name_ptr & ~0x3FF] = (name.encode() + b"\0").ljust(0x400, b"\0")
        self.drive = bytearray(0x1000)
        struct.pack_into("<II", self.drive, HANDLE_TABLE_OFF, 0x18DCD3D8, 0)

    def read_block(self, addr: int, size: int = 1024) -> bytes:
        if addr == MAXID_PA:
            b = bytearray(0x400)
            struct.pack_into("<I", b, MAXID_OFF, self.maxid)
            return bytes(b)
        if addr == TASK_TABLE_PA:
            return bytes(self.table)
        if addr == DRIVE_MGR_PA:
            return bytes(self.drive)
        return self.tcbs.get(addr, bytes(0x400))


def selftest() -> int:
    fr = FakeReader()
    # emulate the live loop
    maxid_block = fr.read_block(MAXID_PA)
    table_block = fr.read_block(TASK_TABLE_PA)
    drive_block = fr.read_block(DRIVE_MGR_PA)
    tcb_blocks = {}
    name_blocks = {}
    for tid in range(1, 4):
        tcb = struct.unpack_from("<I", table_block, TASK_TABLE_OFF + (tid - 1) * 4)[0]
        base = tcb & ~0x3FF
        tcb_blocks[base] = fr.read_block(base)
        raw = tcb_blocks[base][tcb - base:]
        name_ptr = struct.unpack_from("<I", raw, 4)[0]
        name_pa = va_to_pa(name_ptr)
        if name_pa is not None:
            name_blocks[name_pa & ~0x3FF] = fr.read_block(name_pa & ~0x3FF)
    d = parse(maxid_block, table_block, drive_block, tcb_blocks, name_blocks)
    print(json.dumps(d, indent=2, ensure_ascii=False)[:2500])
    assert d["maxid"] == 3 and d["task_count"] == 3
    assert d["tasks"][0]["name"] == "sd_task"
    assert d["tasks"][0]["code_ptrs"], "no code pointer found"
    assert d["handles"][0] == "0x18dcd3d8"
    print("SELFTEST PASS")
    return 0


def live(out_path: str) -> int:
    import g95_native as N
    n = N.Native(enable=True)
    print("control point ...")
    ctl = struct.unpack("<H", n.read_block(CONTROL, 1024)[:2])[0]
    print(f"0x80208000 = {ctl:#06x}")
    if ctl != 0x2BFE:
        raise SystemExit(f"unexpected control point {ctl:#x}; stop")
    print("max id ...")
    maxid_block = n.read_block(MAXID_PA)
    maxid = struct.unpack_from("<I", maxid_block, MAXID_OFF)[0]
    count = maxid if 1 <= maxid <= MAX_TASKS else 0x100
    print(f"max_id = {maxid:#x} (will read {count} slots)")
    print("task table ...")
    nblocks = (TASK_TABLE_OFF + count * 4 + 0x3FF) // 0x400
    table = b"".join(n.read_block(TASK_TABLE_PA + i * 0x400) for i in range(nblocks))
    print("drive manager ...")
    drive = n.read_block(DRIVE_MGR_PA)
    tcb_blocks = {}
    name_blocks = {}
    for tid in range(1, count + 1):
        off = TASK_TABLE_OFF + (tid - 1) * 4
        if off + 4 > len(table):
            break
        tcb = struct.unpack_from("<I", table, off)[0]
        if not tcb or not (0x84000000 <= tcb < 0x88000000):
            continue
        base = tcb & ~0x3FF
        if base not in tcb_blocks:
            try:
                tcb_blocks[base] = n.read_block(base)
            except Exception as exc:
                print(f"  tcb {tcb:#x}: read failed: {exc}; stop")
                break
        raw = tcb_blocks[base][tcb - base:tcb - base + TCB_BYTES]
        if len(raw) < 0x40:
            continue
        name_ptr = struct.unpack_from("<I", raw, 4)[0]
        name_pa = va_to_pa(name_ptr)
        if name_pa is not None and (name_pa & ~0x3FF) not in name_blocks:
            try:
                name_blocks[name_pa & ~0x3FF] = n.read_block(name_pa & ~0x3FF)
            except Exception:
                pass
    d = parse(maxid_block, table, drive, tcb_blocks, name_blocks)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
    print(f"\n{len(d['tasks'])} tasks -> {out_path}")
    for t in d["tasks"]:
        cps = ", ".join(f"{c['off']}:{c['ptr']}" for c in t["code_ptrs"][:4])
        print(f"  id {t['id']:>3}  {t['tcb']}  {t['name']:<24} "
              f"prio {t['priority']:>3}  {cps}")
    print(f"handles: {d['handles']}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--enable", action="store_true")
    ap.add_argument("--out", default=os.path.join(BASE, "research", "evidence", "task_dump.json"))
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.enable:
        raise SystemExit("pass --enable (read-only) or --selftest")
    sys.exit(live(a.out))


if __name__ == "__main__":
    main()
