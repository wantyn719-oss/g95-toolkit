# 回放菜单「加载键被当成新上升沿」修复报告（2026-12-13）

构建：`archive/experiments/menu_draw/G95LDR.BIN`
SHA-256 `e682c06791f3f0db5337a2eaa8a8bc04f65b309525e0d1446b476d06b0880775`，
76,032 B（与事故版 `140a2fd9…` 同大小；installer 764 B / key stub 412 B）。

> 本版**未上机**。六道门禁全 PASS；相机、SD 卡、flash 均未触碰。

---

## 1. prior-art

| 项 | 内容 |
|---|---|
| library | `frxncyyy/nova`（本仓库 `third_party/repos/nova`） |
| file / func | `developer/src/fw.c` / `key_after()`：全局 `wait_release`、`prev_raw`（行 190）；菜单打开分支（行 213-224）；`wait_release` 分支（行 219）；打开动作置 `wait_release=1` 并 `prev_raw=raw`（行 230、234） |
| what | NOVA 在固件 key scan 之后处理按键。菜单打开时把 `ks[0]=ks[1]=0`（GX80 允许）；同时置 `wait_release=1`。等待期间只要 `raw` 非 0 就 `prev_raw=raw` 并吞键返回；`raw==0` 才清 `wait_release` 并恢复正常判定。打开菜单的那一下（长按组合键）也会同步刷新 `prev_raw`，所以下一扫描不会把同一按下的松开读成新的边沿。 |
| g95_counter | G95 key-scan 只读钩子 `0x83F78EF6`（原字 `0xFE84F177`，目标 `0x840F0C02`），`ks=0x06258348`。**G95 禁止在 key-scan 内改 `ks`**（半按死机红线：`incident_2026-12-11_sender_hook_halfpress_freeze.json`）。对应物：只读镜像 `S_PREV_AF`(word0)/`S_PREV_PLAY`(word3) + 新增 `S_ARMED` 加载屏蔽窗口。 |
| same | 同一类时序问题：加载/打开瞬间按着的键不能被当成“新按下”；都在每次扫描前刷新 prev；都要等物理松开才恢复正常判定。 |
| differ | NOVA 直接改 `ks` 且所有键在 `ks[0]` 一个 word；G95 不能改 `ks`，且键位分散在 `ks+0x00`（AF/AE `0x400`、上 `0x4`、下 `0x8`、SET `0x20` 推断）与 `ks+0x0C`（Playback `0x20`），因此用两级掩码。G95 不吞键（没有 replay_bits/replay_scans），原厂仍收到按键。 |
| verify | (a) sim 负控：`S_ARMED=0, prev=0` 复现事故（`S_FLAGS=0`、`S_CLOSE=1`）；(b) sim 正式：Playback 按住期间窗口保持，菜单保持打开，松开后再按一次才关；(c) preflight 用 `program.bin` 反查 `KEY_STATE`：key-scan 字面量池 `0x04270FB4`=0x062582F4 加 `+0x54`、全镜像唯一字面量 0x06258348 @ `0x0426F880`、该字面量被 firmware pc-load 引用（`0x0426F6DA`/`0x0426F700`）。 |

---

## 2. 根因复述（引用 incident 字段，并补一条证据解释）

事故 JSON：`research/evidence/incident_2026-12-13_menu_closed_by_load_keypress.json`。

- 钩子正常：`S_SCANS=3219`、`S_SITE=0xdbe3f057`、`S_FINST=1`、`S_LUTINST=1`。
- 菜单从未画出：`S_OPEN=0`、`S_CLOSE=1`、`S_FLAGS=0`、`S_DIRTY=0`、`S_DRAWS=0`、`S_DRAWN=0`。
- 链条：installer 首次加载把 `S_FLAGS` 预置 3（bit0 菜单打开、bit1 回放）；触发加载的那一次 Playback 仍按着，
  key stub 第一次调用时 `S_PREV_PLAY=0` → 读成新上升沿 → `S_FLAGS ^= 2`（bit1 清零）→ 走 close 分支：
  `S_FLAGS &= ~1`、`S_CLOSE++`、清 guard。
