# 回放菜单第二次事故：静态定位、诊断增强、触发方式回归（2026-12-13）

构建：`archive/experiments/menu_draw/G95LDR.BIN`
SHA-256 `ba41fe3178da70da24f8c7266ca142e09facd2eb056ad5454c13fc32ad791641`，
76,032 B（`0x12900`）。installer 782 B / key stub 380 B / close reporter 156 B /
swap 202 B / draw 430 B。预检 `research/preflight/menu_draw_24look_2026-12-13b.json`，
**108 项 PASS**。

> **未上机**。相机、SD 卡、flash 均未触碰；只跑离线构建与六道门禁。

---

## 0. 结论摘要

- **A（(a)/(b)/(c)）**：现有日志能**证明 (c)**——菜单位在任何一帧绘制之前就被清掉；
  进一步从 `S_DIRTY=0` 与 `S_FLAGS=0` 能唯一重建出关闭路径：
  **先由 word0 `0x20` 上升沿走 SET 分支关闭（DIRTY 清零、FLAGS 3→2），
  随后一次 Playback 上升沿把 bit1 翻转（FLAGS 2→0，没有第二次 close）**。
  这与"加载那次 Playback 被当成新上升沿"（第一次事故的解释）不是同一条链。
  (a) 在**接线/行为层面**被排除（同 funnel、同 settle 的 `a59342ca` 实机画了 5 帧，
  说明回放里 funnel 至少被调用 65 次）；但"这一次测试里 swap 入口到底进了几次"
  旧日志读不出来。(b) 与 (c) 旧日志无法分离，因为 installer 每次重装都会把
  `S_SETTLE` 清零后再写日志。本版新增的 `S_SWAPS` / `S_PRESETTLE` / close 快照
  就是为下一次上机分开这三者。
- **B**：新增 swap 入口计数（独立字段、不随重装清零）、settle 重装前快照、
  close 时刻六字段快照 + 关闭原因 + 日志种类；close 当刻写一次日志；
  诊断区扩到 `0xC0`，并与 `GUARD`/`SCRATCH`/`LOOKTAB`/`STOCK` 逐项断言不重叠。
- **C**：首装只置 bit1（`S_FLAGS=2`），菜单位留给 AF/AE 上升沿（唯一实机验证过的路径）；
  自动开菜单改成 `G95_MENU_AUTO_OPEN=1` 构建开关，**默认关**；armed 窗口保留。

---

## 1. prior-art

