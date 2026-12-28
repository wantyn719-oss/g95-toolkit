# 24-look 菜单插件报告（LUT OFF + 24 look，3 行滚动窗口）

日期：2026-12-12
插件：`archive/experiments/menu_draw/G95LDR.BIN`
大小：76,032 B（`0x12900`）
SHA-256：`140a2fd9e8cb3e1aa560100ae45851c57bd036383a1adec8220176d1d36f5ce1`
状态：**离线构建 / audit / sim / preflight 全部 PASS；未上机，未写卡，未刷 flash。**
标签方案（协调方 2026-12-12 调整）：**1 bit ASCII 字库 + 运行时放大 blit + 字符串表**，
不再为每个标签预渲染位图；菜单项数量不再受位图预算限制。

## 1. `prior-art:` 记录

| 项 | 内容 |
|---|---|
| library / file | `frxncyyy/nova` — `developer/src/menu.h`、`menu.c`（`build_view`/`build_lut`/`draw_list_rows`/`more_marks`/`ui_scrollbar`）、`pages.c`（`TABS`/looks）、`gfx.c:110-244`（文字/图标）、`assets.h`（生成字体） |
| library / file | `third_party/repos/luminol`（S5/MC801）— 见 `research/map/prior-art-luminol-s5.md` §8.1 第 3、8 条：原生字体/小字模省内存；1 KiB 栈、大缓冲走堆的纪律 |
| func | NOVA 菜单是数据驱动：`page.items[]` + `n` + 行/滚动 helper；look 表来自 `filmdb.c`/`looks.c`，文字由 `asset_blob` 里的生成字体渲染 |
| what | 页面模型把「条目数据」和「渲染」分开，翻页/滚动只改窗口索引；字体是共享资源，不是每条目位图 |
| g95_counter | 本项目原实现：3 个固定标签（`LABEL_TEXTS`）+ 每标签 0x6000 B 的 32 位预渲染位图；只能放 2 张表（90,112 B 插件） |
| same | 数据驱动条目表、窗口滚动、选中项高亮、共享字体渲染；菜单状态只存索引 |
| differ | NOVA 用 720×480 / 48 行 band + 134 KB `asset_blob`；G95 用 1024×768 整幅双缓冲直写，字体必须自建（不能搬 NOVA 字库）；NOVA 常驻 24 KiB 栈，G95 插件 128 KB 且不能开任务 |
| verify | 本机脚本：`g95_menu_draw_build.py` 生成 25 项 look 表/字符串/字库；`audit` 逐项解析 look 表与字库；`sim` 用 Unicorn 跑 25 项滚动、回绕、字体展开像素；`preflight` 从真实固件核对 hook/ABI/serial。NOVA/ S5 的地址一律未照搬 |

按 `research/map/prior-art-g85-nova.md` §4（菜单/分页）与
`research/map/prior-art-luminol-s5.md` §8（内存纪律）执行：数据驱动、共享字体、
不嵌 134 KB 字库、不建任务；所有 G95 地址仍由 `g95_addr.py` 生成。

## 2. 改动文件

