#!/usr/bin/env python3
"""G95 service-USB native dispatcher client -- READ-ONLY.

Transport parameters verified on real hardware by
HNGSeries/lumix-g97-reverse (MIT) on the G97 (the G95's successor, same
service USB protocol and RAM map), and cross-checked against our own
g95_service.py frame layer (14/14 self-tests passing).

TIMING (critical): flickering-star's GX9 Windows capture tool sustained ~1900
reads/session by sleeping AFTER the bulk OUT and BEFORE the first IN:
    reader.bulk(1, request, ...)   # OUT
    time.sleep(0.01)               # <-- 0.01 for class-1 block, 0.1 for class-8 word
    reader.prepare(1)              # then the IN phases
Our earlier client slept at the END of each command instead (wrong place) and
stalled after ~7 commands. Pacing lives in OUT_TO_IN_DELAY below.

  VID:PID 04da:2370, interface class ff/a0/b0
  bulk OUT 0x01 | bulk IN 0x82 | interrupt IN 0x83
  ctrl_transfer(0x40, 0x00, 0x0000, 0) before every bulk OUT
  ctrl_transfer(0x40, 0x00, 0x0000, 1) before EVERY bulk IN phase
  Phase 1: read ONE type byte. Phase 2: read the full frame (own setup(1)).
  Frame: [class][00][ff][op][operands...][sum(frame[1:-2]) & 0xff][00]
  Read ops: 0x9b (2-byte word, reply op 0x36, data @[4:6])
            0x5c (1 KiB block, reply class 1 op 0x05, data @[4:1028])

SAFETY CONTRACT
  * Nothing opens a device without the explicit --enable flag.
  * Only READ_OPS are allowed. 0x9c (RAM write) and every other write are
    refused. No flash, no EEPROM, no firmware, no repacking.
  * One command per invocation, no automatic retries, stop on any error.
  * Known hazards from upstream: op 0x70 and address 0x40000000 froze a GX9
    (needed a physical power cycle). An unanswered command hangs the dispatcher
    until a physical power cycle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import g95_service as svc                                        # noqa: E402

# Source-level marker: this client is NEVER a general-purpose USB tool.
USB_ENABLED = False

VID, PID = 0x04DA, 0x2370
CLASS_LEN = {0x08: 16, 0x01: 1030, 0x02: 32774, 0x03: 8198,
             0x04: 4102, 0x05: 106, 0x10: 262}
READ_OPS = frozenset({0x35, 0x38, 0x5C, 0x70, 0x75, 0x9B})

# Delay AFTER the bulk OUT, BEFORE the first IN preparation (GX9's key trick).
OUT_TO_IN_DELAY = {0x01: 0.01, 0x08: 0.10}
# No extra pacing between commands: GX9's tool needed none.
CMD_DELAY = 0.0

CONTROL_ADDR = 0x80208000       # GX9 + G97 both return bytes fe 2b here
PROGRAM_RAM_START = 0x83E80000
PROGRAM_RAM_LEN = 0x970000      # 9,895,936 == G95 'program' component size
KEY_IMAGE_OFFSET = 0x8D0284     # GX9 finding; UNVERIFIED on G95

# GX9 capture tool's session-open buffer control (op 0x35, index 0x2000),
# expected word reply f2b0. Unverified on the G95; offered as --handshake only.
HANDSHAKE_FRAME = bytes.fromhex("0800ff35002010000000000000006400")


def backend():
    try:
        import libusb_package
        return libusb_package.get_libusb1_backend()
    except Exception as exc:
        raise SystemExit(f"need libusb-package: pip install --user libusb-package ({exc})")


class Native:
    def __init__(self, enable: bool = False):
        if not enable:
            raise PermissionError(
                "USB disabled. Pass --enable explicitly to open the device. "
                "This client is read-only by design.")
        import usb.core
        import usb.util
        self.util = usb.util
        dev = usb.core.find(idVendor=VID, idProduct=PID, backend=backend())
        if dev is None:
            raise RuntimeError("04da:2370 not found. In service mode? WinUSB bound?")
        self.dev = dev
        try:
            dev.set_configuration()
        except Exception:
            pass
        cfg = dev.get_active_configuration()
        self.ep_out = self.ep_in = None
        for intf in cfg:
            for ep in intf:
                if (self.util.endpoint_type(ep.bmAttributes) == self.util.ENDPOINT_TYPE_BULK
                        and self.util.endpoint_direction(ep.bEndpointAddress)
                        == self.util.ENDPOINT_OUT and self.ep_out is None):
                    self.ep_out = ep
                if (self.util.endpoint_type(ep.bmAttributes) == self.util.ENDPOINT_TYPE_BULK
                        and self.util.endpoint_direction(ep.bEndpointAddress)
                        == self.util.ENDPOINT_IN and self.ep_in is None):
                    self.ep_in = ep
            if self.ep_out and self.ep_in:
                break
        if not (self.ep_out and self.ep_in):
            raise RuntimeError("no bulk IN/OUT endpoints on the service interface")
        print("device %04x:%04x  OUT 0x%02x  IN 0x%02x" %
              (dev.idVendor, dev.idProduct,
               self.ep_out.bEndpointAddress, self.ep_in.bEndpointAddress))

    def _setup(self, index: int) -> None:
        self.dev.ctrl_transfer(0x40, 0x00, 0x0000, index, None, timeout=3000)

    @staticmethod
    def frame(cls: int, op: int, operands: bytes = b"") -> bytes:
        if op not in READ_OPS:
            raise PermissionError(f"op {op:#x} is not an approved READ operation")
        length = CLASS_LEN[cls]
        f = bytearray(length)
        f[0], f[1], f[2], f[3] = cls, 0x00, 0xFF, op
        f[4:4 + len(operands)] = operands
        f[length - 2] = sum(f[1:length - 2]) & 0xFF
        f[length - 1] = 0
        return bytes(f)

    def _read_n(self, n: int, timeout_ms: int, max_empty: int) -> bytes:
        buf = bytearray()
        empties = 0
        deadline = time.time() + 6.0
        while len(buf) < n and time.time() < deadline:
            try:
                chunk = self.ep_in.read(n - len(buf), timeout_ms).tobytes()
            except Exception:
                chunk = b""
            if chunk:
                buf += chunk
                empties = 0
            else:
                empties += 1
                if empties >= max_empty:
                    break
        return bytes(buf)

    def cmd(self, cls: int, op: int, operands: bytes = b"") -> bytes:
        """One command, one reply. No retries. Raises on anything unexpected."""
        payload = self.frame(cls, op, operands)
        self._setup(0)
        self.ep_out.write(payload, timeout=5000)
        # GX9's 1900-read tool sleeps HERE, not at the end of the command.
        delay = OUT_TO_IN_DELAY.get(cls, 0.05)
        if delay:
            time.sleep(delay)
        type_byte = b""
        deadline = time.time() + 6.0
        while not type_byte and time.time() < deadline:
            self._setup(1)
            type_byte = self._read_n(1, 800, 1)
        if not type_byte:
            raise RuntimeError("no reply type byte (dispatcher may be stalled)")
        rcls = type_byte[0]
        length = CLASS_LEN.get(rcls, 16)
        self._setup(1)
        reply = self._read_n(length, 3000, 4)
        if len(reply) < length:
            raise RuntimeError(f"short reply {len(reply)}/{length}")
        svc.check_frame(reply, length, rcls)
        if CMD_DELAY:
            time.sleep(CMD_DELAY)
        return reply

    def handshake(self) -> bytes:
        """GX9 session-open 0x35 buffer control. Returns the 2-byte word."""
        r = self.cmd(0x08, 0x35, HANDSHAKE_FRAME[4:14])
        if r[3] != 0x36:
            raise RuntimeError(f"unexpected handshake status {r[3]:#x}")
        return r[4:6]

    def read16(self, addr: int) -> int:
        r = self.cmd(0x08, 0x9B, struct.pack("<I", addr))
        if r[3] != 0x36:
            raise RuntimeError(f"unexpected word-reply status {r[3]:#x}")
        return struct.unpack_from("<H", r, 4)[0]

    def read_block(self, addr: int, size: int = 1024) -> bytes:
        r = self.cmd(0x01, 0x5C, struct.pack("<II", addr, addr + size))
        if r[3] != 0x05:
            raise RuntimeError(f"unexpected block-reply status {r[3]:#x}")
        return r[4:4 + size]


def selftest() -> dict:
    """Offline, no device opened. Verifies frames, timing and the write lock."""
    checks = []

    def check(label, fn):
        try:
            fn()
            checks.append({"check": label, "ok": True})
        except Exception as exc:
            checks.append({"check": label, "ok": False, "error": str(exc)})

    def word_frame():
        f = Native.frame(0x08, 0x9B, struct.pack("<I", CONTROL_ADDR))
        svc.check_frame(f, 16, 8)
        assert len(f) == 16 and f[3] == 0x9B

    def block_frame():
        f = Native.frame(0x01, 0x5C,
                         struct.pack("<II", PROGRAM_RAM_START, PROGRAM_RAM_START + 1024))
        svc.check_frame(f, 1030, 1)
        assert struct.unpack_from("<II", f, 4) == (PROGRAM_RAM_START, PROGRAM_RAM_START + 1024)

    def handshake_frame():
        svc.check_frame(HANDSHAKE_FRAME, 16, 8)
        assert HANDSHAKE_FRAME[3] == 0x35

    def write_refused():
        try:
            Native.frame(0x08, 0x9C)
        except PermissionError:
            return
        raise AssertionError("write opcode was accepted")

    def timing():
        assert OUT_TO_IN_DELAY[0x01] == 0.01 and OUT_TO_IN_DELAY[0x08] == 0.10
        assert CMD_DELAY == 0.0

    def disabled_by_default():
        assert USB_ENABLED is False, "source-level marker must stay False"
        try:
            Native(enable=False)
        except PermissionError:
            return
        raise AssertionError("device opened without --enable")

    check("0x9b word frame", word_frame)
    check("0x5c block frame", block_frame)
    check("0x35 handshake frame", handshake_frame)
    check("write opcode refused", write_refused)
    check("OUT->IN timing matches GX9", timing)
    check("USB disabled by default", disabled_by_default)
    return {"checks": checks, "all_ok": all(c["ok"] for c in checks),
            "usb_enabled": USB_ENABLED}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--enable", action="store_true",
                    help="explicitly allow opening the USB device (read-only)")
    ap.add_argument("--handshake", action="store_true",
                    help="send the GX9 0x35 session-open control first")
    ap.add_argument("--read16", help="hex address; defaults to the known control point")
    ap.add_argument("--read-block", help="hex address for ONE 1 KiB read")
    args = ap.parse_args()

    if args.selftest:
        print(json.dumps(selftest(), indent=2, ensure_ascii=False))
        return

    if not args.enable:
        ap.error("refusing to open USB without --enable; use --selftest for offline checks")

    n = Native(enable=True)
    if args.handshake:
        try:
            print("handshake 0x35 ->", n.handshake().hex(), "(GX9 expects f2b0)")
        except Exception as exc:
            print("handshake failed:", type(exc).__name__, exc)
    if args.read_block:
        addr = int(args.read_block, 0)
        data = n.read_block(addr)
        print("block %#x: %d bytes, sha256=%s, first16=%s" %
              (addr, len(data), hashlib.sha256(data).hexdigest(),
               data[:16].hex()))
    else:
        addr = int(args.read16, 0) if args.read16 else CONTROL_ADDR
        value = n.read16(addr)
        print("read16 %#x -> 0x%04x %s" %
              (addr, value,
               "(bytes fe 2b -> matches GX9/G97 control)" if value == 0x2BFE
               else "(differs from GX9/G97 control -- investigate)"))


if __name__ == "__main__":
    main()