| 项 | 内容 |
|---|---|
| library | `frxncyyy/nova`（本仓库 `third_party/repos/nova`） |
| file / func ① | `developer/src/fw.c` / `key_after()`：全局 `wait_release`、`prev_raw`（行 190）；菜单打开分支 213-224；`wait_release` 分支 219；打开动作置 `wait_release=1` 并刷新 `prev_raw`（230、234） |
| what ① | 固件 key scan 之后处理按键；打开/加载瞬间按着的键不能当成“新按下”；等物理松开（raw==0）才恢复正常判定 |
| g95_counter ① | key-scan 只读钩子 `0x83F78EF6` → `0x840F0C02`，`ks=0x06258348`；**禁止在 key-scan 内改 `ks`**（半按死机红线）。对应物：`S_PREV_AF/S_PREV_PLAY` + `S_ARMED` 窗口（本版保留） |
| same ① | 同一类时序：加载/打开瞬间的按键不能形成新边沿；都在恢复判定前刷新 prev |
| differ ① | NOVA 直接改 `ks` 且键位集中；G95 不能改 `ks`，键位分散在 word0（AF/AE `0x400`、上 `0x4`、下 `0x8`）与 word3（Playback `0x20`），且不吞键 |
| verify ① | sim：加载窗口负控/正式/挂 AF-AE 三场景；preflight：`KEY_STATE` 由 `program.bin` 字面量池 `0x04270FB4+0x54`、唯一字面量 `0x06258348` 及其 pc-load 反查 |
| file / func ② | `developer/src/disp.c` / `disp.c:57-89` swap trampoline（被抑制返回 1 并写回 idxp）、`166-181` 释放路径先 `eglWaitClient` 排空 |
| what ② | 回放 UI 的所有交换经唯一 funnel；冻结时先排空 GPU，首帧未就绪不放行 |
| g95_counter ② | `0x848DE420` 原字 `0x3A14B570`，续 `0x848DE424`；插件 `b.w tramp` → `bl swap`；60 帧 settle 后冻结、`eglWaitClient`、双缓冲直绘 |
| same ② | 同一个 funnel 即显示路径；冻结前必须排空 GPU；抑制时返回 1 |
| differ ② | G95 增加了 60 帧 settle（NOVA 没有），G95 无 34 ms 整帧交还 |
| verify ② | 前次实机 `menu_draw_hw_2026-12-12.json`（同一 funnel 画出菜单）、本次 swap 入口计数与 settle 顺序由 audit/preflight 对机器码断言 |
| file / func ③ | `menu.c:459-563,571-593`：方向键移动/改值、SET 确认、半按快门关菜单；AF/AE 只作打开/详情，不逐项循环 |
| what ③ | 菜单导航使用相机正常逻辑，不用单个键循环选项 |
| g95_counter ③ | 菜单内 d-pad/SET；AF/AE 只开门（本版保持）；consumer `0x8415114E` 只改交给原厂 UI 的拷贝（清 `0x2F`），不改 `ks` |
| same ③ | 开门键与导航键分离；关闭有明确动作（SET / 退出回放） |
| differ ③ | G95 回放里还有原厂事件消费者，必须做拷贝清洗；G95 用 AF/AE 开门而不是 NOVA 的 MENU/Fn2 |
| verify ③ | 实机 `menu_text_lut_hw_2026-12-12.json`：AF/AE 开门、高亮移动；sim：25 项 Up/Down/SET/窗口滚动 |
| file / func ④ | NOVA 无“关闭时写诊断日志”的对应物（`fw.c` 的崩溃环 `NOVA.RUN` 是启动标记，不是状态快照）。**no prior art**；G95 的 installer 日志（`A:\G95DRAW.BIN`，LOWBUF 低地址源）是唯一已验证的写盘模式 |
| verify ④ | 既有实机日志多次成功（`G95DRAW.BIN` 136/140 B 均可解码）；本版 close 日志复用同一 `build_log` 与同一低地址缓冲 |

---

## 2. A 部分：代码级论证

### 2.1 钩子链路是“无条件”的

installer 在 `0x848DE420` 写 `b.w 0x847D0980`（`new_fb=0xbaaef6f2`，本次日志
`S_FSITE=0xbaaef6f2`、`S_FINST=1` 也证明站点字是我们的）。`b.w` 是绝对分支，
funnel 每次执行都进 trampoline；trampoline 第一件事是 `push {r0-r3,r12,lr}` 后
`bl 0x847D09C0`（swap）。swap 入口没有条件分支、没有 magic 检查，所以：

> **funnel 执行 ≡ swap 钩子入口执行**（只差 trampoline 的固定 3 条指令）。

### 2.2 回放场景下 funnel 会被调用：已有实机证据

2026-12-12 的 `menu_text_lut_hw_2026-12-12.json`（构建 `a59342ca…`）与本版使用
**同一个 funnel 站点、同一段 60 帧 settle、同一个 swap stub**，实机日志
`draws=5`。swap 只有在 `S_SETTLE>=60` 之后才可能 `S_DRAWS++`，所以那次回放里
funnel 至少被执行 65 次。**因此 (a) 作为“这个钩子在回放里根本不会被调用”被排除**；
剩下的只是“某一次测试里恰好 0 次”，旧日志无法测量。

### 2.3 用 e682c067 的日志能唯一重建出什么

