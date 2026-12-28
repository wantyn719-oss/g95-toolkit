#!/usr/bin/env python3
"""GX9 -> DC-G95 service-USB protocol port: OFFLINE FRAME LAYER ONLY.

SAFETY CONTRACT
  * USB_ENABLED is a hard switch, False by default. connect() refuses to run
    until the camera owner explicitly flips it AND supplies a verified device
    identity. This module was written and self-tested with NO camera attached.
  * No write operation is implemented. ALLOW_WRITES stays False.
  * Unknown models, unknown opcodes and unapproved address ranges are refused
    (flickering-star docs/porting-to-other-models.md: never disable the
    profile checks to make an unrecognised camera proceed).

Frame rules are taken from flickering-star tools/gm1_capture_verify.py and
docs/gx9-memory-reads.md. The G95 address map is UNKNOWN, so no block-read
range is approved by default.
"""
from __future__ import annotations

import argparse
import json
import struct

USB_ENABLED = False
ALLOW_WRITES = False

VID = 0x04DA
PID_SERVICE = 0x2370
PID_NORMAL_MASS_STORAGE = 0x2372     # observed on this machine: DC-G95 in PC mode
PID_NORMAL_PTP = 0x2382

PROFILE_G95 = {
    "model": "DC-G95",
    "vendor_id": VID,
    "product_id": PID_SERVICE,
    "configuration": 1,
    "interface": 0,
    "alternate_setting": 0,
    "class_subclass_protocol": (0xFF, 0xA0, 0xB0),
    "bulk_out": 0x01,
    "bulk_in": 0x82,
    "interrupt_in": 0x83,
    "endpoints": 3,
}

PREPARE_OUT = "4000000000000000"       # vendor setup, index 0
PREPARE_IN = "4000000001000000"        # vendor setup, index 1 (used twice)

READ_OPS = frozenset({0x35, 0x38, 0x70, 0x5C, 0x75, 0x9B})
# GX9-observed read-only operations. 0x9C (RAM word write) is deliberately
# excluded: no writes are implemented in this port.

WORD_FRAME_SIZE = 16
BLOCK_FRAME_SIZE = 1030
BLOCK_PAYLOAD = 1024


def _seal(frame: bytearray) -> bytes:
    """Additive checksum over [1:-2], zero terminator at the end."""
    frame[-2] = sum(frame[1:-2]) & 0xFF
    frame[-1] = 0
    return bytes(frame)


def word_request(op: int, *, index: int = 0, area: int = 0x20) -> bytes:
    """16-byte class-8 frame for a settings/program word read."""
    if op not in (0x38, 0x70):
        raise ValueError(f"op {op:#x} is not a word-read operation")
    f = bytearray(WORD_FRAME_SIZE)
    f[0] = 8
    f[1], f[2] = 0x00, 0xFF          # sequence / complement
    f[3] = op
    if op == 0x38:
        struct.pack_into("<H", f, 4, index)
        f[6] = area
    else:
        struct.pack_into("<I", f, 4, index)
    return _seal(f)


def block_request(start: int, end: int) -> bytes:
    """1030-byte class-1 frame for op 0x5C, exactly 1 KiB of source data."""
    if start % BLOCK_PAYLOAD:
        raise ValueError("start must be 1 KiB aligned")
    if end != start + BLOCK_PAYLOAD:
        raise ValueError("end must be start + 1024")
    f = bytearray(BLOCK_FRAME_SIZE)
    f[0] = 1
    f[1], f[2] = 0x00, 0xFF
    f[3] = 0x5C
    struct.pack_into("<II", f, 4, start, end)
    return _seal(f)


def check_frame(data: bytes, size: int, kind: int) -> None:
    if len(data) != size:
        raise ValueError(f"frame length {len(data)} != {size}")
    if data[0] != kind:
        raise ValueError(f"frame type {data[0]:#x} != {kind:#x}")
    if data[1:3] != b"\x00\xFF":
        raise ValueError("sequence/complement differs")
    if data[-1] != 0:
        raise ValueError("terminator differs")
    if data[-2] != (sum(data[1:-2]) & 0xFF):
        raise ValueError("additive checksum differs")