| 文件 | 改动 |
|---|---|
| `g95-tools/g95_menu_draw_build.py` | 25 项 look 表（`LUT OFF` + 24 look）、`S_WIN` 滚动窗口、上下回绕；1 bit 5×7 字库（96 B 映射 + 47 字形）+ 字符串表；`build_text` 运行时 4× 放大 blit；`build_draw`/`build_swap`/key stub/installer 改为查表；consumer scratch 从 `0x847C0D80`（与 `S_SERIAL` 重叠）移到插件内 `0x847D11C0`；布局重排（text 0x0F00、LUT stub 0x0FC0、looktab 0x1240、strings 0x1400、font 0x1520、tables 0x1700） |
| `g95-tools/g95_menu_draw_audit.py` | 新布局检查；25 项 look 表/字符串/24 张表逐字节对 `NOVALUTS.BIN`；字库 map/字形/每个标签字符；text 是 leaf；draw 查表 + 3 行循环；key stub 25 项/窗口；consumer scratch 不重叠状态 |
| `g95-tools/g95_menu_draw_sim.py` | 25 项上下/回绕/25 步全覆盖；窗口滚动（3..5 行）；字体展开像素（白色 4×4 块 + 透明块保持背景）；SET/guard；settle/hold；LUT serial（Velvia/Acros/OFF）；consumer 不动 `S_SERIAL` |
| `g95-tools/g95_menu_draw_preflight.py` | 保留全部旧检查；新增插件窗口/大小、25 项 look 表、字库、text leaf、draw 查表、25 项 key stub、scratch 不重叠、sim 新里程碑；报告改为 `research/preflight/menu_draw_24look_2026-12-12.json` |
| `g95-tools/g95_menu_draw_budget.py` | 新增：脚本计算各区域字节与插件总大小，并对 32 位位图 / 1 bit 掩码 / 2 bit 掩码做预算对比 |
| `archive/experiments/menu_draw/G95LDR.BIN` | 新构建（76,032 B） |
| `archive/experiments/menu_draw/menu_draw_report.json` | 构建报告（含 budget 段） |
| `research/preflight/menu_draw_24look_2026-12-12.json` | 55 项预检报告 |

## 3. 设计要点

- **look 表**（25×16 B）：`{const char *label, u32 table, u32 flags, u32 reserved}`。
  item 0 = `LUT OFF`（table=0 → LUT stub 还原 stock）；item i = `LOOKS[i-1]`，
  table 指向 24 张 2916 B 表中的第 i 张。flags：OFF=0、`ACROS 100`=5（保留已实测行为）、
  其余=7（NOVA 生产值）。没有 24 段分支。
- **窗口**：`S_WIN`（0..22）为可见首行；Up 到 0 时回绕到 24 且 win=22，
  Down 到 24 时回绕到 0 且 win=0；其余情况窗口只在选中项离开 `[win, win+2]` 时移动，
  选中项始终可见。draw 只做 `item = win + row`，无需模运算。
- **字库**：`FONT5X7` 47 个字形（空格、`- . / : , + ( ) % ?`、A–Z、0–9），
  每字形 7 行、每行 1 bit/像素（存 bits7..3）；96 B 映射覆盖 0x20–0x7F，
  渲染时小写折成大写、越界字节按空格。`build_text` 每字形像素展开成 4×4 个
  32 位像素，全 0 位保持背景（等价透明跳过）。字符串在 `0x1400` 起，25 条 NUL 结尾。
- **保留项**：key stub（AF/AE 开门、d-pad 选择、SET 关、Playback 退出）、
  60 帧 settle、drawn gate、hold cap 1200、consumer 只改交给原厂 UI 的拷贝、
  per-look 单调 `S_SERIAL`、installer 还原 live/still/UI 旧钩子、LUT stub 的
  flags/mode/729 字/签名。
- **修掉的状态重叠**：旧 consumer scratch `0x847C0D80` 落在 `S_SERIAL`（state+0x80）
  上，每次藏键都会清掉 serial；新 scratch 在插件内 `0x847D11C0`（0x54 B），
  audit/sim/preflight 都断言它不与 state/looktab 重叠。

## 4. 内存预算（脚本输出，`g95-tools/g95_menu_draw_budget.py`）