关键点：installer **每次重装都清零 `S_SETTLE` 和 `S_DRAWN`**，但**不清零**
`S_DRAWS`、`S_DIRTY`、`S_OPEN`、`S_CLOSE`；日志只在 installer 末尾写一次，所以
140 B 是**第二次安装结束时的快照**（`S_SERIAL=2` 证明装了两次）。

| 关闭分支（代码） | 结果 |
|---|---|
| Playback 上升沿、bit1=1 → 翻转后 bit1=0、bit0=1 | 清 bit0、`CLOSE++`、清 guard；**不动 DIRTY** → `FLAGS=0, DIRTY=1` |
| SET（word0 `0x20`）上升沿、bit0=1 | 清 bit0、`CLOSE++`、**清 DIRTY**、清 guard → `FLAGS=2, DIRTY=0` |
| swap hold cap | 需先 `DRAWN>0` 且 1200 帧；本次 `DRAWS=0`，不可能 |

日志是 `CLOSE=1, FLAGS=0, DIRTY=0, DRAWS=0, OPEN=0`：

- `DIRTY=0` 排除 Playback 分支（它保留 DIRTY=1）；
- 单次 SET 分支留下 `FLAGS=2`，与 `FLAGS=0` 不符；
- 但 SET 分支之后再来一次 **Playback 上升沿**：`eor bit1` 把 2→0，bit0 已为 0，
  不再 close → `FLAGS=0, DIRTY=0, CLOSE=1`，与日志逐字段一致。

**结论**：本次菜单是被 word0 `0x20` 的上升沿按 SET 分支关掉的（在自动开菜单把
bit0 预置为 1 之后），随后一次 Playback 把 bit1 翻回 0。也就是说 **（c）成立**：
菜单位在第一次绘制之前就被清掉；swap 之后即使再被调用也只会走 `swap_no`。

**但 (b) 与 (c) 的先后关系旧日志分不开**：`S_SETTLE` 在第二次安装时被清零后才写入
日志，看不出 close 时 settle 是否已到 60；`S_DRAWS=0` 只说明第二次安装前没有任何
一次通过全部绘制门。`S_SWAPS`（累计、不随重装清零）、`S_PRESETTLE`（重装前 settle）、
close 快照（`S_CSETTLE/S_DRAWN/S_DIRTY/S_FLAGS`）就是用来分开这两者的。

### 2.4 为什么自动开菜单必然输在这条路径上

自动开菜单在首装把 `S_FLAGS=3`，bit0=1，`S_DIRTY=1`。此后只要 word0 `0x20` 出现
一次上升沿，`dpad:` 门（`tst r1,#1`）是开的，SET 分支就会关闭菜单并清 DIRTY。
word0 `0x20` 在本项目里只是**推断的 SET**（`g95-key-bits.md`："按位序推断；ring 满
20 没记到"），实机没有单独验证过它在回放里的行为；本次日志证明它在用户没有按 SET
的情况下也上升过（可能是回放初始化状态位，也可能是 Playback 键在 word0 的副作用）。
新的 `S_CW0` 快照会在下一次上机直接给出这个字。

改成“首装只置 bit1”后，AF/AE 之前 bit0 恒 0，SET 分支被 `dpad:` 门整体关掉，
这条误关路径不再可能；菜单仍由实机验证过的 AF/AE 上升沿打开。

---

## 3. 改动文件与逐项说明

### 3.1 `g95-tools/g95_menu_draw_build.py`

1. **布局**（行 80-83）：`DRAW_OFF 0xA80→0xAA0`（给 swap 入口计数腾空间），
   新增 `CLOSE_OFF=0xC80`、`CLOSE_MAX=0x280`；`CLOSE_VA=PLUGIN_LOAD+0x0C80`。
   `blob` 写入、布局链断言、docstring 同步。
