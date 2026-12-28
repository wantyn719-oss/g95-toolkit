# G95 IMX269 Sensor Readout & 4K Bitrate Clamp Static Survey (2026-12-15)

> Read-only static analysis of `firmware/decoded/03_program.bin` & `06_postboot2.bin`.
> All link-to-runtime conversions use `g95-tools/g95_addr.py`.

## 1. Verified 4K 96 Mbps (`w19 * 48M`) Bitrate Clamp (Implemented in v6.0)
- **Location**: `03_program.bin` link `0x0424C246..0x0424C2DA` (exact G95 counterpart of G85 NOVA `feat.c` `0x2d17d4` / `video-fix 32`).
- **Mechanism**:
  - `0424c252: bl #0x427ab88` (`mode -> encoder_entry` lookup).
  - `0424c296: ldr r1, [pc, #0x2d8]` loads `48,000,000` (`0x02DC6C00`, literal at `0x0424C570`).
  - `0424c29c: ldr r0, [r4, #0x50]` loads `entry[+0x4C]` (`w19 = 2` for 4K 100M).
  - `0424c2a2: muls r0, r1, r0` -> `96,000,000` ceiling.
  - `0424c2b4: cmp r1, r0; 0424c2b6: bhs #0x424c2be` (`0xD202`) clamps `entry.max` to `96M`, then `0424c32c` scales rate-control by `96M / target` (explaining why 125M/150M/200M hardware-measured as `88M / 74M / 55M` in v5.0!).
- **Fix (in v6.0)**:
  - Patch `0x0424C2B6` (`runtime 0x840CC2B6`) `0xD202 (bhs)` → `0xE002 (b)` when `S_VID_RATE > 0`, and restore `0xD202` byte-exact when stock 100M. Keeps `w19 = 2` untouched (safe, matching native 200M FHD entries).

## 2. IMX269 Sensor Readout Mode Table (for v6.1 Full-Width 4K / Open Gate 4:3)
- **Location**: `03_program.bin` starting at link `0x04848E96` (stride **`0x120` = 288 B**):
  - `0x04848E96`: `x0=24, y0=224, 5280×3956, 12-bit` (Full 4:3 Still)
  - `0x04848FB6`: `x0=24, y0=224, 5280×3956, 12-bit`
  - `0x048490D6`: `x0=24, y0=224, 5280×3956, 10-bit` (Full 4:3 Open Gate 10-bit readout!)
  - `0x048491F6`: `x0=24, y0=224, 5280×3956, 10-bit`
  - `0x04849316`: `x0=24, y0=102, 5280×3044, 10-bit` (**Full-Width 16:9 / 3:2 10-bit readout — ZERO 1.26× crop!**)
- Next step for v6.1: trace caller of `0x04848E96`..`0x04849316` and map movie mode-ID → readout row index (analogous to NOVA `opengate.c` / `expo.c`).

## 3. 10-bit / 4:2:2 Hardware Investigation Record
- `03_program.bin`: 0 occurrences of `422` / `10bit` / `High422` in encoder table `0x04503130..0x04503FB0`.
- `34_apu_boot.bin` (256 KB) & `35_apu_inst.bin` (11 KB): 0 ASCII codec/profile strings (opaque DSP code).
- `06_postboot2.bin` @ `0x04FB4AF4`: `420_ / 422_ / 444_ / H264_ / H265_ / Intra` (shared Venus/Leica MP4 metadata tag table).
- Conclusion (Iron Rule 6): absence in preset table proves Panasonic removed 10-bit/4:2:2 presets; underlying encoder silicon register support remains an open hardware question pending APU/register-level probing.