```text
region                                                  bytes       hex
------------------------------------------------------------------------
code+state prefix (0x0000..LOOKTAB_OFF)                  4672    0x1240
look table (25 x 16 B)                                    400     0x190
string table (25 NUL-terminated labels)                   269     0x10d
font map (96 bytes, 0x20..0x7f)                            96      0x60
glyph bytes (47 glyphs x 7 B)                             329     0x149
24 packed LUT tables (24 x 2916 B)                      69984   0x11160
------------------------------------------------------------------------
accounted total                                         75750   0x127e6
alignment padding (file size - accounted)                 282     0x11a
PLUGIN_SIZE (header fsize)                              76032   0x12900
headroom to STOCK_BUF (0x18000)                         22272    0x5700
headroom to window end (0x20000)                        55040    0xd700

rejected label schemes (same 25 texts, scale 4, 28 px rows):
scheme                                                  bytes  +tables+code   0x18000   0x20000
32-bit white-on-transparent (old LABEL_STRIDE style)   644672        719328      FAIL      FAIL
1-bit mask, rows padded to 32 bits                      21840         96496      PASS      PASS
2-bit mask, bit-packed rows                             40292        114948      FAIL      PASS
chosen: shared 1-bit font + strings + look table         1094         75750      PASS      PASS

BUDGET PASS: plugin 76032 B, 22272 B below STOCK_BUF; font+strings 694 B
```

说明：`STOCK_BUF` 仍在 `0x847E8000`（插件 +0x18000），postboot1 在 +0x20000；
新插件 0x12900 远低于两处，因此**不需要移动任何运行时缓冲**。旧 32 位位图方案
（644,672 B）连 128 KB 窗口都放不下；1 bit 掩码方案能进 0x18000 但只剩 1.8 KB
余量；字库+字符串只占 1,094 B，余量 22,272 B。

## 5. 验收命令完整输出

### 5.1 `python g95-tools/g95_addr.py`

```text
OK   program link->runtime hook: got 0x83f79060, want 0x83f79060
OK   program link->runtime fs_mount: got 0x8416986e, want 0x8416986e
OK   program link->runtime dcache: got 0x8434af3c, want 0x8434af3c
OK   program link->runtime icache: got 0x8434b110, want 0x8434b110
OK   program link->runtime flush: got 0x8424285e, want 0x8424285e
OK   program common->runtime parse: got 0x841ff534, want 0x841ff534
OK   program common->runtime open: got 0x84168268, want 0x84168268
OK   postboot1 common->runtime bridge: got 0x847c0000, want 0x847c0000
OK   postboot1 common->runtime old bug: got 0x84940000, want 0x84940000
OK   program runtime->link roundtrip: got 0x044cb110, want 0x044cb110
OK   program common roundtrip: got 0x041ff534, want 0x041ff534
OK   postboot common roundtrip: got 0x047c0000, want 0x047c0000
g95_addr self-test PASS
```

### 5.2 `python g95-tools/g95_addr_lint.py g95-tools/g95_menu_draw_build.py`

```text
ADDRESS LINT PASS: 1 file(s), no hand-typed program runtime literals
```

### 5.3 `python g95-tools/g95_menu_draw_build.py`
（Keystone 对 ARM 缓存 helper 的 `mcr` 弃用警告是既有输出，不影响镜像）