2. **状态区**（行 279-345）：`STATE_BYTES 0x8C→0xC0`；新增
   `S_SWAPS 0x8C`、`S_PRESETTLE 0x90`、`S_CW0 0x94`、`S_CW3 0x98`、
   `S_CSETTLE 0x9C`、`S_CFLAGS 0xA0`、`S_CARMED 0xA4`、`S_CDRAWN 0xA8`、
   `S_CDIRTY 0xAC`、`S_CREASON 0xB0`、`S_LOGKIND 0xB4`、`S_CLOSELOG 0xB8`、
   `S_RELARM 0xBC`。`main()` 增 `S_RELARM+4<=STATE_BYTES`；
   `STATE_VA+0xC0=0x847C0DC0 < GUARD 0x847C0E00`，离 `SCRATCH/LOOKTAB/STOCK`
   更远，三处不重叠断言全部保留。
3. **自动开菜单开关**（行 287、1056）：`AUTO_OPEN = os.environ.get("G95_MENU_AUTO_OPEN","0")=="1"`；
   首装 `S_FLAGS = 3 if AUTO_OPEN else 2`。默认关；打开才恢复旧行为。
4. **swap**（行 741-743、794）：入口在 settle 判定**之前** `S_SWAPS++`（独立字段，
   installer 不清零）；hold cap 释放时写 `S_CREASON=3`（不在 swap/EGL 热路径写 FS）。
5. **key stub**（行 394-396、417、496）：armed 释放时把 `S_SWAPS` 存进 `S_RELARM`；
   两个关闭点改为 `movs r0,#1/#2` + `bl CLOSE_VA`（原地的 FLAGS/DIRTY/CLOSE/guard
   操作全部移进 close reporter）。`ks` 仍然一个字节都不写。
6. **close reporter**（行 526-590，新函数）：`push {r4-r7,lr}`；先按
   `S_PREV_AF→S_CW0`、`S_W3→S_CW3`、`S_SETTLE→S_CSETTLE`、`S_FLAGS→S_CFLAGS`、
   `S_ARMED→S_CARMED`、`S_DRAWN→S_CDRAWN`、`S_DIRTY→S_CDIRTY` 快照，写
   `S_CREASON`；然后清 bit0、`CLOSE++`（reason 2 再清 DIRTY）、写
   `S_LOGKIND=2`/`S_CLOSELOG=1`；**先把状态拷到 `LOWBUF`（0x0639A140）再清 guard**
   （清 guard 会触发 payload 重装，重装会重置 SETTLE/ARMED，不能让它和快照拷贝赛跑）；
   最后 `bl LOG` 写 `A:\G95DRAW.BIN`。快照源是 stub 在每次扫描顶部写入的
   `S_PREV_AF/S_W3`（即本次 word0/word3），不需要寄存器契约。
7. **installer**（行 1079、1166-1170）：重装前把旧 `S_SETTLE` 存 `S_PRESETTLE` 再清零；
   日志前检查 `S_CLOSELOG`，为 1 时**跳过安装日志**（保住卡上的关闭时刻日志），
   仍执行 SYNC；安装日志写 `S_LOGKIND=1`。state 清零字数 0x2F（47 字），
   `copy_state` 0x30 字/0xC0 B。

### 3.2 `g95-tools/g95_menu_draw_audit.py`

- 布局断言更新为 0xC0，并逐项检查新字段偏移、`S_RELARM+4<=STATE_BYTES`、
  与 guard/scratch/looktab/stock 不重叠。
- 新增：首装 `movs r0,#2`（或开关打开时 `#3`，与 report 的 `auto_open` 一致）；
  `S_PRESETTLE` 读取早于 `S_SETTLE` 清零；`S_CLOSELOG` 读取早于 `bl LOG` 且早于
  SYNC；installer 写 `S_LOGKIND=1`；swap 的 `#0x8c` 存储早于 `#0x78` 比较；hold cap
  reason 3；close reporter 的全部快照 ld/st、`bic` 晚于 `S_CFLAGS` 存储、COPY
  早于 guard 清、guard 清早于 `bl LOG`、外部 BL 恰为 `LOG_VA`；key stub 两个
  `bl CLOSE_VA`、reason 1/2、`S_RELARM` 存储早于 `S_ARMED` 清零。
