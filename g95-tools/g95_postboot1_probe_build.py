#!/usr/bin/env python3
"""Build the loader v3 UI-loop test base (offline, unsigned).

Two components are patched:
  * program: bridge at file 0x940000 (program link 0x04940000, runtime
    0x847C0000) + payload at 0x940800
    (physical 0x847C0800). The payload is the loader-v2 plugin loader,
    adapted to:
      - call the original postboot1 UI callee 0x41F3850 first (r0/r1/r2 saved)
      - poll A:\\G95LDR.BIN on every UI loop; if the FS is not ready, return and
        retry next iteration (guard cleared)
      - on success: CRC check, execute the plugin, set guard 0x600D0001
        (load-once), return to the UI loop with the original callee's r0
  * postboot1: file offset 0x30, original `03 f6 0e f4` = bl 0x41F3850,
    changed to bl 0x047C0000 -- the postboot1 *common* address of the
    program-tail bridge, whose runtime address is 0x847C0000. The old
    build used the program link 0x04940000, which postboot1's +0x80000000
    bias turned into runtime 0x84940000 (unmapped) and froze the camera.
    postboot1 is the
    normal-mode UI/OSD component (loaded at 0x847F0000); this hook runs only
    in normal mode, after the FS is mounted.

The two components' ciphertexts and directory SHA-256 entries are updated;
shell version 0x0130, signature invalidated (policy injection required),
outer CRC recomputed. Every other byte is asserted identical to the
official V1.2 image.

Output: artifacts/base/postboot1_probe/G95__V13.bin
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_build_base as B                                        # noqa: E402
import g95_loader_v2_build as L2                                  # noqa: E402
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

OFFICIAL = os.path.join(BASE, "firmware/official/MC381.upd")
PROG_PLAIN = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1_PLAIN = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
KEY = os.path.join(BASE, "g95-tools/g95_key.txt")
OUT_DIR = os.path.join(BASE, "artifacts/base/postboot1_probe")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
REPORT = os.path.join(OUT_DIR, "postboot1_probe_report.json")

HOOK_PB1_OFF = 0x30
HOOK_PB1_VA = A.POSTBOOT_LINK_BASE + HOOK_PB1_OFF
HOOK_PB1_STOCK = bytes.fromhex("03f60ef4")   # bl 0x41F3850
UI_CALLEE_RT = A.program_common_to_runtime(0x041F3850)
BRIDGE_OFF = A.PROGRAM_TAIL_FILE_OFF
BRIDGE_CPU = A.runtime_to_postboot_common(A.LOADER_BRIDGE_RT)
BRIDGE_SIZE = 0x60
PAYLOAD_OFF = A.PAYLOAD_FILE_OFF
PAYLOAD_CPU = A.runtime_to_postboot_common(A.LOADER_PAYLOAD_RT)
PAYLOAD_SIZE = 0x400
DCACHE_RT = A.program_link_to_runtime(0x044CAF3C)
ICACHE_RT = A.program_link_to_runtime(0x044CB110)
PATH_REL = 0x380
PATH_BYTES = b"A:" + bytes([92]) + b"G95LDR.BIN" + bytes([0])

# Bumped above the installed ca9ac2e6 (0x0100/0x0130) so the camera's
# update scanner sees a newer version instead of skipping a same-version file.
BODY_VER = 0x0100
SHELL_VER = 0x0130


def _movw_movt(reg: str, value: int) -> list[str]:
    """Format an absolute address without hand-written hex constants."""
    return [f"movw {reg}, #0x{value & 0xFFFF:04x}",
            f"movt {reg}, #0x{(value >> 16) & 0xFFFF:04x}"]


def build_payload() -> tuple[bytes, int]:
    src = list(L2.PAYLOAD_SRC)
    # The loader-v2 flush 0x8424285E takes a spinlock at 0x60440 with IRQs
    # disabled. In the UI task that can block. Use the raw ARM cache ops
    # directly: 0x844CAF3C (dcache clean+invalidate) and 0x844CB110
    # (icache invalidate all); both are ARM, entered with blx (even address).
    i = src.index("bl #0x0424285E")
    src[i:i + 1] = [
        *_movw_movt("r12", DCACHE_RT), "blx r12",
        *_movw_movt("r12", ICACHE_RT), "blx r12",
    ]
    # NOVA-style split: the payload only does loader work. The bridge calls
    # the payload first and tail-jumps to the UI callee afterwards, so a slow
    # or blocking UI callee can never stop the plugin from loading.
    del src[src.index("sub sp, #0xc0")]
    i = src.index("movs r7, #0")
    src[i:i] = ["sub sp, #0x100"]
    # FS readiness: the A: drive handle lives in the program BSS (identity
    # mapped, plain read, no RPC). Zero -> not mounted yet; return with the
    # guard cleared so the next UI iteration retries. The "not ready" block
    # must sit next to the check: CBZ's range is only +/-126 B, and pointing
    # it at the payload tail silently truncates (found 2026-12-09).
    p = src.index("movw r0, #0x0B80")
    src[p:p] = [
        "movw r1, #0x78c4", "movt r1, #0x05ec",
        "ldr r1, [r1]",
        "cmp r1, #0",
        "bne fs_ready",
        "movw r1, #0x0E00", "movt r1, #0x847C",
        "str r7, [r1]",
        "b done",
        "fs_ready:",
    ]
    # force the success guard to 0x600D0001 (load once) regardless of plugin flags
    j = src.index("ldr r0, [sp, #0x28]")
    if src[j + 1] != "uxth r0, r0":
        raise SystemExit("unexpected guard-flag sequence")
    src[j:j + 2] = ["movs r0, #1"]
    # Return to the bridge. The bridge restores the UI arguments and then
    # tail-jumps to the original UI callee (NOVA transparent-wrapper shape).
    k = src.index("add sp, #0xc0")
    src[k:] = [
        "add sp, #0x100",
        "pop {r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}",
    ]
    payload, plen = L2.assemble(src, PAYLOAD_CPU, PAYLOAD_SIZE, "payload")
    if plen > PATH_REL:
        raise SystemExit(f"payload {plen:#x} overlaps path {PATH_REL:#x}")
    payload = bytearray(payload)
    payload[PATH_REL:PATH_REL + len(PATH_BYTES)] = PATH_BYTES
    return bytes(payload), plen


def rebuild2(base: bytes, rep: dict, key: bytes, prog: bytes, pb1: bytes) -> tuple[bytes, dict]:
    img = bytearray(base)
    changes, allow = [], []
    for name, plain in (("program", prog), ("postboot1", pb1)):
        c = next(x for x in rep["components"] if x["name"] == name)
        if c["flags"] != upd.FLAG_ENCRYPTED:
            raise SystemExit(f"{name} not encrypted")
        if len(plain) != c["size"]:
            raise SystemExit(f"{name} length {len(plain)} != {c['size']}")
        cipher = aes.encode_cbc(plain, bytes.fromhex(c["iv"]), key)
        if len(cipher) != c["size"]:
            raise SystemExit(f"{name} cipher length changed")
        img[c["offset"]:c["offset"] + c["size"]] = cipher
        allow.append((c["offset"], c["offset"] + c["size"]))
        e = upd.DIR_OFF + c["index"] * upd.REC_SIZE + 0x1C
        img[e:e + 0x20] = hashlib.sha256(plain).digest()
        allow.append((e, e + 0x20))
        changes.append({"region": f"{name} ciphertext", "offset": hex(c["offset"]),
                        "bytes": c["size"]})
        changes.append({"region": f"{name} directory SHA-256",
                        "offset": hex(e), "bytes": 0x20})
    for off in B.SHELL_VER_OFFS:
        cur = struct.unpack_from("<H", img, off)[0]
        if cur != B.STOCK_SHELL_VER:
            raise SystemExit(f"shell version {cur:#x} @ {off:#x} not stock")
        struct.pack_into("<H", img, off, SHELL_VER)
        allow.append((off, off + 2))
    if bytes(img[0x000:0x040]) != bytes(img[0x2A0:0x2E0]):
        raise SystemExit("outer/inner headers diverged")
    changes.append({"region": "shell version", "offset": "4 copies", "bytes": 8,
                    "value": hex(SHELL_VER)})
    img[B.SIG_OFF] ^= 0x01
    allow.append((B.SIG_OFF, B.SIG_OFF + 1))
    changes.append({"region": "signature first byte", "offset": hex(B.SIG_OFF)})
    crc = zlib.crc32(memoryview(img)[upd.BODY_OFF:]) & 0xFFFFFFFF
    struct.pack_into("<I", img, upd.CRC_OFF, crc)
    allow.append((upd.CRC_OFF, upd.CRC_OFF + 4))
    changes.append({"region": "outer CRC32", "offset": hex(upd.CRC_OFF),
                    "bytes": 4, "value": f"{crc:#010x}"})
    return bytes(img), {"changes": changes, "allow": allow}


def covered(lo: int, hi: int, allow: list[tuple[int, int]]) -> bool:
    cur = lo
    for a, b in sorted(allow):
        if a <= cur < b:
            cur = b
            if cur >= hi:
                return True
    return cur >= hi


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    base = open(OFFICIAL, "rb").read()
    rep = upd.parse(base)
    key = bytes.fromhex(open(KEY, encoding="utf-8").read().strip())

    prog = bytearray(open(PROG_PLAIN, "rb").read())
    if prog[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] != b"\xff" * BRIDGE_SIZE:
        raise SystemExit("program bridge window not blank")
    if prog[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] != b"\xff" * PAYLOAD_SIZE:
        raise SystemExit("program payload window not blank")
    # The loader-v2 bridge calls 0x8424285E (cache flush) before jumping.
    # That wrapper spins on a lock at 0x60440 with IRQs disabled; in the
    # postboot1 UI task it can block forever (observed: magic written,
    # payload never started). Replace it with the raw ARM icache invalidate
    # 0x844CB110, which does ICIALLU/BPIALL without that lock.
    # NOVA transparent wrapper: save the UI arguments, write the magic,
    # invalidate the icache, CALL the payload, restore the UI arguments, then
    # tail-jump to the original UI callee. The payload never calls the UI
    # callee, so a blocking UI path cannot prevent the plugin load.
    bridge_src = [
        "push {r0, r1, r2, r3, lr}",
        *_movw_movt("r0", 0x47393550),
        *_movw_movt("r1", 0x847C0100),
        "str r0, [r1]",
        *_movw_movt("r12", ICACHE_RT),
        "blx r12",
        *_movw_movt("r12", A.LOADER_PAYLOAD_RT | 1),
        "blx r12",
        "pop {r0, r1, r2, r3, lr}",
        *_movw_movt("r12", UI_CALLEE_RT | 1),
        "bx r12",
    ]
    bridge, blen = L2.assemble(bridge_src, BRIDGE_CPU, BRIDGE_SIZE,
                               "bridge")
    payload, plen = build_payload()
    prog[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] = bridge
    prog[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    prog = B.patch_body_version(bytes(prog), BODY_VER)

    pb1 = bytearray(open(PB1_PLAIN, "rb").read())
    if pb1[HOOK_PB1_OFF:HOOK_PB1_OFF + 4] != HOOK_PB1_STOCK:
        raise SystemExit(f"postboot1 hook mismatch: {pb1[HOOK_PB1_OFF:HOOK_PB1_OFF+4].hex()}")
    # BL from postboot1 needs the *common* target (runtime - 0x80000000).
    # The program link 0x04940000 would land at runtime 0x84940000.
    hook = L2.encode_bl(HOOK_PB1_VA, BRIDGE_CPU)
    pb1[HOOK_PB1_OFF:HOOK_PB1_OFF + 4] = hook

    out, log = rebuild2(base, rep, key, bytes(prog), bytes(pb1))
    diff = B.diff_summary(base, out)
    guard = B.assert_only_program_changed(base, out, log["allow"])

    # verify the two patched components by decrypting the output
    rep2 = upd.parse(out)
    def plain2(name):
        c = next(x for x in rep2["components"] if x["name"] == name)
        return aes.decode_cbc(out[c["offset"]:c["offset"] + c["size"]],
                              bytes.fromhex(c["iv"]), key)
    p2 = plain2("program")
    b2 = plain2("postboot1")
    checks = {
        "program_bridge": p2[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] == bytes(bridge),
        "program_payload": p2[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] == payload,
        "program_path": p2[PAYLOAD_OFF + PATH_REL:PAYLOAD_OFF + PATH_REL + len(PATH_BYTES)] == PATH_BYTES,
        "program_body_ver": struct.unpack_from("<HH", p2, B.BODY_VER_OFF) == (BODY_VER, BODY_VER),
        "postboot1_hook": b2[HOOK_PB1_OFF:HOOK_PB1_OFF + 4] == hook,
        "postboot1_rest": b2[:HOOK_PB1_OFF] == bytes(pb1)[:HOOK_PB1_OFF]
                          and b2[HOOK_PB1_OFF + 4:] == bytes(pb1)[HOOK_PB1_OFF + 4:],
    }
    # directory SHA entries and outer CRC
    for name, plain in (("program", p2), ("postboot1", b2)):
        c = next(x for x in rep2["components"] if x["name"] == name)
        e = upd.DIR_OFF + c["index"] * upd.REC_SIZE + 0x1C
        checks[f"dir_sha_{name}"] = out[e:e + 0x20] == hashlib.sha256(plain).digest()
    crc = zlib.crc32(memoryview(out)[upd.BODY_OFF:]) & 0xFFFFFFFF
    checks["outer_crc"] = struct.unpack_from("<I", out, upd.CRC_OFF)[0] == crc
    # every other component ciphertext byte-identical to official
    other_ok = True
    for c in rep2["components"]:
        if c["name"] in ("program", "postboot1") or c["size"] == 0:
            continue
        if out[c["offset"]:c["offset"] + c["size"]] != base[c["offset"]:c["offset"] + c["size"]]:
            other_ok = False
            break
    checks["other_components_identical"] = other_ok

    open(OUT_IMG, "wb").write(out)
    report = {
        "image": OUT_IMG,
        "size": len(out),
        "sha256": hashlib.sha256(out).hexdigest(),
        "official_sha256": hashlib.sha256(base).hexdigest(),
        "hook_postboot1": {"file_offset": hex(HOOK_PB1_OFF), "va": hex(HOOK_PB1_VA),
                            "stock": HOOK_PB1_STOCK.hex(), "new": hook.hex()},
        "ui_callee_runtime": hex(UI_CALLEE_RT),
        "bridge_off": hex(BRIDGE_OFF), "bridge_sha256": hashlib.sha256(bytes(bridge)).hexdigest(),
        "bridge_flush_removed": True,
        "payload_off": hex(PAYLOAD_OFF), "payload_len": plen,
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "path": PATH_BYTES.decode("latin1"),
        "shell_version": hex(SHELL_VER), "body_version": hex(BODY_VER),
        "changed_regions": log["changes"],
        "guard": guard,
        "diff_byte_ranges": diff.get("ranges"),
        "checks": checks,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    if not all(checks.values()):
        raise SystemExit("verification FAILED")
    # Mandatory address gate: resolve every hook/bridge/payload call target
    # and refuse to bless the image if any runtime address is not whitelisted.
    audit = subprocess.run(
        [sys.executable, os.path.join(BASE, "g95-tools/g95_addr_audit.py"), OUT_IMG],
        capture_output=True, text=True)
    print(audit.stdout.strip())
    if audit.returncode != 0:
        raise SystemExit("ADDRESS AUDIT FAILED - do not use this image")
    print("postboot1 probe base OK - built offline, address audit PASS, NOT flashed")


if __name__ == "__main__":
    main()