- **补充证据（日志是“第二次安装”写的）**：`S_SERIAL=2`、`S_INSTALL=0`、`S_CINST=0` 三个字段只有一种自洽解释——
  close 分支清 guard 后 payload 又装了一次插件；第二次安装 magic 有效、`S_FLAGS` 已为 0，所以不再置
  `S_DIRTY=1`，日志里的 `S_DIRTY=0`、`S_SETTLE=0` 也就是安装瞬间的快照。事故 JSON 已把 `S_INSTALL/S_CINST=0`
  单列为诊断失真（本次一并修掉）。

---

## 3. 改动文件与逐项说明

### 3.1 `g95-tools/g95_menu_draw_build.py`

1. **`S_ARMED = 0x88`，`STATE_BYTES 0x88 → 0x8C`**（行 ~304）。新状态字占最后 4 B；`main()` 增
   `assert S_ARMED + 4 <= STATE_BYTES`，并显式断言 state 块不越过 `GUARD_VA`、`SCRATCH`、`LOOKTAB_VA`、
   `STOCK_BUF`。区域仍在 `0x847C0D00..0x847C0DFF` 内，`GUARD_VA=0x847C0E00` 不动。
2. **`KEY_MASK0 = 0x400|0x4|0x8 = 0x40C`、`KEY_MASK3 = 0x20`**（行 ~245）。掩码只含**实机观测过**的位
   （`research/map/g95-key-bits.md`：AF/AE 0x400、上 0x4、下 0x8、Playback word3 0x20）。
   SET 的 word0 0x20 是“按位序推断、ring 满未抓到”（`research/evidence/keymap_hw_2026-12-12.json`），**不进入 level 等待**：
   若该位实际常高，窗口会永不解除（菜单彻底无响应）；而边沿已由“armed 期间每扫描刷新 prev”抑制，
   不纳入掩码没有副作用。理由写进代码注释。
3. **installer：每次加载都做“加载屏蔽 + prev 播种”**，位置在 `state_ok:` 之后、**安装 key 钩子之前**：
   ```
   r6 = KEY_STATE(0x06258348); r0=[r6]; r1=[r6,#0xc]
   S_PREV_AF = r0; S_PREV_PLAY = r1; S_ARMED = 1
   ```
   这样即使按键在“读状态”和“装钩子”之间松开也不会产生边沿（armed 分支会刷新 prev 再退出）。
4. **installer：state 清零字数改为由布局推导** `STATE_BYTES//4 - 1 = 34`（原硬编码 33），保证 0x8C 全覆盖、
   不越界到 `GUARD_VA`。
5. **installer：接受自己的钩子字**。key 站点除原字 `0xFE84F177` 和两个旧探针字
   `0xDAE3F057/0xDB03F057` 外，增加 `new_bl`（本次 = `0xDBE3F057`）；consumer 站点除原字 `0x41F0E92D`
   外增加 `new_cons`（本次 = `0xB7D7F27F`）。第二次加载 `S_INSTALL=1`、`S_CINST=1`。
   （builder 里用 `new_bl/new_cons` 变量而不是写字面量，地址仍全部由 `g95_addr.py` 生成。）
6. **key stub：新增 armed 分支**，位置在写完 `S_PREV_AF/S_PREV_PLAY/S_W3` 之后、Playback 边沿判定之前：
   ```
   if (S_ARMED) {
       if (word0 & 0x40C) return;      // 仍按着
       if (word3 & 0x20)  return;      // Playback 仍按着
       S_ARMED = 0; return;            // 全部松开：本扫描仍不处理，下一扫描恢复
   }
   ```
   窗口内不做 Playback 开关、不做 AF/AE 开门、不做 close、不处理 d-pad/SET。`ks` 一个字节都不写。
7. 顶部 docstring 同步（未改行为）。

### 3.2 `g95-tools/g95_menu_draw_audit.py`

- 新增 installer 断言：`0x8348/0x625`（KEY_STATE）、`ldr r0,[r6]`、`ldr r1,[r6,#0xc]`、
  `str r0,[r4,#0x3c]`、`str r1,[r4,#0x40]`、`str.w r0,[r4,#0x88]`；**顺序**断言 arm 早于 key 站点装载；
  own hook 字各出现 ≥2 次；`new_bl/new_cons` 必须仍是事故日志里的 `0xdbe3f057`/`0xb7d7f27f`。