- **仅有的三处既有期望值调整**（均为布局推导，已注释）：
  installer 清零字数 `#0x22→#0x2f`（0xC0/4-1=47）、`copy_state` 字数
  `#0x23→#0x30`、state 字节数 `#0x8c→#0xc0`。其余既有断言一条未删、未弱化。

### 3.3 `g95-tools/g95_menu_draw_sim.py`

- `make_uc` 首装状态改为 `S_FLAGS=2`（新默认），并把 `LOG_VA` 覆盖成 `bx lr` +
  code hook，记录 `(r0,r1,r2)`，验证 close 日志参数与源缓冲。
- SET 关闭用例新增：`S_CREASON=2`、`S_CFLAGS=3`、`S_CDIRTY=1/ DIRTY=0`、
  `S_CW0=0x20`、`S_CW3=0`、`S_CSETTLE` 等于关闭前 settle、`S_LOGKIND=2`、
  `S_CLOSELOG=1`、`LOG_CALLS==[(LOWBUF,192,PATH_VA)]`、LOWBUF 拷贝与 STATE 逐字节相等。
- settle 用例新增 `S_SWAPS==60`（60 次后）与 `==61`（第 61 次后），证明计数与
  settle 独立；hold cap 用例断言 `S_CREASON=3`。
- 新用例 `auto_open_off_test`：`S_FLAGS=2` 时 word0 `0x20` 上升沿不关闭任何东西
  （第二次事故的修复）；`incident_set_close_test`：重放 `e682c067` 日志签名
  ——SET 分支关闭（`CLOSE=1, DIRTY=0, FLAGS=2`）后 Playback 翻转 bit1（`FLAGS=0`），
  与日志逐字段吻合，并断言快照字段。
- 加载窗口正式用例新增：Playback 关闭 reason 1、`S_CDIRTY=1` 且 DIRTY 保持 1、
  `S_CFLAGS=1`（toggle 后只剩 bit0）、`S_CW3=0x20`。

### 3.4 `g95-tools/g95_menu_draw_preflight.py`

- 报告改为 `menu_draw_24look_2026-12-13b.json`（保留 2026-12-13 旧报告，
  它是第二次事故 JSON 的引用证据）。
- 新增 40 项检查（68→108）：新状态布局；首装开关与 report `auto_open` 一致；
  `S_PRESETTLE` 顺序；`S_CLOSELOG` 门；清零/拷贝字数；swap 入口计数在 settle
  之前；hold cap reason；close reporter 区域（在 draw 与 text 之间、push 字节
  `f0b5`）、全部快照偏移、快照先于清位、COPY 先于 guard、guard 先于 LOG、
  外部 BL 唯一且为 LOG；LOWBUF<0x10000000 且等于 `0x0639A140`；快照源
  `word0 [r4]→S_PREV_AF→S_CW0`、`word3 [r4,#0xc]→S_W3→S_CW3`（KEY_STATE 与
  0x54 结构仍从 `program.bin` 反查，不是自证）；key stub 两个关闭调用与
  armed-release 快照；sim 新增 7 条输出断言。
- 报告 notes 补充 2026-12-13 诊断字段的来源与默认开关状态。

### 3.5 产物

- `archive/experiments/menu_draw/G95LDR.BIN`（重建）
- `archive/experiments/menu_draw/menu_draw_report.json`（重生成，含 `auto_open: false`、
  `close`/`close_len`）
- `research/preflight/menu_draw_24look_2026-12-13b.json`（新预检报告）
- `research/reports/menu_draw_diag_report.md`（本文件）

---

## 4. 状态/诊断区新旧偏移对照（`STATE_VA=0x847C0D00`）

