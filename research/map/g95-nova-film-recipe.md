# G85/NOVA film LUT recipe vs the G95 port (2026-12-10)

Source: `third_party/repos/nova/developer/src/feat.c`, `looks.c`, `filmdb.c`,
`gen/mkluts.py`, `gen/looks_lib.py`.

## What G85/NOVA actually does

- **LUT flags are 7, not 5.** `feat_apply_engine` sets
  `p->lut_flags = 7;` with the source comment:
  *"absolute output: with 0x05 the camera applies only the chroma part
  (hardware result)"*. `feat_plan_apply` calls `lut3d_apply_packed()`, then
  `lut3d_set_flags(image, 7)` because 7 != 5.
- **LUT film = base picture style + LUT.** `lutfilm` is true when the look
  has `LK->lut >= 0`. The base `LK->rec` (42-byte picture-style record) is
  applied exactly (`lstr = 100`); the user's Strength is applied to the LUT,
  not to the base:
  `lut9_strength(film_tab, comp_tab, cfg.look_strength)`.
- **Additional look edits:** `family_edit_all(5, fam_from_look, LK)`
  (colour family), optional tone/saturation/texture, and per-film WB shift
  in `film_wb_of()` (pre-LUT linear WB).
- **Velvia 50 record** (`looks.c`):
  `{"Vivid Slide","",{42-byte rec},0,0,0,2,0,122,0,1,{285,-1,-1,-1},
  "Fuji Velvia 50"}` — LUT index 122 (`0x7A`), base rec present.
- **Velvia 50 has no per-film WB shift**: id 122 is not in `film_wb_of()`,
  so `(ab, gm) = (0, 0)`. WB is not the missing piece for this look.
- Film DB description: “Vivid slide film, hard contrast”, E-6, ISO 50.

## What the G95 port currently does

- Selector/toggle writes the 729-node packed table at the active LUT
  section (site1 `0x8405C506`), `mode=7`, and **`flags=5`**.
- It keeps the camera's current base picture style; it does not apply the
  G85 look's 42-byte base `rec` or `family_edit_all`.
- Velvia 50 table index `0x7A` matches NOVA (122).
- Stock capture/restore + Playback toggle already work (A/B/C confirmed).

## Consequence

- `flags=5` explains the “only colour changed / looks muted” result: the
  camera applies only the chroma part, leaving the stock tone/contrast.
- The next single-variable test is **flags=7** with the same Velvia 50
  table and the same toggle. Offline build:
  `archive/experiments/lut_toggle_flags7/G95LDR.BIN` SHA
  `40cbe42f39c70a41bc92de360f56edb92f575c2122c8f63a761b80f96f7523be`;
  static audit, plugin Unicorn, and full-chain loader sim all PASS.
- If flags=7 is still not close enough, the next port is the base `rec`
  (picture style) and the colour-family edit; WB is not needed for Velvia 50.
- Strength can be applied on the PC side by pre-blending the table
  (`g95_lut_select.py --strength`), equivalent to NOVA's
  `lut9_strength` for the LUT part.
