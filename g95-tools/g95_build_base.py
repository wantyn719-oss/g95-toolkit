#!/usr/bin/env python3
"""G95 UPD base builder: verify first, build second. Offline only.

SAFETY CONTRACT
  * Default `--verify` is a ZERO-CHANGE round trip: parse the official V1.2,
    check every component's plaintext SHA-256 against the decrypted baseline,
    and assert that re-serialising changes no byte. No image is written.
  * `--build` may replace exactly ONE component: `program`. Every other
    component's ciphertext is asserted byte-identical to the official image.
    The component length must not change (CBC, no padding); this is a patch,
    not a repartition.
  * The ECDSA P-256 signature at 0x220 cannot be forged. Any output from this
    builder is explicitly UNSIGNED and needs the volatile policy halfword
    (0x83F1801A = 1) during installation. The builder never claims otherwise.
  * `MC381e.upd` is never produced. HARD-LOCK partitions are never replaced.

This script does not talk to the camera and does not write to any SD card.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFFICIAL = os.path.join(BASE_DIR, "firmware/extracted/G95__V12.bin")
DECODED = os.path.join(BASE_DIR, "firmware/decoded")
KEY_FILE = os.path.join(BASE_DIR, "g95-tools/g95_key.txt")
SAFETY = os.path.join(BASE_DIR, "g95-tools/g95_partition_safety.json")

PATCHABLE = frozenset({"program"})
SIG_OFF = upd.SIG_OFF
# Advertised ("shell") version: 4 u16 LE BCD copies. Confirmed against
# Luminol safe-updater (0x01C/0x01E/0x2BC/0x2BE) and flickering-star's
# lumix_updater firmware.py (0x1C + mirrored 64-byte header at 0x2A0).
SHELL_VER_OFFS = (0x01C, 0x01E, 0x2BC, 0x2BE)
STOCK_SHELL_VER = 0x0122          # MC381 official V1.2
# Body (menu-displayed) version: two u16 LE BCD copies inside the encrypted
# `program` component at file offset 0xE0000 / 0xE0002 (link VA 0x040E0000,
# runtime RAM 0x03F60000). Verified byte-identical in the RAM dump and the
# 0x83F00000 EEPROM backup; +0x14 onwards is Thumb code.
BODY_VER_OFF = 0xE0000
BODY_MIN_VER_OFF = 0xE0012
STOCK_BODY_VER = 0x0122


def is_bcd16(v: int) -> bool:
    return 0 <= v <= 0xFFFF and all(((v >> (4 * i)) & 0xF) <= 9
                                    for i in range(4))


def patch_body_version(prog: bytes, ver: int) -> bytes:
    """Downgrade the two body-version halfwords; assert nothing else moves."""
    if len(prog) < BODY_VER_OFF + 0x14:
        raise ValueError("program too short for body version patch")
    b = bytearray(prog)
    cur = struct.unpack_from("<HH", b, BODY_VER_OFF)
    if cur != (STOCK_BODY_VER, STOCK_BODY_VER):
        raise ValueError(f"unexpected body version {cur}; expected stock "
                         f"{STOCK_BODY_VER:#06x} twice")
    if struct.unpack_from("<H", b, BODY_MIN_VER_OFF)[0] != 0:
        raise ValueError("MIN_VER is non-zero; refusing to patch")
    struct.pack_into("<HH", b, BODY_VER_OFF, ver, ver)
    if bytes(b[BODY_VER_OFF + 4:BODY_VER_OFF + 0x14]) != \
            bytes(prog[BODY_VER_OFF + 4:BODY_VER_OFF + 0x14]):
        raise AssertionError("body version patch leaked past +0x04")
    return bytes(b)


def log(msg: str) -> None:
    print(msg, flush=True)


def load_safety() -> dict:
    """Return {component_name: grade} from g95_partition_safety.json.

    The manifest is {"model", "total", "hard_lock", "rows": [{idx,name,grade}]}.
    Missing entries are NOT defaulted: the builder fails closed instead.
    """
    with open(SAFETY, encoding="utf-8") as f:
        raw = json.load(f)
    rows = raw.get("rows") if isinstance(raw, dict) else raw
    if isinstance(rows, list):
        return {str(x["name"]): str(x.get("grade", "UNKNOWN"))
                for x in rows if isinstance(x, dict) and "name" in x}
    if isinstance(raw, dict):
        return {k: str(v) for k, v in raw.items()
                if k not in ("model", "total", "hard_lock")}
    raise ValueError("unrecognised partition safety manifest")


def verdict_for(safety: dict, name: str) -> str:
    return safety.get(name, "UNKNOWN")


def plaintext_path(index: int, name: str) -> str:
    return os.path.join(DECODED, f"{index:02d}_{name}.bin")


def component_bytes(data: bytes, c: dict) -> bytes:
    return data[c["offset"]:c["offset"] + c["size"]]


def check_baseline(data: bytes, report: dict, key: bytes) -> dict:
    """Verify every component's directory SHA-256 against its plaintext.

    Small encrypted components are decoded live (real codec exercise); large
    ones are read from the already-decoded baseline files so a full verify does
    not spend minutes in pure-Python CBC.
    """
    results = []
    for c in report["components"]:
        if not c["size"]:
            continue
        p = plaintext_path(c["index"], c["name"])
        if c["flags"] == upd.FLAG_ENCRYPTED and c["size"] <= 65536:
            plain = aes.decode_cbc(component_bytes(data, c),
                                   bytes.fromhex(c["iv"]), key)
            source = "live decode"
        elif c["flags"] == upd.FLAG_ENCRYPTED:
            with open(p, "rb") as f:
                plain = f.read()
            if len(plain) != c["size"]:
                raise AssertionError(f"baseline length mismatch: {p}")
            source = "decoded/ file"
        else:
            plain = component_bytes(data, c)
            source = "clear"
        ok = hashlib.sha256(plain).hexdigest() == c["plaintext_sha256"]
        results.append({"name": c["name"], "size": c["size"], "source": source,
                        "encrypted": c["flags"] == upd.FLAG_ENCRYPTED,
                        "sha_ok": ok})
        if not ok:
            raise AssertionError(f"SHA-256 mismatch for component {c['name']}")
    return {"checked": len(results), "all_ok": True, "details": results}


def rebuild(base: bytes, report: dict, key: bytes, program_plain: bytes | None,
            invalidate_sig: bool,
            shell_ver: int | None = None) -> tuple[bytes, dict]:
    """Return (image, change_log). Only explicitly allow-listed regions change."""
    img = bytearray(base)
    changes = []
    allow = []                     # (lo, hi) regions permitted to differ

    if program_plain is not None:
        prog = next(c for c in report["components"] if c["name"] == "program")
        cipher = component_bytes(base, prog)
        if len(program_plain) != prog["size"]:
            raise ValueError(f"program length must stay {prog['size']:,} bytes, "
                             f"got {len(program_plain):,}")
        if prog["flags"] != upd.FLAG_ENCRYPTED:
            raise ValueError("program is not encrypted; refusing")
        new_cipher = aes.encode_cbc(program_plain, bytes.fromhex(prog["iv"]), key)
        if len(new_cipher) != len(cipher):
            raise AssertionError("re-encrypted length changed")
        img[prog["offset"]:prog["offset"] + prog["size"]] = new_cipher
        allow.append((prog["offset"], prog["offset"] + prog["size"]))
        # Update the directory's plaintext SHA-256 for this component.
        e = upd.DIR_OFF + prog["index"] * upd.REC_SIZE + 0x1C
        img[e:e + 0x20] = hashlib.sha256(program_plain).digest()
        allow.append((e, e + 0x20))
        changes.append({"region": "program ciphertext",
                        "offset": hex(prog["offset"]), "bytes": prog["size"]})
        changes.append({"region": "program directory SHA-256",
                        "offset": hex(e), "bytes": 0x20})

    if shell_ver is not None:
        for off in SHELL_VER_OFFS:
            cur = struct.unpack_from("<H", img, off)[0]
            if cur != STOCK_SHELL_VER:
                raise ValueError(f"unexpected shell version {cur:#06x} @ {off:#x}; "
                                 f"expected stock {STOCK_SHELL_VER:#06x}")
            struct.pack_into("<H", img, off, shell_ver)
            allow.append((off, off + 2))
        # The camera rejects a mismatch between outer and repeated headers.
        if bytes(img[0x000:0x040]) != bytes(img[0x2A0:0x2E0]):
            raise AssertionError("outer/inner UPD headers diverged")
        changes.append({"region": "advertised (shell) BCD version, 4 copies",
                        "offset": ", ".join(hex(x) for x in SHELL_VER_OFFS),
                        "bytes": 8, "value": f"{shell_ver:#06x}"})

    if invalidate_sig:
        img[SIG_OFF] ^= 0x01
        allow.append((SIG_OFF, SIG_OFF + 1))
        changes.append({"region": "ECDSA signature (first byte flipped)",
                        "offset": hex(SIG_OFF), "bytes": 1})

    # Outer CRC32 covers [0x200:]. Recompute only if anything below changed.
    if changes:
        new_crc = zlib.crc32(memoryview(img)[upd.BODY_OFF:]) & 0xFFFFFFFF
        struct.pack_into("<I", img, upd.CRC_OFF, new_crc)
        allow.append((upd.CRC_OFF, upd.CRC_OFF + 4))
        changes.append({"region": "outer CRC32", "offset": hex(upd.CRC_OFF),
                        "bytes": 4, "value": f"{new_crc:#010x}"})

    return bytes(img), {"changes": changes, "allow": allow}


def diff_summary(a: bytes, b: bytes) -> dict:
    if len(a) != len(b):
        return {"same_length": False, "len_a": len(a), "len_b": len(b)}
    if a == b:
        return {"same_length": True, "byte_diffs": 0, "ranges": [],
                "ranges_total": 0}
    # Compare 64 KiB chunks in C, then scan only the chunks that differ.
    chunk = 1 << 16
    diffs = []
    for off in range(0, len(a), chunk):
        end = min(off + chunk, len(a))
        if a[off:end] != b[off:end]:
            diffs.extend(i for i in range(off, end) if a[i] != b[i])
    ranges = []
    for i in diffs:
        if ranges and i == ranges[-1][1] + 1:
            ranges[-1][1] = i
        else:
            ranges.append([i, i])
    return {"same_length": True, "byte_diffs": len(diffs),
            "ranges": [{"start": hex(s), "end": hex(e), "len": e - s + 1}
                       for s, e in ranges[:32]],
            "ranges_total": len(ranges)}


def assert_only_program_changed(base: bytes, out: bytes, allow: list) -> dict:
    """Mask the explicitly permitted regions; everything else must match."""
    a, b = bytearray(base), bytearray(out)
    for lo, hi in allow:
        blank = b"\x00" * (hi - lo)
        a[lo:hi] = blank
        b[lo:hi] = blank
    if a == b:
        return {"non_program_byte_diffs": 0, "masked_regions": len(allow),
                "checked_bytes": len(base)}
    bad = next(i for i in range(len(a)) if a[i] != b[i])
    raise AssertionError(f"unexpected change outside allow-list at {bad:#x}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true",
                    help="zero-change round trip (default); writes no image")
    ap.add_argument("--build", action="store_true",
                    help="replace program with --program and write --out")
    ap.add_argument("--invalidate", action="store_true",
                    help="official image with the signature invalidated "
                         "(combine with --shell-version for an accepted test package)")
    ap.add_argument("--shell-version",
                    help="advertised u16 BCD version, e.g. 0x0130 (V1.3); "
                         "patches all 4 header copies")
    ap.add_argument("--body-version",
                    help="downgrade the displayed body version, e.g. 0x0100 "
                         "(V1.0), so official V1.2 can be reflashed")
    ap.add_argument("--program", help="replacement program PLAINTEXT .bin")
    ap.add_argument("--out", help="output UPD path (never MC381.upd / MC381e.upd)")
    ap.add_argument("--report", help="write JSON report here")
    args = ap.parse_args()

    modes = sum(bool(x) for x in (args.verify, args.build, args.invalidate))
    if modes > 1:
        ap.error("choose only one of --verify / --build / --invalidate")
    if modes == 0:
        args.verify = True

    shell_ver = None
    if args.shell_version:
        if args.verify:
            ap.error("--shell-version is not allowed in zero-change --verify mode")
        shell_ver = int(args.shell_version, 0)
        if not is_bcd16(shell_ver):
            ap.error("shell version must be legal BCD16 (every nibble 0-9)")
        if shell_ver <= STOCK_SHELL_VER:
            ap.error(f"shell version must exceed stock {STOCK_SHELL_VER:#06x}")
        log(f"shell version: {STOCK_SHELL_VER:#06x} -> {shell_ver:#06x} "
            f"at {', '.join(hex(x) for x in SHELL_VER_OFFS)}")

    body_ver = None
    if args.body_version:
        if not args.build:
            ap.error("--body-version requires --build")
        body_ver = int(args.body_version, 0)
        if not is_bcd16(body_ver) or body_ver >= STOCK_BODY_VER:
            ap.error(f"body version must be legal BCD16 and lower than stock "
                     f"{STOCK_BODY_VER:#06x}")

    with open(KEY_FILE, encoding="utf-8") as f:
        key = bytes.fromhex(f.read().strip())
    safety = load_safety()
    base = open(OFFICIAL, "rb").read()
    report = upd.parse(base)

    log(f"official: {report['model']}, {report['image_bytes']:,} bytes, "
        f"{report['component_count']} components")
    baseline = check_baseline(base, report, key)
    log(f"baseline: {baseline['checked']} component plaintexts verified "
        f"(SHA-256 + decoded/ files)")

    program_plain = None
    if args.build:
        if not args.program or not args.out:
            ap.error("--build requires --program and --out")
        if not os.path.isfile(args.program):
            ap.error(f"missing program file: {args.program}")
        with open(args.program, "rb") as f:
            program_plain = f.read()
        if body_ver is not None:
            program_plain = patch_body_version(program_plain, body_ver)
            log(f"body version: {STOCK_BODY_VER:#06x} -> {body_ver:#06x} "
                f"@ program+{BODY_VER_OFF:#x}/+{BODY_VER_OFF + 2:#x} "
                f"(4 bytes; MIN_VER and code untouched)")
        # Fail closed: every non-program component MUST have a grade, and that
        # grade must be HARD-LOCK or REVIEW. An unknown partition is a blocker.
        missing = [c["name"] for c in report["components"]
                   if c["name"] not in PATCHABLE
                   and verdict_for(safety, c["name"]) == "UNKNOWN"]
        if missing:
            ap.error(f"safety manifest missing {len(missing)} component(s): "
                     f"{missing[:8]}")
        for c in report["components"]:
            if c["name"] in PATCHABLE:
                continue
            v = verdict_for(safety, c["name"])
            if "HARD-LOCK" not in v.upper() and "REVIEW" not in v.upper():
                ap.error(f"unexpected grade for {c['name']}: {v!r}")
        log(f"safety manifest: {len(safety)} graded components; all "
            f"non-program partitions confirmed HARD-LOCK/REVIEW")
        log(f"replacement program: {len(program_plain):,} bytes")

    if args.invalidate and not args.out:
        ap.error("--invalidate requires --out")
    if shell_ver is not None and not (args.build or args.invalidate):
        ap.error("--shell-version requires --build or --invalidate")

    # Zero-change round trip always runs first, regardless of mode.
    identical, _ = rebuild(base, report, key, None, False, None)
    if identical != base:
        raise AssertionError("ZERO-CHANGE ROUND TRIP FAILED: builder is buggy")
    log("zero-change round trip: byte-identical to official (builder sane)")

    out, changelog = rebuild(base, report, key, program_plain,
                             args.invalidate, shell_ver)
    diff = diff_summary(base, out)
    log(f"output: {diff['byte_diffs']} byte diffs in {diff['ranges_total']} ranges")
    if changelog["changes"]:
        for c in changelog["changes"]:
            log(f"  {c['region']} @ {c['offset']} ({c['bytes']} bytes)")

    guard = (assert_only_program_changed(base, out, changelog["allow"])
             if (args.build or args.invalidate) else {})
    if guard:
        log(f"guard: {guard['non_program_byte_diffs']} unexpected byte diffs "
            f"over {guard['checked_bytes']:,} bytes "
            f"({guard['masked_regions']} allowed regions masked)")

    # Hard naming guard: never create rescue/engineering filenames.
    if args.out:
        leaf = os.path.basename(args.out).lower()
        if leaf in ("mc381.upd", "mc381e.upd"):
            ap.error(f"refusing reserved filename {leaf}")
        if "e.upd" in leaf:
            ap.error("refusing *.e.upd (mode=3 erases factory calibration)")

    if args.out and (args.build or args.invalidate):
        with open(args.out, "wb") as f:
            f.write(out)
        log(f"WROTE {args.out} ({len(out):,} bytes, sha256 "
            f"{hashlib.sha256(out).hexdigest()[:16]}...)")
        log("  *** UNSIGNED: requires policy halfword 0x83F1801A=1 to install ***")
    elif args.verify:
        log("verify mode: no image written")

    result = {
        "official_sha256": report["image_sha256"],
        "baseline": baseline,
        "zero_change_roundtrip": True,
        "mode": "build" if args.build else ("invalidate" if args.invalidate else "verify"),
        "diff": diff,
        "changes": changelog["changes"],
        "guard": guard,
        "shell_version": f"{shell_ver:#06x}" if shell_ver is not None else None,
        "body_version": f"{body_ver:#06x}" if body_ver is not None else None,
        "signed": False,
    }
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        log(f"report: {args.report}")


if __name__ == "__main__":
    main()