| 偏移 | 字段 | 旧 0x8C | 新 0xC0 | 说明 |
|---|---|---|---|---|
| 0x00 | S_MAGIC | ✓ | ✓ | 'MNU2' |
| 0x04 | S_OPEN | ✓ | ✓ | AF/AE 开门次数 |
| 0x08 | S_CLOSE | ✓ | ✓ | 关闭次数 |
| 0x0C | S_SEL | ✓ | ✓ | 选中项 0..24 |
| 0x10 | S_DPOS | ✓ | ✓ | d-pad 正计数 |
| 0x14 | S_DNEG | ✓ | ✓ | d-pad 负计数 |
| 0x18 | S_HOLD | ✓ | ✓ | 冻结帧计数（cap 1200） |
| 0x1C | S_FLAGS | ✓ | ✓ | bit0 菜单开、bit1 回放模式 |
| 0x20 | S_W3 | ✓ | ✓ | 本次 word3 镜像 |
| 0x24 | S_SCANS | ✓ | ✓ | 钩子计数 |
| 0x28 | S_LASTDIAL | ✓ | ✓ | 保留 |
| 0x2C | S_SITE | ✓ | ✓ | key 站点原字 |
| 0x30 | S_INSTALL | ✓ | ✓ | key 钩子安装状态 |
| 0x34 | S_HITS | ✓ | ✓ | 每次调用计数 |
| 0x38 | S_SEEN | ✓ | ✓ | 最近 magic |
| 0x3C | S_PREV_AF | ✓ | ✓ | 本次 word0 |
| 0x40 | S_PREV_PLAY | ✓ | ✓ | 上次 word3 |
| 0x44 | S_DIRTY | ✓ | ✓ | 需要重画 |
| 0x48 | S_DRAWS | ✓ | ✓ | 成功抑制+绘制帧数（累计） |
| 0x4C | S_S | ✓ | ✓ | surface 记录 |
| 0x50 | S_FRONT | ✓ | ✓ | 保留 |
| 0x54 | S_SURF | ✓ | ✓ | 最近 surface |
| 0x58 | S_FSITE | ✓ | ✓ | funnel 站点字 |
| 0x5C | S_FINST | ✓ | ✓ | funnel 安装状态 |
| 0x60 | S_LOOKPTR | ✓ | ✓ | 当前 look 表 |
| 0x64 | S_LUTINST | ✓ | ✓ | live/still 钩子 |
| 0x68 | S_LUTSAVED | ✓ | ✓ | stock 段已备份 |
| 0x6C | S_LOOKFLAGS | ✓ | ✓ | 当前 flags |
| 0x70 | S_CSITE | ✓ | ✓ | consumer 站点字 |
| 0x74 | S_CINST | ✓ | ✓ | consumer 安装状态 |
| 0x78 | S_SETTLE | ✓ | ✓ | 60 帧放行计数（每次重装清零） |
| 0x7C | S_DRAWN | ✓ | ✓ | drawn gate（每次重装清零） |
| 0x80 | S_SERIAL | ✓ | ✓ | LUT 签名 serial |
| 0x84 | S_WIN | ✓ | ✓ | 窗口首行 |
| 0x88 | S_ARMED | ✓ | ✓ | 加载屏蔽窗口 |
| **0x8C** | **S_SWAPS** | — | **新** | swap 入口累计（重装不清零） |
| **0x90** | **S_PRESETTLE** | — | **新** | 重装前 settle 值 |
| **0x94** | **S_CW0** | — | **新** | close 时 word0 |
| **0x98** | **S_CW3** | — | **新** | close 时 word3 |
| **0x9C** | **S_CSETTLE** | — | **新** | close 时 settle |
| **0xA0** | **S_CFLAGS** | — | **新** | close 时 flags（清位前） |
| **0xA4** | **S_CARMED** | — | **新** | close 时 armed |
| **0xA8** | **S_CDRAWN** | — | **新** | close 时 drawn |
| **0xAC** | **S_CDIRTY** | — | **新** | close 时 dirty |
| **0xB0** | **S_CREASON** | — | **新** | 1=退出回放 2=SET 3=hold cap |
| **0xB4** | **S_LOGKIND** | — | **新** | 1=安装日志 2=关闭日志 |
| **0xB8** | **S_CLOSELOG** | — | **新** | 1=卡上已有 close 日志 |
| **0xBC** | **S_RELARM** | — | **新** | armed 释放时的 S_SWAPS |
| — | STATE_BYTES | 0x8C | **0xC0** | 192 B；日志 140→192 B |