- 新增 stub 断言：`ldr.w r1,[r3,#0x88]`、`movw r5,#0x40c`、`movw r5,#0x20`、`str.w r1,[r3,#0x88]`；
  armed 读取必须早于 `eor r1,r1,#2` 和 `tst.w r0,#0x400`；`#0x88` 恰好出现 2 次。
- 新增布局断言：`S_ARMED==0x88`、`STATE_BYTES==0x8C`、state 不越过 `GUARD_VA`、`SCRATCH` 在 state 之后。
- **唯一改动的既有断言**：installer 的清零字数 `movs r1, #0x21` → `#0x22`。原因：state 从 0x88 扩到 0x8C，
  清零字数必须是 34（0x8C/4-1）；断言语义（覆盖全部 payload 字、不动 magic）不变，已在代码注释注明。
  其余既有断言一条未删、未弱化。

### 3.3 `g95-tools/g95_menu_draw_sim.py`

新增 `load_release_test()`，三个场景：
1. **负控**（复现事故）：`S_FLAGS=3, S_DIRTY=1, S_ARMED=0, prev=0`，Playback 按住扫描一次 →
   断言 `S_FLAGS==0`、`S_CLOSE==1`。
2. **正式**：installer 留下的状态（`S_FLAGS=3, S_DIRTY=1, S_PREV_PLAY=0x20, S_ARMED=1`）→ 按住扫描两次
   （第二次同时按 DOWN）→ `S_ARMED==1`、`S_FLAGS&1==1`、`S_CLOSE==0`、`S_DIRTY==1`、`S_SEL==0`；
   松开 → `S_ARMED==0`、`S_FLAGS==3`、`S_CLOSE==0`、`S_DIRTY==1`（菜单仍开）；再按一次 Playback → 才
   `S_FLAGS&1==0`、`S_CLOSE==1`。
3. **AF/AE 在加载瞬间按着**：窗口内不增加 `S_OPEN`；松开后再按 AF/AE 才 `S_OPEN=1`。

### 3.4 `g95-tools/g95_menu_draw_preflight.py`

- 报告文件改为 `research/preflight/menu_draw_24look_2026-12-13.json`（保留 2026-12-12 的历史报告不动）。
- 新增 13 项检查（55 → **68** 项）：`KEY_STATE` 地址与 0x54 结构边界**从 `program.bin` 反查**
  （字面量池 `0x04270FB4` + `adds r1,#0x54`；全镜像唯一字面量 0x06258348 @ `0x0426F880`；该字面量被
  firmware pc-load 引用），不是拿项目常量自证。word 偏移 `+0x00/+0x0C` 是 KSN3/KSN5 实机探针事实，
  预检只断言它们落在固件声明的 0x54 结构内。其余：`state_armed_layout`、`installer_seeds_prev`、
  `installer_arms_before_hook`、`stub_armed_before_edges`、`stub_release_masks`，以及 sim 三条新输出断言。

### 3.5 产物

- `archive/experiments/menu_draw/G95LDR.BIN`（重构建）、`archive/experiments/menu_draw/menu_draw_report.json`（重生成）
- `research/preflight/menu_draw_24look_2026-12-13.json`（新预检报告）

---

## 4. 状态区布局（新旧对照，`STATE_VA=0x847C0D00`）