```text
warning: deprecated since v7, use 'dsb'
        mcr p15, 0, r0, c7, c10, 4
        ^
warning: deprecated since v7, use 'isb'
        mcr p15, 0, r0, c7, c5, 4
        ^
{
  "plugin": "C:/g95\\archive/experiments/menu_draw\\G95LDR.BIN",
  "size": 76032,
  "sha256": "140a2fd9e8cb3e1aa560100ae45851c57bd036383a1adec8220176d1d36f5ce1",
  "keyscan_site": "0x83f78ef6",
  "keyscan_orig": "0xfe84f177",
  "keyscan_target": "0x840f0c02",
  "new_bl": "0xdbe3f057",
  "funnel_site": "0x848de420",
  "funnel_orig": "0x3a14b570",
  "live_hook": "0x8405c506",
  "live_orig": "0xfb37f7ff",
  "still_hook": "0x8405c99e",
  "still_orig": "0xb8ebf7ff",
  "live_bl": "0xf4fbf364",
  "still_bw": "0xb2cff364",
  "lut_stub": "0x847d0fc0",
  "live_tramp": "0x847c0f00",
  "still_tramp": "0x847c0f40",
  "consumer_hook": "0x8415114e",
  "consumer_orig": "0x41f0e92d",
  "consumer": "0x847d1100",
  "new_cons": "0xb7d7f27f",
  "table_off": "0x1700",
  "table_count": 24,
  "velvia_va": "0x847d2264",
  "acros_va": "0x847d1700",
  "new_fb": "0xbaaef6f2",
  "tramp": "0x847d0980",
  "swap": "0x847d09c0",
  "draw": "0x847d0a80",
  "text": "0x847d0f00",
  "looktab": "0x847d1240",
  "strings": "0x847d1400",
  "font_map": "0x847d1520",
  "glyphs": "0x847d1580",
  "stub": "0x847d06c0",
  "key_state": "0x6258348",
  "state_va": "0x847c0d00",
  "state_magic": "0x324e554d",
  "state_bytes": 136,
  "path": "A:\\G95DRAW.BIN\u0000",
  "look_texts": [
    "LUT OFF",
    "ACROS 100",
    "VELVIA 50",
    "CLASSIC NEG",
    "CLASSIC CHROME",
    "ETERNA",
    "PROVIA 100F",
    "ASTIA 100F",
    "SENSIA 100",
    "PROVIA 400F",
    "PROVIA 400X",
    "VELVIA 100",
    "SUPERIA 100",
    "SUPERIA 200",
    "SUPERIA 400",
    "SUPERIA 800",
    "SUPERIA 1600",
    "X-TRA 800",
    "REALA 100",
    "160C",
    "400H",
    "800Z",
    "NEOPAN 1600",
    "3513 CL-MAP",
    "SUPERIA 200 X-PRO"
  ],
  "look_flags": [
    0,
    5,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7,
    7
  ],
  "installer_len": 718,
  "log_len": 78,
  "sync_len": 326,
  "stub_len": 370,
  "draw_len": 430,
  "text_len": 146,
  "lut_stub_len": 160,
  "consumer_len": 102,
  "budget": {
    "font_map_bytes": 96,
    "glyph_bytes": 329,
    "font_total_bytes": 425,
    "glyph_count": 47,
    "string_table_bytes": 269,
    "look_table_bytes": 400,
    "lut_tables_bytes": 69984,
    "code_state_bytes": 4672,
    "scratch_bytes": 84,
    "plugin_size": 76032,
    "headroom_to_stock_buffer": 22272,
    "headroom_to_window": 55040,
    "old_bitmap_scheme_bytes": 644672
  }
}
built C:/g95\archive/experiments/menu_draw\G95LDR.BIN
```

### 5.4 `python g95-tools/g95_menu_draw_audit.py`

```text
G95P header OK: size=0x12900 crc=0xbfeff5b5 sha=140a2fd9e8cb3e1aa560100ae45851c57bd036383a1adec8220176d1d36f5ce1
funnel patch OK: b.w -> trampoline
trampoline OK: suppress -> return 1; else replay prologue
swap OK: 60-frame settle, EGL drain, hold cap, draws both buffers
draw OK: box/border/3 rows, look-table entry, font map, text call
text OK: 1-bit glyph rows -> 4x4 32-bit blocks, transparent skip
font OK: 96-byte ASCII map + 47 glyphs, every label char mapped
look table OK: LUT OFF + 24 looks, strings, tables, flags
installer OK: stale-hook restore, look-table init, hooks, log+sync
LUT stub OK: stock save/restore, flags/mode/729 words, serial sig
key stub OK: 25 items, window scroll, serial, data-driven look
LUT trampolines OK: stub + b.w to the original commit
consumer OK: strips 0x2f from the copy; scratch clear of state
log/path OK: A:\G95DRAW.BIN
budget OK: font+strings+looktab+tables within the plugin window
MENU DRAW STATIC AUDIT PASS
```

### 5.5 `python g95-tools/g95_menu_draw_sim.py`