`0x847C0DC0 < GUARD 0x847C0E00`（余 64 B）；`SCRATCH=0x847D11C0`、
`LOOKTAB_VA=0x847D1240`、`STOCK_BUF=0x847E8000` 均不重叠（builder/audit/preflight
三处断言）。

---

## 5. 日志判读与建议的上机步骤

- `S_LOGKIND=2` 表示这是**关闭时刻**快照；`S_CLOSELOG=1` 时后续安装不再覆盖它。
- 建议步骤（由协调方决定）：拔电池 10 s → 开机 → 按一次 **Playback**（加载）→
  等 1–2 s → 按 **AF/AE**（开门）→ 等 1–2 s 看菜单 → 按 **下/上** → 按 **SET**
  （或再按 Playback 退出回放）→ 断电取卡。**必须有一次关闭动作**，卡上才会出现
  close 日志；若只开机不关菜单，卡上只有首装瞬间的安装日志（那时 `S_SWAPS` 还是 0，
  读不出后续行为）。
- 判读：
  - `S_SWAPS=0` 且 `S_CSETTLE=0` → 回放里 funnel 一次都没进（a 成立）；
  - `0<S_SWAPS<60`、`S_CSETTLE<60` → swap 进了但 settle 没走完就被关闭（b）；
  - `S_SWAPS>=60`、`S_CDRAWN=0` → settle 到了但没画（查 `S_CFLAGS` bit0、
    `S_CDIRTY`、surface 有效性；本版新增 `S_CR*` 无 surface 坏计数，若需要再加）；
  - `S_CDRAWN=1` → 本版菜单已画出，问题闭环。

---