def parse_reply(data: bytes, op: int) -> dict:
    if op == 0x5C:
        check_frame(data, BLOCK_FRAME_SIZE, 1)
        if data[3] != 0x05:
            raise ValueError(f"block status {data[3]:#x} != 0x05")
        return {"status": data[3], "payload": data[4:-2], "operation": op}
    check_frame(data, WORD_FRAME_SIZE, 8)
    if data[3] != 0x36:
        raise ValueError(f"word status {data[3]:#x} != 0x36")
    if any(data[6:14]):
        raise ValueError("word reply padding differs")
    return {"status": data[3], "payload": data[4:6], "operation": op}


class MaintenanceTransaction:
    """Strict four-step state machine from gm1_capture_verify.py.

    1. control PREPARE_OUT, bulk OUT request frame
    2. control PREPARE_IN, bulk IN one type byte
    3. control PREPARE_IN again, bulk IN the full frame including its type byte
    Any out-of-order transfer raises. No automatic retries, no resets.
    """

    def __init__(self) -> None:
        self.phase = "idle"
        self.pending_op: int | None = None

    def prepare_out(self, setup_hex: str) -> None:
        if self.phase != "idle" or setup_hex != PREPARE_OUT:
            raise ValueError(f"unexpected OUT preparation: {setup_hex} in {self.phase}")
        self.phase = "out_prepared"

    def send_request(self, frame: bytes) -> None:
        if self.phase != "out_prepared":
            raise ValueError("bulk OUT without its preparation")
        self.pending_op = frame[3]
        if self.pending_op not in READ_OPS:
            raise PermissionError(f"op {self.pending_op:#x} is not an approved read")
        self.phase = "need_type_prepare"

    def prepare_in(self, setup_hex: str) -> None:
        if setup_hex != PREPARE_IN:
            raise ValueError(f"unexpected IN preparation: {setup_hex}")
        if self.phase == "need_type_prepare":
            self.phase = "type_prepared"
        elif self.phase == "need_frame_prepare":
            self.phase = "frame_prepared"
        else:
            raise ValueError(f"unexpected IN preparation in phase {self.phase}")

    def read_type(self, one_byte: bytes) -> None:
        if self.phase != "type_prepared" or len(one_byte) != 1:
            raise ValueError("unexpected response-type transfer")
        expected = 1 if self.pending_op == 0x5C else 8
        if one_byte[0] != expected:
            raise ValueError(f"response type {one_byte[0]:#x} != {expected:#x}")
        self.phase = "need_frame_prepare"

    def read_frame(self, frame: bytes) -> dict:
        if self.phase != "frame_prepared":
            raise ValueError("full frame without the second IN preparation")
        result = parse_reply(frame, self.pending_op)
        self.phase = "idle"
        self.pending_op = None
        return result


class ServicePort:
    """Builds read requests only after verifying the G95 service identity."""

    def __init__(self, identity: dict, allow_ranges: tuple[tuple[int, int], ...] = ()) -> None:
        for key, expected in PROFILE_G95.items():
            if identity.get(key) != expected:
                raise PermissionError(
                    f"device identity mismatch on {key}: "
                    f"{identity.get(key)!r} != {expected!r} -- refusing unknown model")
        self.identity = dict(identity)
        self.allow_ranges = list(allow_ranges)

    def build_word_read(self, op: int, index: int = 0, area: int = 0x20) -> bytes:
        if op not in (0x38, 0x70):
            raise PermissionError(f"op {op:#x} is not approved for the G95")
        return word_request(op, index=index, area=area)

    def build_block_read(self, start: int, end: int) -> bytes:
        if not self.allow_ranges:
            raise PermissionError(
                "no G95 address range approved -- the G95 memory map is unknown; "
                "supply an independently evidenced range before sending 0x5C")
        if not any(lo <= start and end <= hi for lo, hi in self.allow_ranges):
            raise PermissionError(f"block {start:#x}..{end:#x} outside approved ranges")
        return block_request(start, end)

    def build_write(self, *args, **kwargs):
        raise PermissionError("writes are not implemented (ALLOW_WRITES=False)")

    def connect(self):
        raise RuntimeError(
            "USB_ENABLED is False. This port was written and tested offline. "
            "Do not enable it without the camera owner's explicit go-ahead.")


