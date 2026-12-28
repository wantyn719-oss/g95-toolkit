#!/usr/bin/env python3
"""Passive, READ-ONLY USB enumerator for the G95 service-mode hunt.

NEVER opens a device, NEVER sends a command, NEVER binds a driver.
Approach reused from HNGSeries/lumix-g97-reverse (MIT), verified on the
G97 -- the G95's successor, same service USB protocol and RAM map.

Known Panasonic PIDs:
  0x2372 PC(Storage)/MSC | 0x2382 PTP/Tether | 0x2370 SERVICE/native dispatcher
A service/adjustment mode may appear under the SoC's own VID rather than
04da, so --watch reports every USB device appearing or disappearing.

Usage:
  python g95_usb_probe.py            # one-shot snapshot + explicit 2370 verdict
  python g95_usb_probe.py --watch    # poll until Ctrl-C; use while pressing buttons
"""
from __future__ import annotations

import sys
import time

try:
    import libusb_package
except Exception as exc:
    raise SystemExit(f"need pyusb + libusb-package: pip install --user pyusb libusb-package ({exc})")

VID_PANASONIC = 0x04DA
PIDS = {
    0x2372: "PC(Storage)/MSC  <- normal mode",
    0x2382: "PTP/Tether",
    0x2370: "SERVICE / native dispatcher  <- THE ONE",
}


def classes_of(dev) -> tuple:
    out = []
    try:
        for cfg in dev:
            for intf in cfg:
                out.append((intf.bInterfaceClass, intf.bInterfaceSubClass,
                            intf.bInterfaceProtocol))
    except Exception:
        pass
    return tuple(out)


def snapshot() -> set:
    result = set()
    for dev in libusb_package.find(find_all=True):
        try:
            result.add((dev.idVendor, dev.idProduct, classes_of(dev)))
        except Exception:
            continue
    return result


def fmt(item) -> str:
    vid, pid, classes = item
    cls = " ".join("%02x/%02x/%02x" % c for c in classes) or "-"
    tag = ""
    if vid == VID_PANASONIC:
        tag += "  <PANASONIC %s>" % PIDS.get(pid, "PID?")
    if any(c == (0xFF, 0xA0, 0xB0) for c in classes):
        tag += "  *** VENDOR SERVICE ff/a0/b0 -- THE ONE ***"
    elif any(c[0] == 0xFF for c in classes) and vid != VID_PANASONIC:
        tag += "  <vendor-class under non-Panasonic VID -- note it>"
    return "%04x:%04x  [%s]%s" % (vid, pid, cls, tag)


def report(devs: set) -> None:
    pan = sorted(d for d in devs if d[0] == VID_PANASONIC)
    service = sorted(d for d in devs if any(c == (0xFF, 0xA0, 0xB0) for c in d[2]))
    print("Panasonic devices:")
    if pan:
        for d in pan:
            print("  " + fmt(d))
    else:
        print("  NONE (camera not connected, or in a non-04da identity)")
    print("Vendor-service ff/a0/b0 interfaces:", len(service))
    for d in service:
        print("  " + fmt(d))
    hit = any(d[0] == VID_PANASONIC and d[1] == 0x2370 for d in devs)
    print("SERVICE MODE 04da:2370 =", "YES" if hit else "NO")
    if not hit:
        print("  -> camera is still in normal mode (or service device hides under another VID)")


def main() -> None:
    watch = "--watch" in sys.argv
    devs = snapshot()
    print("READ-ONLY USB probe | %d devices | %s" %
          (len(devs), time.strftime("%H:%M:%S")))
    report(devs)
    if not watch:
        return
    print("\nwatching (Ctrl-C to stop). Now do the service combo and plug/unplug USB.")
    prev = devs
    try:
        while True:
            cur = snapshot()
            for d in sorted(cur - prev):
                print(time.strftime("%H:%M:%S"), " +APPEARED ", fmt(d))
            for d in sorted(prev - cur):
                print(time.strftime("%H:%M:%S"), " -gone     ", fmt(d))
            if any(d[0] == VID_PANASONIC and d[1] == 0x2370 for d in cur - prev):
                print(">>> 04da:2370 APPEARED -- service mode reached")
            prev = cur
            time.sleep(0.3)
    except KeyboardInterrupt:
        print("\nstopped.")


if __name__ == "__main__":
    main()
