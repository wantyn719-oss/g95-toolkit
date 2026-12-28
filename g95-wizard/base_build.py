#!/usr/bin/env python3
"""Reproduce the current validated G95 base (68eb2f0a…) from the official V1.2.

The old g95-installer patches are stale (they produce an older base). This
builder uses the exact patch bytes extracted from the *current* base:

  - program bridge  @ file 0x940000 (96 B)
  - program payload @ file 0x940800 (1024 B)
  - postboot1 hook  @ file 0x000030 (4 B)
  - body version 0x0101, advertised shell version 0x0131

It rebuilds both encrypted components, updates directory SHA-256 entries,
flips the ECDSA signature byte (policy injection is still required), and
recomputes the outer CRC32. The output must be byte-identical to
`artifacts/base/postboot1_probe/G95__V13.bin`.

Usage:
  python g95-wizard/tools/build_base.py \
      --official firmware/official/MC381.upd \
      --out /tmp/G95__V13.bin
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_addr_audit as AA                                       # noqa: E402
import g95_build_base as B                                        # noqa: E402
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

OFFICIAL_SHA = "b9a1511d72765dcd7c31f964802a99b8e8e2d86ff6a333762af46b541d8f572c"
BASE_SHA = "68eb2f0a3ef3f36291ff3c5c685ba0415e7392b5105a9dee336cb8e99cec823c"
BODY_VER = 0x0101
SHELL_VER = 0x0131
STOCK_BODY_VER = 0x0122
STOCK_SHELL_VER = 0x0122
SHELL_VER_OFFS = (0x01C, 0x01E, 0x2BC, 0x2BE)

BRIDGE_OFF = A.PROGRAM_TAIL_FILE_OFF
PAYLOAD_OFF = A.PAYLOAD_FILE_OFF
BRIDGE_SIZE = 0x60
PAYLOAD_SIZE = 0x400
PB1_HOOK_OFF = 0x30
PB1_HOOK_STOCK = bytes.fromhex("03f60ef4")

DEFAULT_PATCHES = os.path.join(HERE, "patches")
DEFAULT_KEY = os.path.join(ROOT, "g95-tools", "g95_key.txt")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _component_plain(img: bytes, rep: dict, key: bytes, name: str) -> bytes:
    c = next(x for x in rep["components"] if x["name"] == name)
    return aes.decode_cbc(img[c["offset"]:c["offset"] + c["size"]],
                          bytes.fromhex(c["iv"]), key)


def _rebuild_both(base: bytes, rep: dict, key: bytes,
                  prog: bytes, pb1: bytes) -> tuple[bytes, list]:
    """Re-encrypt program+postboot1, update directory SHAs, set versions,
    flip the signature byte, recompute the outer CRC. Returns (image, allow)."""
    img = bytearray(base)
    allow: list[tuple[int, int]] = []
    for name, plain in (("program", prog), ("postboot1", pb1)):
        c = next(x for x in rep["components"] if x["name"] == name)
        if c["flags"] != upd.FLAG_ENCRYPTED:
            raise ValueError(f"{name} is not encrypted; refusing")
        if len(plain) != c["size"]:
            raise ValueError(f"{name} length {len(plain)} != {c['size']}")
        cipher = aes.encode_cbc(plain, bytes.fromhex(c["iv"]), key)
        if len(cipher) != c["size"]:
            raise AssertionError(f"{name} cipher length changed")
        img[c["offset"]:c["offset"] + c["size"]] = cipher
        allow.append((c["offset"], c["offset"] + c["size"]))
        e = upd.DIR_OFF + c["index"] * upd.REC_SIZE + 0x1C
        img[e:e + 0x20] = hashlib.sha256(plain).digest()
        allow.append((e, e + 0x20))

    for off in SHELL_VER_OFFS:
        cur = struct.unpack_from("<H", img, off)[0]
        if cur != STOCK_SHELL_VER:
            raise ValueError(f"unexpected shell version {cur:#06x} @ {off:#x}")
        struct.pack_into("<H", img, off, SHELL_VER)
        allow.append((off, off + 2))
    if bytes(img[0x000:0x040]) != bytes(img[0x2A0:0x2E0]):
        raise AssertionError("outer/inner UPD headers diverged")

    img[upd.SIG_OFF] ^= 0x01
    allow.append((upd.SIG_OFF, upd.SIG_OFF + 1))
    crc = zlib.crc32(memoryview(img)[upd.BODY_OFF:]) & 0xFFFFFFFF
    struct.pack_into("<I", img, upd.CRC_OFF, crc)
    allow.append((upd.CRC_OFF, upd.CRC_OFF + 4))
    return bytes(img), allow


def build(official_path: str, out_path: str, patches_dir: str = DEFAULT_PATCHES,
          key_path: str = DEFAULT_KEY) -> dict:
    official = open(official_path, "rb").read()
    got = _sha(official)
    if got != OFFICIAL_SHA:
        raise ValueError(f"official firmware SHA mismatch\n  got  {got}\n  need {OFFICIAL_SHA}")
    rep = upd.parse(official, strict=True)
    if rep.get("model") != "MC381":
        raise ValueError(f"wrong model: {rep.get('model')!r}")
    upd.verify_clear(official, rep)

    key = bytes.fromhex(open(key_path, encoding="utf-8").read().strip())
    prog = bytearray(_component_plain(official, rep, key, "program"))
    pb1 = bytearray(_component_plain(official, rep, key, "postboot1"))

    if struct.unpack_from("<HH", prog, B.BODY_VER_OFF) != (STOCK_BODY_VER, STOCK_BODY_VER):
        raise ValueError("official body version is not the expected stock 0x0122")
    if prog[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] != b"\xff" * BRIDGE_SIZE or \
       prog[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] != b"\xff" * PAYLOAD_SIZE:
        raise ValueError("official bridge/payload window is not 0xFF-filled")
    if pb1[PB1_HOOK_OFF:PB1_HOOK_OFF + 4] != PB1_HOOK_STOCK:
        raise ValueError("official postboot1 hook is not the expected V1.2 bytes")

    bridge = open(os.path.join(patches_dir, "bridge.bin"), "rb").read()
    payload = open(os.path.join(patches_dir, "payload.bin"), "rb").read()
    hook = open(os.path.join(patches_dir, "postboot1_hook.bin"), "rb").read()
    if len(bridge) != BRIDGE_SIZE or len(payload) != PAYLOAD_SIZE or len(hook) != 4:
        raise ValueError("patch asset size mismatch")

    prog = bytearray(B.patch_body_version(bytes(prog), BODY_VER))
    prog[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] = bridge
    prog[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    pb1[PB1_HOOK_OFF:PB1_HOOK_OFF + 4] = hook

    out, allow = _rebuild_both(official, rep, key, bytes(prog), bytes(pb1))
    guard = B.assert_only_program_changed(official, out, allow)

    # Re-decrypt and verify every patched region in the final image.
    rep2 = upd.parse(out)
    p2 = _component_plain(out, rep2, key, "program")
    b2 = _component_plain(out, rep2, key, "postboot1")
    checks = {
        "body_version": struct.unpack_from("<HH", p2, B.BODY_VER_OFF) == (BODY_VER, BODY_VER),
        "bridge": p2[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] == bridge,
        "payload": p2[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] == payload,
        "postboot1_hook": b2[PB1_HOOK_OFF:PB1_HOOK_OFF + 4] == hook,
        "shell_version": all(struct.unpack_from("<H", out, off)[0] == SHELL_VER
                             for off in SHELL_VER_OFFS),
        "signature_flipped": out[upd.SIG_OFF] != official[upd.SIG_OFF],
        "outside_allow": guard["non_program_byte_diffs"] == 0,
    }
    if not all(checks.values()):
        raise AssertionError(f"patched-image checks failed: {checks}")

    # Address audit: postboot1 hook -> bridge, bridge/payload call targets.
    audit_ok = (
        AA.audit_hook(b2)
        and AA.audit_block(bridge, A.runtime_to_postboot_common(A.LOADER_BRIDGE_RT),
                           A.LOADER_BRIDGE_RT, "bridge")
        and AA.audit_block(payload, A.runtime_to_postboot_common(A.LOADER_PAYLOAD_RT),
                           A.LOADER_PAYLOAD_RT, "payload")
    )
    if not audit_ok:
        raise AssertionError("address audit FAIL")

    sha = _sha(out)
    if sha != BASE_SHA:
        raise AssertionError(f"output SHA mismatch\n  got  {sha}\n  need {BASE_SHA}")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    open(out_path, "wb").write(out)
    report = {
        "official": {"path": official_path, "sha256": got},
        "output": {"path": out_path, "size": len(out), "sha256": sha},
        "patches": {
            "bridge": {"size": len(bridge), "sha256": _sha(bridge)},
            "payload": {"size": len(payload), "sha256": _sha(payload)},
            "postboot1_hook": {"hex": hook.hex(), "sha256": _sha(hook)},
        },
        "versions": {"body": f"{BODY_VER:#06x}", "shell": f"{SHELL_VER:#06x}"},
        "checks": checks,
        "address_audit": "PASS",
    }
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--official", default=os.path.join(ROOT, "firmware/official/MC381.upd"))
    ap.add_argument("--out", default=os.path.join(ROOT, "g95-wizard/out/G95__V13.bin"))
    ap.add_argument("--patches", default=DEFAULT_PATCHES)
    ap.add_argument("--key", default=DEFAULT_KEY)
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    rep = build(a.official, a.out, a.patches, a.key)
    text = json.dumps(rep, indent=2, ensure_ascii=False)
    print(text)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(text + "\n")
    print(f"BASE REPRODUCED: {rep['output']['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
