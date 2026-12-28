#!/usr/bin/env python3
"""Static audit for G95 NOVA v3.1 ZH (864x480 calibrated modern UI)."""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v2_audit as VA                                    # noqa: E402
import g95_nova_v3_1_zh_build as B                                # noqa: E402

VA.B = B

if __name__ == "__main__":
    VA.main()