## 6. 六条验收命令完整输出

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
  "sha256": "ba41fe3178da70da24f8c7266ca142e09facd2eb056ad5454c13fc32ad791641",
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
  "draw": "0x847d0aa0",
  "text": "0x847d0f00",
  "looktab": "0x847d1240",
  "strings": "0x847d1400",
  "font_map": "0x847d1520",
  "glyphs": "0x847d1580",
  "close": "0x847d0c80",
  "close_len": 156,
  "auto_open": false,
  "stub": "0x847d06c0",
  "key_state": "0x6258348",
  "state_va": "0x847c0d00",
  "state_magic": "0x324e554d",
  "state_bytes": 192,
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
  "installer_len": 782,
  "log_len": 78,
  "sync_len": 326,
  "stub_len": 380,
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
G95P header OK: size=0x12900 crc=0x053f67eb sha=ba41fe3178da70da24f8c7266ca142e09facd2eb056ad5454c13fc32ad791641
funnel patch OK: b.w -> trampoline
trampoline OK: suppress -> return 1; else replay prologue
swap OK: 60-frame settle, EGL drain, hold cap, draws both buffers
draw OK: box/border/3 rows, look-table entry, font map, text call
text OK: 1-bit glyph rows -> 4x4 32-bit blocks, transparent skip
font OK: 96-byte ASCII map + 47 glyphs, every label char mapped
look table OK: LUT OFF + 24 looks, strings, tables, flags
installer OK: stale-hook restore, look-table init, hooks, log+sync
installer OK: load window armed before the hook, own hook words accepted
installer OK: presettle kept, close log not overwritten
swap OK: S_SWAPS entry counter before settle, hold cap reason 3
close OK: keys/settle/flags snapshot, guard clear, log kind 2
LUT stub OK: stock save/restore, flags/mode/729 words, serial sig
key stub OK: 25 items, window scroll, serial, data-driven look
key stub OK: load window skips toggle/open/close while armed
key stub OK: two close call sites (reasons 1/2), armed-release snapshot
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
close log: SET close snapshots keys/settle/flags and writes once
settle: 60 passes, no EGL; 61st suppresses and waits
swap counter: entry count advances independently of settle
swap: frozen, both buffers hold 3 rows of font-rendered strings
swap: scrolled window shows items 3..5 with item 5 highlighted
swap hold: eglWaitClient each frame; cap releases the swap
swap hold: cap records reason 3
swap: menu closed returns 0
trampoline: closed path replays prologue and returns
LUT stub: flags=7, mode=7, 729 words copied, serial signature 0x4C123456/0x4C335800
LUT stub: Acros uses flags=5, its table, and a new signature serial
LUT stub: NULL pointer restores the saved stock section
consumer: menu open strips 0x2f from the copy, state/serial untouched
consumer: menu closed passes the original state pointer
load window control: unmasked load press closes the menu (incident)
load window: held Playback masked, menu stays open, next press closes
close log: Playback close keeps DIRTY, records reason 1
load window: AF/AE held at load cannot open, next press opens
auto-open off: stray SET at load cannot close
incident replay: SET-close signature CLOSE=1 DIRTY=0
MENU DRAW SIM PASS
```

```
$ python g95-tools/g95_menu_draw_preflight.py
PREFLIGHT PASS: 108 checks; report C:/g95\research/preflight\menu_draw_24look_2026-12-13b.json
```

---

## 7. 新插件

| 项 | 值 |
|---|---|
| 路径 | `archive/experiments/menu_draw/G95LDR.BIN` |
| SHA-256 | `ba41fe3178da70da24f8c7266ca142e09facd2eb056ad5454c13fc32ad791641` |
| 大小 | 76,032 B（`0x12900`，与上版同大小） |
| state | `0x847C0D00`，192 B，magic `MNU2` |
| close reporter | `0x847D0C80`，156 B |
| 预检 | `research/preflight/menu_draw_24look_2026-12-13b.json`，108 项 PASS |
| 默认开关 | `auto_open=false`（`G95_MENU_AUTO_OPEN=1` 才恢复旧行为） |

保留的既有行为：60 帧 settle、drawn gate、hold cap 1200、consumer sanitizer
（只改交给原厂 UI 的拷贝、不改 `ks`）、per-look serial、25 项 look 表、1 bit 字库、
installer 旧钩子还原与自钩子字识别、armed 加载窗口。

---

## 8. 已知缺口

1. **未上机**。没有写 SD 卡、没有碰相机、没有刷 flash；相机/flash 状态与事故时一致。
2. **close 日志从 key-scan 上下文写盘**：这是本任务明确要求的行为。同一 `build_log`
   已在 installer 上下文多次实机成功，源缓冲仍是 `LOWBUF`（<0x10000000）；但
   key-scan 里同步做 FS I/O 会短暂延迟按键。关闭是单次事件，风险可控；若实机
   出现卡顿/异常，下一版改为"close 只置位、由 swap/installer 延后写"。
3. **`S_CLOSELOG` 会抑制同一会话后续的安装日志**：这是为了保住关闭时刻快照的
   有意的取舍；下一次上电 state 清零后恢复安装日志。
4. **word0 `0x20` 的物理含义未实机确认**（推断为 SET）。本次日志证明它在用户未按
   SET 时也上升过；新的 `S_CW0` 会在下一次上机给出准确位图。
5. **SET 位仍不在 armed 释放掩码里**（`KEY_MASK0=0x40C`）。若该位实际常高，加入
   会让窗口永不解除；本版只按实测位做 level 等待，边沿仍由 armed 期间刷新 prev 抑制。
6. **`S_CR*` 没有 surface 无效计数**：若下一次日志出现 `S_CSETTLE>=60`、
   `S_CDRAWN=0`，需要再加 "surface 校验失败" 计数才能定位；本期未加是预算内取舍，
   已在报告里标明。
7. **自动开菜单路径仍未实机验证**（`G95_MENU_AUTO_OPEN=1` 只作为回退开关保留）。