| 偏移 | 字段 | 旧 (0x88) | 新 (0x8C) | 说明 |
|---|---|---|---|---|
| 0x00 | S_MAGIC | ✓ | ✓ | 'MNU2'，首装清零判据 |
| 0x04 | S_OPEN | ✓ | ✓ | AF/AE 开门次数 |
| 0x08 | S_CLOSE | ✓ | ✓ | 关闭次数（SET 或离开回放） |
| 0x0C | S_SEL | ✓ | ✓ | 选中项 0..24 |
| 0x10 | S_DPOS | ✓ | ✓ | d-pad 正计数 |
| 0x14 | S_DNEG | ✓ | ✓ | d-pad 负计数（诊断） |
| 0x18 | S_HOLD | ✓ | ✓ | 冻结帧计数（cap 1200） |
| 0x1C | S_FLAGS | ✓ | ✓ | bit0 菜单开、bit1 回放模式 |
| 0x20 | S_W3 | ✓ | ✓ | 最近 word3 镜像（诊断） |
| 0x24 | S_SCANS | ✓ | ✓ | 钩子计数 |
| 0x28 | S_LASTDIAL | ✓ | ✓ | 保留 |
| 0x2C | S_SITE | ✓ | ✓ | key 站点原字 |
| 0x30 | S_INSTALL | ✓ | ✓ | key 钩子安装状态 |
| 0x34 | S_HITS | ✓ | ✓ | 每次调用计数 |
| 0x38 | S_SEEN | ✓ | ✓ | 最近 magic 镜像 |
| 0x3C | S_PREV_AF | ✓ | ✓ | 上次 word0（armed 时也刷新） |
| 0x40 | S_PREV_PLAY | ✓ | ✓ | 上次 word3 |
| 0x44 | S_DIRTY | ✓ | ✓ | 需要重画 |
| 0x48 | S_DRAWS | ✓ | ✓ | 抑制次数 |
| 0x4C | S_S | ✓ | ✓ | surface 记录指针（诊断） |
| 0x50 | S_FRONT | ✓ | ✓ | 保留 |
| 0x54 | S_SURF | ✓ | ✓ | 最近 surface（诊断） |
| 0x58 | S_FSITE | ✓ | ✓ | funnel 站点字 |
| 0x5C | S_FINST | ✓ | ✓ | funnel 安装状态 |
| 0x60 | S_LOOKPTR | ✓ | ✓ | 当前 look 表指针 |
| 0x64 | S_LUTINST | ✓ | ✓ | live/still 钩子状态 |
| 0x68 | S_LUTSAVED | ✓ | ✓ | stock 段已备份 |
| 0x6C | S_LOOKFLAGS | ✓ | ✓ | 当前 flags |
| 0x70 | S_CSITE | ✓ | ✓ | consumer 站点字 |
| 0x74 | S_CINST | ✓ | ✓ | consumer 安装状态 |
| 0x78 | S_SETTLE | ✓ | ✓ | 60 帧放行计数 |
| 0x7C | S_DRAWN | ✓ | ✓ | drawn gate |
| 0x80 | S_SERIAL | ✓ | ✓ | LUT 签名 serial |
| 0x84 | S_WIN | ✓ | ✓ | 窗口首行 |
| **0x88** | **S_ARMED** | — | **新增** | 1 = 加载屏蔽窗口；松开后清 0 |
| — | STATE_BYTES | 0x88 | **0x8C** | 140 B；日志从 136 B 变 140 B |

`0x847C0D00+0x8C = 0x847C0D8C < GUARD 0x847C0E00`；`SCRATCH=0x847D11C0` 远在 state 之后，
`LOOKTAB_VA=0x847D1240` 不重叠，`STOCK_BUF=0x847E8000` 不重叠（audit/preflight/builder 三处断言）。

---

## 5. 六条验收命令完整输出

```
$ python g95-tools/g95_addr.py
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

```
$ python g95-tools/g95_addr_lint.py g95-tools/g95_menu_draw_build.py
ADDRESS LINT PASS: 1 file(s), no hand-typed program runtime literals
```

```
$ python g95-tools/g95_menu_draw_build.py
warning: deprecated since v7, use 'dsb'
        mcr p15, 0, r0, c7, c10, 4
        ^
