"""Minimal example plugin: write magic 0x47393557 to 0x847C0D00 and return 7."""
PLUGIN_SRC = [
    "movw r0, #0x3557", "movt r0, #0x4739",
    "movw r1, #0x0D00", "movt r1, #0x847C",
    "str r0, [r1]",
    "movs r0, #7",
    "bx lr",
]