```text
key stub: AF/AE opens, 25-item Up/Down, window scroll
key stub: selection wraps 0 -> 24 -> 0, window stays visible
key stub: 25 steps cover every look, serial monotonic
key stub: SET closes and clears the load guard
settle: 60 passes, no EGL; 61st suppresses and waits
swap: frozen, both buffers hold 3 rows of font-rendered strings
swap: scrolled window shows items 3..5 with item 5 highlighted
swap hold: eglWaitClient each frame; cap releases the swap
swap: menu closed returns 0
trampoline: closed path replays prologue and returns
LUT stub: flags=7, mode=7, 729 words copied, serial signature 0x4C123456/0x4C335800
LUT stub: Acros uses flags=5, its table, and a new signature serial
LUT stub: NULL pointer restores the saved stock section
consumer: menu open strips 0x2f from the copy, state/serial untouched
consumer: menu closed passes the original state pointer
MENU DRAW SIM PASS
```

### 5.6 `python g95-tools/g95_menu_draw_preflight.py`

```text
PREFLIGHT PASS: 55 checks; report C:/g95\research/preflight\menu_draw_24look_2026-12-12.json
```

## 6. 断言调整说明（没有弱化，只有随布局/方案更新）

- 旧 `draw` 断言固定 3 个标签地址（`0x1200`/`0x847d`）和固定宽度（`0xa4`）；
  新实现没有预渲染标签，改为断言：look 表入口（`lsls #4` + `0x1240`）、
  字库映射（`0x1520`）、text 调用（`0x0f01`）、3 行循环（`cmp r7,#3` + `blt`）。
- 旧 `blit` 断言 32 位像素拷贝；新 `text` 断言 1 bit 行、`lsls #0x18` 对齐、
  `lsls #1` 取位、`str.w` 4 个字、透明跳过（`blo`）、leaf（无 `bl`）。
- 旧 key stub 断言 `mod 3`；新断言 `cmp r1,#0x19`（25）、窗口字段 `0x84`、
  look 表查表；serial 断言保留。
- 旧 installer 有 3 段 `cmp r9,#1/#2` 选择分支；新断言查表，
  并新增 `assert "cmp sb, #1" not in it` 防止分支回退。
- 旧 consumer 断言 scratch `0x847C0D80`；新断言 `0x847D11C0` + 不重叠状态/ looktab。
- 旧 `LABEL_TEXTS`/`LABEL_STRIDE` 断言（72 KB 位图）删除，因为该方案已被
  协调方指定替换；新增 look 表 25 项、字符串逐字节、24 张表逐字节、
  字库 map/字形、预算等更强检查。

## 7. 已知缺口 / 未验证

- **未上机**：本轮只做离线构建/审计/仿真/预检；没有写 SD 卡、没有碰相机、没有刷 flash。
- **24 张表的实机行为**：serial 机制已仿真/预检，但“连续切换 24 个 look 时 stills
  单元都重新上传”仍需一次实机（拍照）确认，尤其是 Acros flags=5 与其他 flags=7 的差异。
- **字库覆盖**：当前定义了 A–Z、0–9 和常用标点（映射表覆盖 0x20–0x7F，未定义字符按空格），
  小写折成大写；以后加视频规格等文字时，若出现新的符号需扩字形（每字形 7 B，预算充足）。
- **窗口不换行**：窗口始终是 `win..win+2`（win≤22），回绕时显示列表末尾到开头，
  这是有意的；如果产品要求“窗口本身循环显示”，需要改 draw 的取模（当前无模运算）。
- **consumer 藏键覆盖**：依旧依赖原厂回放 App 走 `0x8415114E` consumer；若它绕过
  consumer 直接读 `ks`，d-pad 仍可能触发原厂行为（与上一版相同，未改变）。
- **hold cap 1200 / settle 60 未实机复测**：逻辑未改，仿真 PASS；但新插件首次上机
  仍按 STATUS 的稳定窗口流程先验证菜单显示/按键，再验证 24 look。