def selftest() -> dict:
    checks = []

    def record(label: str, fn) -> None:
        try:
            fn()
            checks.append({"check": label, "ok": True})
        except Exception as exc:
            checks.append({"check": label, "ok": False, "error": str(exc)})

    def word_request_fields() -> None:
        w = word_request(0x38, index=0x3F80)
        check_frame(w, WORD_FRAME_SIZE, 8)
        assert w[3] == 0x38 and w[6] == 0x20
        assert struct.unpack_from("<H", w, 4)[0] == 0x3F80

    def block_request_fields() -> None:
        b = block_request(0x80000000, 0x80000400)
        check_frame(b, BLOCK_FRAME_SIZE, 1)
        assert struct.unpack_from("<II", b, 4) == (0x80000000, 0x80000400)
        assert not any(b[12:-2]), "nonzero padding in block request"

    def corruptions() -> None:
        w = word_request(0x38, index=0x3F80)
        for i in range(len(w)):
            bad = bytearray(w)
            bad[i] ^= 0x01
            try:
                check_frame(bytes(bad), WORD_FRAME_SIZE, 8)
            except ValueError:
                continue
            raise AssertionError(f"corruption at byte {i} was accepted")

    def replies() -> None:
        f = bytearray(WORD_FRAME_SIZE)
        f[0], f[1], f[2], f[3] = 8, 0, 0xFF, 0x36
        f[4:6] = b"\xAB\xCD"
        assert parse_reply(_seal(f), 0x38)["payload"] == b"\xAB\xCD"
        g = bytearray(BLOCK_FRAME_SIZE)
        g[0], g[1], g[2], g[3] = 1, 0, 0xFF, 0x05
        g[4:-2] = bytes(range(256)) * 4
        r = parse_reply(_seal(g), 0x5C)
        assert len(r["payload"]) == 1024
        assert r["payload"][:4] == b"\x00\x01\x02\x03"

    def sequence() -> None:
        t = MaintenanceTransaction()
        t.prepare_out(PREPARE_OUT)
        t.send_request(word_request(0x38, index=0x3F80))
        t.prepare_in(PREPARE_IN)
        t.read_type(bytes([8]))
        t.prepare_in(PREPARE_IN)
        f = bytearray(WORD_FRAME_SIZE)
        f[0], f[1], f[2], f[3] = 8, 0, 0xFF, 0x36
        t.read_frame(_seal(f))
        assert t.phase == "idle"

    def out_of_order() -> None:
        try:
            MaintenanceTransaction().read_type(bytes([8]))
        except ValueError:
            return
        raise AssertionError("out-of-order transfer was accepted")

    def write_rejected() -> None:
        # A well-formed frame carrying a write opcode must be refused by the
        # state machine before any transfer is attempted.
        f = bytearray(WORD_FRAME_SIZE)
        f[0], f[1], f[2], f[3] = 8, 0, 0xFF, 0x9C
        frame = bytes(_seal(f))
        t = MaintenanceTransaction()
        t.prepare_out(PREPARE_OUT)
        try:
            t.send_request(frame)
        except PermissionError:
            return
        raise AssertionError("write opcode was accepted")

    def identity_gate() -> None:
        try:
            ServicePort(dict(PROFILE_G95, model="DC-G9"))
        except PermissionError:
            return
        raise AssertionError("unknown model identity was accepted")

    def range_gate() -> None:
        try:
            ServicePort(dict(PROFILE_G95)).build_block_read(0x80000000, 0x80000400)
        except PermissionError:
            return
        raise AssertionError("unapproved G95 address range was accepted")

    def usb_gate() -> None:
        try:
            ServicePort(dict(PROFILE_G95)).connect()
        except RuntimeError:
            return
        raise AssertionError("USB connected while disabled")

    record("word request frame + fields", word_request_fields)
    record("block request frame + fields", block_request_fields)
    record("all single-bit corruptions rejected", corruptions)
    record("word + block reply parsing", replies)
    record("four-step maintenance sequence", sequence)
    record("out-of-order transfer rejected", out_of_order)
    record("write opcode rejected", write_rejected)
    record("unknown model identity rejected", identity_gate)
    record("unapproved address range rejected", range_gate)
    record("USB hard switch blocks connect()", usb_gate)

    return {"checks": checks, "all_ok": all(c["ok"] for c in checks),
            "usb_enabled": USB_ENABLED, "allow_writes": ALLOW_WRITES}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        print(json.dumps(selftest(), indent=2, ensure_ascii=False))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