warning: deprecated since v7, use 'isb'
        mcr p15, 0, r0, c7, c5, 4
        ^
{
  "plugin": "C:/g95\\archive/experiments/menu_draw\\G95LDR.BIN",
  "size": 76032,
  "sha256": "e682c06791f3f0db5337a2eaa8a8bc04f65b309525e0d1446b476d06b0880775",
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
  "state_bytes": 140,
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
  "installer_len": 764,
  "log_len": 78,
  "sync_len": 326,
  "stub_len": 412,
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

```
$ python g95-tools/g95_menu_draw_audit.py
G95P header OK: size=0x12900 crc=0x7b4e17a7 sha=e682c06791f3f0db5337a2eaa8a8bc04f65b309525e0d1446b476d06b0880775
funnel patch OK: b.w -> trampoline
trampoline OK: suppress -> return 1; else replay prologue
swap OK: 60-frame settle, EGL drain, hold cap, draws both buffers
draw OK: box/border/3 rows, look-table entry, font map, text call
text OK: 1-bit glyph rows -> 4x4 32-bit blocks, transparent skip
font OK: 96-byte ASCII map + 47 glyphs, every label char mapped
look table OK: LUT OFF + 24 looks, strings, tables, flags
installer OK: stale-hook restore, look-table init, hooks, log+sync
installer OK: load window armed before the hook, own hook words accepted
LUT stub OK: stock save/restore, flags/mode/729 words, serial sig
key stub OK: 25 items, window scroll, serial, data-driven look
key stub OK: load window skips toggle/open/close while armed
LUT trampolines OK: stub + b.w to the original commit
consumer OK: strips 0x2f from the copy; scratch clear of state
log/path OK: A:\G95DRAW.BIN
budget OK: font+strings+looktab+tables within the plugin window
MENU DRAW STATIC AUDIT PASS
```

```
$ python g95-tools/g95_menu_draw_sim.py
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
load window control: unmasked load press closes the menu (incident)
load window: held Playback masked, menu stays open, next press closes
load window: AF/AE held at load cannot open, next press opens
MENU DRAW SIM PASS
```

```
$ python g95-tools/g95_menu_draw_preflight.py
PREFLIGHT PASS: 68 checks; report C:/g95\research/preflight\menu_draw_24look_2026-12-13.json
```

---

## 6. 新插件

| 项 | 值 |
|---|---|
| 路径 | `archive/experiments/menu_draw/G95LDR.BIN` |
| SHA-256 | `e682c06791f3f0db5337a2eaa8a8bc04f65b309525e0d1446b476d06b0880775` |
| 大小 | 76,032 B（`0x12900`） |
| installer / key stub | 764 B / 412 B（`INST_MAX=0x400`、`STUB_MAX=0x240`） |
| state | `0x847C0D00`，140 B，magic `MNU2` |
| 预检 | `research/preflight/menu_draw_24look_2026-12-13.json`，68 项 PASS |

保留的既有行为：60 帧 settle、drawn gate、hold cap 1200、consumer sanitizer（只改拷贝、不动 `ks`）、
per-look serial、25 项 look 表、1 bit 字库、installer 旧钩子还原（live/still/UI/event）。

---

## 7. 已知缺口

1. **未上机**。本版只过静态/仿真/预检门禁；没有写 SD 卡、没有碰相机、没有刷 flash。
2. **SET 位未实测**（word0 0x20 为推断）。因此它不参与 level 等待：若该位实际常高，加入掩码会让
   `S_ARMED` 永不解除（菜单无响应）。窗口内的 SET 边沿仍被 prev 刷新抑制。若以后实机确认 SET=0x20
   且释放归零，可把 `KEY_MASK0` 扩到 `0x42C`，只需同步 audit/preflight 的两处期望值。
3. **installer 读 `KEY_STATE` 的前提**：payload 上下文能访问 program 低 RAM。已有旁证（同一 installer
   已调用 program 的 FS 函数、读写 `0x847C0D00`），但“在安装器上下文读 `ks`”本身没有单独上机验证过；
   读失败的表现会是加载即 hang，风险等级与现有 installer 调 FS 相同。
4. **首次加载日志仍会被第二次安装覆盖**：当 guard 被清（SET/离开回放）后 payload 重装插件，日志只保留
   最后一次安装的快照。本次修掉了“加载即误关”，没有改变这一日志语义；上机判读时以 `S_SERIAL` 区分
   第几次安装（本修复预期首装 `S_SERIAL=1`、`S_INSTALL=1`、`S_CINST=1`、`S_CLOSE=0`）。
5. 若后续改动 stub 位置，`0xDBE3F057` 会成为“旧钩子字”。audit 已加 `new_bl/new_cons` 期望值，
   逼出显式决策（把旧字也加入接受列表），避免再次出现 stale-hook 类问题。
