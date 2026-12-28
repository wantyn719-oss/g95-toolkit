#!/usr/bin/env python3
"""Parse the G95 UI-action/physical-state probe log (A:\\G95ACT.BIN).

Usage:
  python g95-tools/g95_ui_action_log.py <G95ACT.BIN>

The file is a fixed 0x790-byte image:
  0x00 'ACT1'  events  states  total
  0x10 64 x {u32 event_id, u32 arg}
  0x210 16 x {u32 seq, u8 state[0x54]}
"""
from __future__ import annotations

import struct
import sys

MAGIC_V1 = 0x31544341                  # 'ACT1' (event + state)
MAGIC_V2 = 0x34544341                  # 'ACT4' (event only)
EVENT_MAX_V1 = 64
STATE_MAX = 16
STATE_BYTES = 0x54
STATE_REC = 4 + STATE_BYTES
SIZE_V1 = 0x10 + EVENT_MAX_V1 * 8 + STATE_MAX * STATE_REC
EVENT_MAX_V2 = 16
SIZE_V2 = 0x10 + EVENT_MAX_V2 * 8


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: g95_ui_action_log.py <G95ACT.BIN>")
    raw = open(sys.argv[1], "rb").read()
    if len(raw) < 16:
        raise SystemExit(f"short file: {len(raw)}")
    magic, ec, sc, total = struct.unpack_from("<IIII", raw, 0)
    if magic == MAGIC_V2:
        if len(raw) < SIZE_V2 or ec > EVENT_MAX_V2:
            raise SystemExit(f"bad ACT4 file: len={len(raw)} events={ec}")
        print(f"ACT4 events={ec} total={total}")
        for i in range(ec):
            eid, arg = struct.unpack_from("<II", raw, 0x10 + i * 8)
            note = "  <- menu open" if eid == 0x44 else ""
            print(f"E{i:03d} id=0x{eid:02x} arg=0x{arg:08x}{note}")
        return
    if magic != MAGIC_V1:
        raise SystemExit(f"bad magic {magic:#x}, want {MAGIC_V1:#x} or {MAGIC_V2:#x}")
    if len(raw) < SIZE_V1:
        raise SystemExit(f"short ACT1 file: {len(raw)} < {SIZE_V1}")
    if ec > EVENT_MAX_V1 or sc > STATE_MAX:
        raise SystemExit(f"bad counts events={ec} states={sc}")
    print(f"ACT1 events={ec} states={sc} total={total}")

    for i in range(ec):
        eid, arg = struct.unpack_from("<II", raw, 0x10 + i * 8)
        note = "  <- menu open" if eid == 0x44 else ""
        print(f"E{i:03d} id=0x{eid:02x} arg=0x{arg:08x}{note}")

    prev = None
    for i in range(sc):
        off = 0x210 + i * STATE_REC
        seq = struct.unpack_from("<I", raw, off)[0]
        st = raw[off + 4:off + 4 + STATE_BYTES]
        if prev is None:
            diff = "first"
        else:
            changed = [f"{j:02x}:{prev[j]:02x}->{st[j]:02x}"
                       for j in range(STATE_BYTES) if prev[j] != st[j]]
            diff = " ".join(changed[:12]) + (" ..." if len(changed) > 12 else "")
            if not changed:
                diff = "no change"
        print(f"S{i:03d} seq={seq} {diff}")
        print("     " + st.hex(" "))
        prev = st

    if total > ec + sc:
        print(f"note: total={total} > stored={ec + sc}; ring filled and "
              "later records were dropped")


if __name__ == "__main__":
    main()
