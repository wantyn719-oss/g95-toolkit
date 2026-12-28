# G95 富士 look 目录（来自 G85/NOVA）

来源：`third_party/repos/nova/developer/src/looks.c` + `third_party/repos/nova_dl/extracted/NOVALUTS.BIN`
（326 条 LUT 记录，96 个 look；其中富士相关 24 个，全部有 LUT）。

## G85 的套用逻辑（已核对源码）

- LUT 胶片：基底用 **Standard 的 42 字节 rec**，上面套 LUT。
- **flags = 7**（NOVA `feat.c`：`0x05` 只应用 chroma；`7` = absolute output）。
- Strength 作用在 LUT 上（`lut9_strength`），不是作用在基底。
- 部分胶片有 `film_wb_of` 白平衡偏移；**Velvia 50 没有偏移（0,0）**。
- 胶片颗粒有默认档位，但 G95 目前还没移植颗粒。

## 24 个富士 look

| NOVA 名 | LUT 名 | 主 LUT | 变体 LUT | 颗粒默认 |
|---|---|---|---:|---:|
| Pro 160C | Fuji 160C | 28 | 29,31,30 | 1 |
| Pastel 400 | Fuji 400H | 32 | 33,35,34 | 1 |
| Pro 800Z | Fuji 800Z | 36 | 37,39,38 | 2 |
| True Neg | Fuji Reala 100 | 19 | — | 1 |
| Super 100 | Fuji Superia 100 | 71 | 72,74,73 | 1 |
| Super 200 | Fuji Superia 200 | 17 | — | 2 |
| Super 400 | Fuji Superia 400 | 79 | 80,82,81 | 2 |
| Super 800 | Fuji Superia 800 | 83 | 84,86,85 | 3 |
| Super 1600 | Superia HG 1600 | 18 | 75,76,78,77 | 3 |
| Extra 800 | Superia X-TRA 800 | 20 | — | 3 |
| Retro Neg | Classic Neg | 313 | — | 2 |
| Vivid Slide | Fuji Velvia 50 | 122 | 285 | 0 |
| Vivid Slide 100 | Velvia 100 Boost | 324 | 121 | 0 |
| Pro Slide 100 | Fuji Provia 100F | 116 | 115,283 | 0 |
| Pro Slide 400F | Fuji Provia 400F | 117 | — | 0 |
| Pro Slide 400 | Fuji Provia 400X | 118 | — | 0 |
| Soft Slide | Fuji Astia 100F | 113 | 112,275 | 0 |
| Easy Slide | Fuji Sensia 100 | 119 | — | 0 |
| Doc Chrome | X-T3 Cl. Chrome | 276 | — | 0 |
| Fine Mono 100 | Fuji Acros 100 | 289 | 271,274,273,272 | 1 |
| Neo Mono 1600 | Fuji Neopan 1600 B | 288 | 67,68,70,69 | 3 |
| Cine Flat | Eterna | 318 | — | 1 |
| Print 3513 | Fuji 3513 CL-map | 141 | 140,142,138 | 1 |
| X-Pro 200S | Superia 200 X-Pro | 120 | — | 2 |

## 现在怎么用

PC 端已经能读 `NOVALUTS.BIN` 并按索引/名字生成 `G95LUT.BIN`：

```bash
python g95-tools/g95_lut_select.py --list
python g95-tools/g95_lut_select.py --film 122
python g95-tools/g95_lut_select.py --film "Velvia"
python g95-tools/g95_lut_select.py --strength 70 --film 122
```

然后把 `G95LUT.BIN` 写到卡上（保留插件）：

```bash
python g95-tools/g95_sdcard.py write --src archive/experiments/lut_select/G95LUT.BIN --name G95LUT.BIN --keep --confirm
```

## 当前状态与缺口

- ✅ flags=7 toggle 插件：`archive/experiments/lut_toggle_flags7/G95LDR.BIN`
  SHA `40cbe42f…`；静态审计 / 插件 sim / 真实 loader 全链路 PASS，已写卡。
- ✅ PC 端单表选择：任意 NOVA 记录都能生成 `G95LUT.BIN`。
- ⬜ 基底确认：G95 当前保留相机当前风格；G85 的 LUT 胶片基底是 Standard。
  下一步确认/强制 Standard（默认 style index 0）。
- ⬜ 白平衡：Velvia 50 不需要；其他胶片（Superia/Portra 等）有
  `film_wb_of` 偏移，G95 的 WB setter 还没证实，需要单独移植。
- ⬜ 颗粒：NOVA 有 grain 默认档位；G95 暂无。
- ⬜ 机内多 look 选择：当前是 PC 选表；下一步 `G95CFG.TXT`，再回放键循环。
- ⬜ 富士数码模拟缺口：Nostalgic Neg、Reala Ace、Bleach Bypass 等
  NOVA 没有，需要 LUMIX Lab/社区 `.cube` 补，先查许可证。

## 建议验证顺序

1. **Velvia 50 (122)**：当前表，先验证 flags=7 的 G85 方式。
2. **Provia 100F (116)**：自然通用，适合看“富士味”是否对。
3. **Classic Chrome (276)**：很多人说的富士数码味。
4. **Classic Neg (313)**：怀旧暖阴影。
5. **Acros 100 (289)**：黑白，最容易看出 LUT 是否生效。
6. 其余 Superia / Reala / 160C/400H/800Z 等按需。
