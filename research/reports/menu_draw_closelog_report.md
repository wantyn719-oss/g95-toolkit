# 关闭日志移出 key-scan：close 只写 RAM，installer 落盘（2026-12-13）

构建：`archive/experiments/menu_draw/G95LDR.BIN`，SHA-256
`fde240d90c78c3d5eac4de6d15d01fe6ac7bf42d7e1d920f8f2a2edbead22997`，
76,032 B（`0x12900`）。installer 826 B / close reporter **108 B** / key stub 380 B /
swap 202 B / draw 430 B。状态区 `0x847C0D00`，**196 B**（`0xC4`），tail magic `MND1`。
预检报告 `research/preflight/menu_draw_24look_2026-12-13c.json`：
**127 项检查，127 个不同名字**。

> **未上机**。相机、SD 卡、flash 均未触碰；本文件只记录离线构建与六道门禁。

---

## 0. 结论摘要

1. **close reporter 现在是一条 `bl` 都没有的叶子函数**：只写 `STATE_VA` 和 load guard。
   删掉了 `bl LOG`（FS parse/open/write/close/flush）、LOWBUF 的 48 字拷贝循环、
   以及为调用 LOG 而保留的 `r5/r6/r7` 约定。函数 156 B → 108 B。
2. **installer 是唯一写盘者**：它本来就在 postboot1 UI 上下文做 FS。日志照旧在
   installer 尾部、`copy_state` 之后写一次；新增的只是 `S_LOGKIND` 选择
   （`S_CLOSELOG` 为 1 → 2，否则 1）。原来的"发现 `S_CLOSELOG` 就跳过日志"
   的 `cbnz` 门**删除**，日志现在无条件写。
3. **快照跨重装保留**：状态体清零循环只清 `0x04..S_SWAPS-1`（34 字，`movs r1,#0x22`）；
   诊断尾部 `S_SWAPS..S_DMAGIC-1`（13 字）由**自己的 magic**（`S_DMAGIC='MND1'`）
   守护，重装不动。只有当这块不是我们的（开机后 RAM 里是 program 映像字节）才清零，
   避免残留字节冒充 close 快照。
4. **guard clear 仍是 close 的最后一条存储**：快照写完才放行 payload 重装，
   所以 installer 不可能在半写状态被启动（audit/preflight 都断言这一点）。
5. **预检不再自证**：禁用的 FS/LOG/SYNC 目标集合先从**镜像里 LOG 函数体自己的
   `bl`** 读出（`FS_PARSE/OPEN/WRITE/CLOSE/FLUSH`），再用它扫 close 区段和
   key-scan 上下文的另外两段（stub、swap）：BL 目标、`movw/movt` **配对**、
   立即数、pc 相对文字池、区段内 4 字节字。负控：把 `bl LOG` 或一对
   `movw/movt` 种到 close 里的真实指令边界上，扫描器立刻报出来。

---

## 1. prior-art

| 项 | 内容 |
|---|---|
| library | `frxncyyy/nova`（本仓库 `third_party/repos/nova`） |
| file / func ① | `developer/src/fw.c` / `key_tramp` + `key_after()`：key-scan 里只更新按键状态、置 `wait_release`、推小事件；配置/LUT/菜单等重活在任务上下文做 |
| what ① | key-scan 是热路径且跑在扫描任务里，任何同步 FS/UI 都不能放进去；需要落盘的东西要么排队、要么交给已有 FS 的任务 |
| g95_counter ① | key-scan 只读钩子 `0x83F78EF6` → stub（先调原扫描）；close 分支只写 `STATE_VA` + 一条 guard 清零；写盘留给 installer（postboot1 UI 循环，`0x847C0800` payload 每次 UI 迭代调用） |
| same ① | 同一约束：key-scan 内不做 FS；重活延后到任务上下文；按键状态不在这里改（`ks` 一个字节都不写） |
| differ ① | NOVA 用队列把事件推给任务；G95 这里没有可用队列，改成"RAM 标记 + 清 guard ⇒ 下一轮 UI 重装 ⇒ installer 落盘"，是项目已有的 loader 机制（`68eb2f0a…` 底座） |
| verify ① | 事故 `research/evidence/incident_2026-12-10_engine_from_keyloop_hang.json`：消息循环上下文同步 FS 导致挂死（4–5 分钟无进展，拔电池恢复）。本版：audit `close OK: RAM-only snapshot, no FS/cache call, guard clear last`；sim `close log: SET close snapshots keys/settle/flags in RAM only` + `installer: close snapshot logged from the UI context, kind 2`；preflight `close_no_branch_link` / `close_no_fs_target` / `keyscan_context_no_fs_target` |
| file / func ② | `developer/src/disp.c:166-181`：显示路径释放前先 `eglWaitClient` 排空，重活不在 swap 里做 |
| what ② | 热路径只做最小状态变更；I/O 与绘制决策留在能阻塞的地方 |
| g95_counter ② | swap 入口只 `S_SWAPS++`；hold cap 释放时只写 `S_CREASON=3`（不写盘、不清 guard）——同一条"热路径不碰 FS"原则 |
| same ② | 热路径（swap/EGL）不写盘；诊断只写 RAM |
| differ ② | G95 的 close 额外清 guard 触发重装；NOVA 没有这个机制 |
| verify ② | sim `swap hold: cap records reason 3`；audit/preflight 按实际反汇编断言 stub 与 swap 里没有任何 FS/LOG/SYNC 目标（`key-scan context OK: ...`、`keyscan_context_no_fs_target`），preflight `swap_hold_reason` |
| file / func ③ | **no prior art**：NOVA 没有"关闭时写诊断日志"的对应物（`fw.c` 的崩溃环 `NOVA.RUN` 是启动标记，不是状态快照） |
| what ③ | G95 自己的模式：installer 日志（`A:\G95DRAW.BIN`，LOWBUF 低地址源）是唯一实机验证过的写盘路径（136/140 B 均可解码） |
| g95_counter ③ | installer 尾部 `copy_state` + `bl LOG`；日志长度随 `STATE_BYTES`（今 196 B） |
| same ③ | 写盘只发生在 installer；源缓冲 `<0x10000000` |
| differ ③ | 日志内容由"安装快照"扩展为"安装快照 + close 快照"（同一块 RAM，`S_LOGKIND` 区分） |
| verify ③ | sim 新增 4 个 installer 用例；preflight `close_log_source_low`、`installer_close_log_kind`、`installer_tail_magic` |

---

## 2. 改动说明

### 2.1 close helper（`build_close()`，`CLOSE_VA=0x847D0C80`，108 B）

**删掉的指令（上一版 `ba41fe31…` 有、本版没有）**

| 删除项 | 原因 |
|---|---|
| `movw r0, #0x30` / `close_copy:` 48 字拷贝循环（`ldr r1,[r7],#4` / `str r1,[r6],#4` / `subs` / `bne`） | 拷贝改由 installer 的 `copy_state` 做（同一份 state，同一 LOWBUF） |
| `movw r5, #0xa140` / `movt r5, #0x639`（LOWBUF 基址） | close 不再需要 LOWBUF |
| `movw r2, #0x900` / `movt r2, #0x847d`（路径串） | close 不再拼 LOG 参数 |
| `bl #0x847d0440`（`LOG`） | **本任务的核心删除**：LOG 内部是 FS parse/open/write/close/flush |
| `mov r0, r6` / `subs r0, #196` / `movw r1, #196` | 只为 LOG 准备 (src,len,path) |
| `push {r4-r7, lr}` → `push {r4, lr}`、`pop {r4-r7, pc}` → `pop {r4, pc}` | 不再用 r5/r6/r7 |

**保留/新增**

- 7 个快照 `S_CW0/S_CW3/S_CSETTLE/S_CFLAGS/S_CARMED/S_CDRAWN/S_CDIRTY`（**清位前**取值），
  `S_CREASON`；
- `S_FLAGS` 清 bit0、`S_CLOSE++`、reason==2 时清 `S_DIRTY`（语义与上一版一致）；
- `S_LOGKIND=2`、`S_CLOSELOG=1`；
- **最后**一条存储：`GUARD_VA` 清 0（RAM 写，触发下一轮 UI 重装 ⇒ installer 落盘）。

反汇编（`close_len=108`，`108` 字节里 `bl` 计数 = 0）：

```
0x847d0c80  10b5       push     {r4, lr}
0x847d0c82  0446       mov      r4, r0
0x847d0c84  40f60053   movw     r3, #0xd00
0x847d0c88  c8f27c43   movt     r3, #0x847c
0x847d0c8c  d86b       ldr      r0, [r3, #0x3c]
0x847d0c8e  c3f89400   str.w    r0, [r3, #0x94]
0x847d0c92  186a       ldr      r0, [r3, #0x20]
0x847d0c94  c3f89800   str.w    r0, [r3, #0x98]
0x847d0c98  986f       ldr      r0, [r3, #0x78]
0x847d0c9a  c3f89c00   str.w    r0, [r3, #0x9c]
0x847d0c9e  d869       ldr      r0, [r3, #0x1c]
0x847d0ca0  c3f8a000   str.w    r0, [r3, #0xa0]
0x847d0ca4  d3f88800   ldr.w    r0, [r3, #0x88]
0x847d0ca8  c3f8a400   str.w    r0, [r3, #0xa4]
0x847d0cac  d86f       ldr      r0, [r3, #0x7c]
0x847d0cae  c3f8a800   str.w    r0, [r3, #0xa8]
0x847d0cb2  586c       ldr      r0, [r3, #0x44]
0x847d0cb4  c3f8ac00   str.w    r0, [r3, #0xac]
0x847d0cb8  c3f8b040   str.w    r4, [r3, #0xb0]
0x847d0cbc  d869       ldr      r0, [r3, #0x1c]
0x847d0cbe  20f00100   bic      r0, r0, #1
0x847d0cc2  d861       str      r0, [r3, #0x1c]
0x847d0cc4  9868       ldr      r0, [r3, #8]
0x847d0cc6  0130       adds     r0, #1
0x847d0cc8  9860       str      r0, [r3, #8]
0x847d0cca  022c       cmp      r4, #2
0x847d0ccc  01d1       bne      #0x847d0cd2
0x847d0cce  0020       movs     r0, #0
0x847d0cd0  5864       str      r0, [r3, #0x44]
0x847d0cd2  0220       movs     r0, #2
0x847d0cd4  c3f8b400   str.w    r0, [r3, #0xb4]
0x847d0cd8  0120       movs     r0, #1
0x847d0cda  c3f8b800   str.w    r0, [r3, #0xb8]
0x847d0cde  40f60065   movw     r5, #0xe00
0x847d0ce2  c8f27c45   movt     r5, #0x847c
0x847d0ce6  0020       movs     r0, #0
0x847d0ce8  2860       str      r0, [r5]
0x847d0cea  10bd       pop      {r4, pc}
```

### 2.2 installer（`INST_VA`，826 B，上一版 782 B）

1. **体清零只到诊断尾部**：`movs r1, #0x22`（34 字，`0x04..0x8B`）。
2. **尾部自守 magic**（新增）：

```
0x847d00ea  d4f8c000   ldr.w    r0, [r4, #0xc0]     ; S_DMAGIC
0x847d00ee  44f64d61   movw     r1, #0x4e4d
0x847d00f2  c3f24411   movt     r1, #0x3144         ; 'MND1'
0x847d00f6  8842       cmp      r0, r1
0x847d00f8  0bd0       beq      #0x847d0112         ; 是我们的 -> 保留
0x847d00fa  c4f8c010   str.w    r1, [r4, #0xc0]
0x847d00fe  40f68c55   movw     r5, #0xd8c          ; STATE_VA + S_SWAPS
0x847d0102  c8f27c45   movt     r5, #0x847c
0x847d0106  0020       movs     r0, #0
0x847d0108  0d21       movs     r1, #0xd            ; 13 字 = 0x8C..0xBF
0x847d010a  45f8040b   str      r0, [r5], #4
0x847d010e  0139       subs     r1, #1
0x847d0110  fbd1       bne      #0x847d010a
0x847d0112  ...
```

3. **日志种类 + 无条件写盘**（`cbnz r0, inst_sync` 已删）：

```
0x847d030c  d4f8b800   ldr.w    r0, [r4, #0xb8]     ; S_CLOSELOG
0x847d0310  0121       movs     r1, #1
0x847d0312  0028       cmp      r0, #0
0x847d0314  00d0       beq      #0x847d0318
0x847d0316  0221       movs     r1, #2              ; 快照在 -> kind 2
0x847d0318  c4f8b410   str.w    r1, [r4, #0xb4]     ; S_LOGKIND
0x847d031c  4af24015   movw     r5, #0xa140         ; LOWBUF
0x847d0320  c0f23965   movt     r5, #0x639
0x847d0324  40f60056   movw     r6, #0xd00          ; STATE_VA
0x847d0328  c8f27c46   movt     r6, #0x847c
0x847d032c  2f46       mov      r7, r5
0x847d032e  40f23100   movw     r0, #0x31           ; 49 字 = 0xC4
0x847d0332  56f8041b   ldr      r1, [r6], #4
0x847d0336  47f8041b   str      r1, [r7], #4
0x847d033a  0138       subs     r0, #1
0x847d033c  f9d1       bne      #0x847d0332
0x847d033e  2846       mov      r0, r5
0x847d0340  40f2c401   movw     r1, #0xc4
0x847d0344  40f60012   movw     r2, #0x900
0x847d0348  c8f27d42   movt     r2, #0x847d
0x847d034c  00f078f8   bl       #0x847d0440         ; LOG (FS)
0x847d0350  00f0d6f8   bl       #0x847d0500         ; SYNC
```

### 2.3 状态区

`STATE_BYTES 0xC0 → 0xC4`（196 B），新增 `S_DMAGIC=0xC0`；`0x847C0DC4 < GUARD 0x847C0E00`
（余 0x3C）。`SCRATCH/LOOKTAB/STOCK` 不重叠断言全部保留。

---

## 3. 字段保留/清零对照（跨重装）

| 类别 | 字段 | 何时被清 |
|---|---|---|
| **诊断尾部（清零循环永不触碰）** | `S_SWAPS 0x8C`、`S_CW0 0x94`、`S_CW3 0x98`、`S_CSETTLE 0x9C`、`S_CFLAGS 0xA0`、`S_CARMED 0xA4`、`S_CDRAWN 0xA8`、`S_CDIRTY 0xAC`、`S_CREASON 0xB0`、`S_LOGKIND 0xB4`、`S_CLOSELOG 0xB8`、`S_RELARM 0xBC`、`S_DMAGIC 0xC0`（同块的 `S_PRESETTLE 0x90` 见下一行） | 只有 `S_DMAGIC != 'MND1'`（开机后 RAM 不是我们的）时整块清零；**重装永不触碰** |
| **状态体（只在本会话首次装载清零）** | `S_MAGIC..S_ARMED`（`0x00..0x8B`） | 仅当 `S_MAGIC != 'MNU2'`：写 magic，然后 34 字循环清 `0x04..0x8B` |
| **每次装载重置** | `S_PREV_AF/S_PREV_PLAY`（从 live `ks` 重新播种）、`S_ARMED=1`、`S_SERIAL+=1`、`S_PRESETTLE=旧 S_SETTLE`、`S_SETTLE=0`、`S_DRAWN=0`、菜单开着时 `S_DIRTY=1`、`S_LOOKPTR/S_LOOKFLAGS`（按 `S_SEL`）、`S_LOGKIND` | 每次 installer |
| **close 当刻写** | `S_CW0/S_CW3/S_CSETTLE/S_CFLAGS/S_CARMED/S_CDRAWN/S_CDIRTY`、`S_CREASON`、`S_LOGKIND=2`、`S_CLOSELOG=1`、`S_FLAGS` bit0=0、`S_CLOSE++`、reason 2 时 `S_DIRTY=0`、`GUARD_VA=0` | 每次 close |
| **实测累计/用户选择（只有首次装载清）** | `S_OPEN`、`S_CLOSE`、`S_SEL`、`S_DPOS`、`S_DNEG`、`S_HOLD`、`S_DRAWS`、`S_SCANS`、`S_SERIAL`、`S_WIN` | 首次装载（`0x04..0x8B` 循环）；重装不清 |

`S_DMAGIC` 的判读意义：它是"这块诊断数据属于本会话"的凭据。开机后 `0x847C0C00..0x847C0E00`
是 program 映像字节（不是快照），所以首次装载必定把它清零并写上 `MND1`；
此后只要不重新上电，重装都不会清快照。

---

## 4. 反汇编证据：close 区内没有任何 FS 目标

禁用集合 **先由镜像自己校准**（不是拿项目常量自证）：`LOG` 函数体的外部 `bl`
就是 5 个 FS 入口。

```
forbidden: {'0x847d0440'(LOG), '0x847d0500'(SYNC), '0x8424285e'(FS_FLUSH),
            '0x84168268'(FS_OPEN), '0x84168552'(FS_WRITE),
            '0x8416839e'(FS_CLOSE), '0x841ff534'(FS_PARSE)}

close hits: []
log  hits: [('0x847d0450', 'bl', '0x841ff534'),
            ('0x847d0464', 'bl', '0x84168268'),
            ('0x847d047a', 'bl', '0x84168552'),
            ('0x847d0482', 'bl', '0x8416839e'),
            ('0x847d0486', 'bl', '0x8424285e')]
negative control (把 bl LOG 种到 0x847d0c8c 这个真实指令边界):
            [('0x847d0c8c', 'bl', '0x847d0440')]
```

- `close hits: []` 覆盖五类引用：`bl` 目标、`movw/movt` **配对**（按寄存器拼成完整
  32 位地址再比对，所以同页的 `movt #0x847d` 不会误报）、立即数、pc 相对文字池，
  以及区段内任意 4 字节字；另有 `close_no_branch_link` 断言整个 close 区段 `bl` 计数为 0。
- 同一扫描也覆盖 key-scan 上下文另外两段（`key stub`、`swap`，各按真实长度截取）：
  三段全部 `[]`，audit 打印 `key-scan context OK: stub and swap reach no FS/cache/log target`，
  preflight 对应 `keyscan_context_no_fs_target`。
- 负控证明扫描器不是空转（两条）：
  1. 在 close 里种一条 `bl LOG` → `[('0x847d0c8c', 'bl', '0x847d0440')]`；
  2. 种一对 `movw r0,#0x0440` / `movt r0,#0x847d` →
     `[('0x847d0c90', 'movw/movt', '0x847d0440')]`。
- 校准证明禁用集合不是自证：`log hits` 是从**镜像里 LOG 函数体**反汇编出来的 5 个
  FS 目标，与 `g95_addr.py` 的链接换算一致。

---

## 5. 预检

| 项 | 值 |
|---|---|
| 报告 | `research/preflight/menu_draw_24look_2026-12-13c.json` |
| 检查总数 | **127** |
| 不同名字数 | **127**（`check_names_unique` 断言 + `check()` 内部重复名即抛错） |
| 上一版对比 | 13b：108 项 / 89 个不同名字（`close_code` 一个名字登记 20 次）；本版把那 20 条拆成 `close_code_01_prologue … close_code_28_epilogue`，删除 `installer_close_log_gate` / `close_guard_after_copy`，新增 40 个名字 |

本轮新增/替换的关键检查：

- `close_forbidden_set_is_the_fs_writer`：禁用集合来自镜像里 LOG 的 5 个 `bl`。
- `close_no_branch_link`、`close_no_fs_target`：按实际反汇编扫 close 区段。
- `close_guard_is_last`：`pop {r4, pc}` 紧跟 guard 清零之后（快照不会被重装打断）。
- `close_code_01..28`：逐条唯一命名的 close 指令断言。
- `installer_close_log_kind`：`S_CLOSELOG` → `S_LOGKIND` → 无条件 `bl LOG` → `bl SYNC`
  的顺序，且 kind 选择区间内没有 `cbz/cbnz`（日志不会被跳过）。
- `installer_body_clear_stops_at_tail`：体清零 34 字 = `S_SWAPS/4-1`，由布局推导。
- `installer_tail_magic`：`0xC0` 处读/写 tail magic，尾部清零 13 字 = `(S_DMAGIC-S_SWAPS)/4`。
- `sim_installer_plain`、`sim_installer_close`、`sim_installer_tail_keep`、`sim_installer_tail_init`。
- `state_armed_layout` 扩展到 `STATE_BYTES=0xC4` + `S_DMAGIC=0xC0`。

**没有删除或弱化任何既有断言**：
- 既有期望值只按新布局改了 4 个：`movs r1,#0x22`（体清零 34 字）、
  `movw r0,#0x31`（拷贝 49 字）、`movw r1,#0xc4`（日志 196 B）、`STATE_BYTES=0xC4`。
- close 区段的旧期望（"必须有 `bl LOG`"、LOWBUF 拷贝顺序）被**替换**为更强的
  "必须没有 `bl`、必须没有任何 FS 目标、guard 必须是最后一条存储"；这是本任务的
  规格变更，不是放宽检查。
- 净增 19 项：`108 + 19 = 127`（20 条同名 `close_code` → 28 条唯一名 = +8；
  删 1 条 `close_guard_after_copy`；新增 12 条：4 条 close 结构/扫描 + 1 条
  key-scan 上下文扫描 + 2 条 installer 尾部 + 1 条名字唯一性 + 4 条 sim installer 输出）。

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
  "sha256": "fde240d90c78c3d5eac4de6d15d01fe6ac7bf42d7e1d920f8f2a2edbead22997",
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
  "close_len": 108,
  "auto_open": false,
  "stub": "0x847d06c0",
  "key_state": "0x6258348",
  "state_va": "0x847c0d00",
  "state_magic": "0x324e554d",
  "state_bytes": 196,
  "diag_magic": "0x31444e4d",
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
  "installer_len": 826,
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
G95P header OK: size=0x12900 crc=0x50976731 sha=fde240d90c78c3d5eac4de6d15d01fe6ac7bf42d7e1d920f8f2a2edbead22997
funnel patch OK: b.w -> trampoline
trampoline OK: suppress -> return 1; else replay prologue
swap OK: 60-frame settle, EGL drain, hold cap, draws both buffers
draw OK: box/border/3 rows, look-table entry, font map, text call
text OK: 1-bit glyph rows -> 4x4 32-bit blocks, transparent skip
font OK: 96-byte ASCII map + 47 glyphs, every label char mapped
look table OK: LUT OFF + 24 looks, strings, tables, flags
installer OK: stale-hook restore, look-table init, hooks, log+sync
installer OK: load window armed before the hook, own hook words accepted
installer OK: presettle kept, close snapshot logged (kind 2)
swap OK: S_SWAPS entry counter before settle, hold cap reason 3
close OK: RAM-only snapshot, no FS/cache call, guard clear last
key-scan context OK: stub and swap reach no FS/cache/log target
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
close log: SET close snapshots keys/settle/flags in RAM only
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
installer: plain install logs kind 1
installer: close snapshot logged from the UI context, kind 2
installer: body init keeps the diagnostic tail
installer: foreign tail magic is zeroed
MENU DRAW SIM PASS
```

```
$ python g95-tools/g95_menu_draw_preflight.py
PREFLIGHT PASS: 127 checks, 127 distinct names; report C:/g95\research/preflight\menu_draw_24look_2026-12-13c.json
```

---

## 7. 新插件

| 项 | 值 |
|---|---|
| 路径 | `archive/experiments/menu_draw/G95LDR.BIN` |
| SHA-256 | `fde240d90c78c3d5eac4de6d15d01fe6ac7bf42d7e1d920f8f2a2edbead22997` |
| 大小 | 76,032 B（`0x12900`） |
| close reporter | `0x847D0C80`，108 B，叶子（0 个 `bl`） |
| installer | `0x847D0020`，826 B |
| state | `0x847C0D00`，196 B，magic `MNU2`，tail magic `MND1` |
| 日志 | `A:\G95DRAW.BIN`，196 B，`S_LOGKIND` 1/2 |
| 预检 | `research/preflight/menu_draw_24look_2026-12-13c.json`，127 项 / 127 个名字 |

保留的既有行为：60 帧 settle、drawn gate、hold cap 1200、consumer sanitizer
（只改交给原厂 UI 的拷贝、**不改 `ks`**）、armed 加载窗口、per-look serial、
25 项 look 表、1 bit 字库、installer 旧钩子还原与自钩子字识别、
首装只置 bit1（`auto_open=false`）。

---

## 8. 已知缺口

1. **未上机**。没有写 SD 卡、没有碰相机、没有刷 flash；相机/flash 状态与上次事故后一致。
2. **close 之后必然有一次重装**：guard 清零 ⇒ 下一轮 UI 迭代重跑 installer（这是把日志
   挪出 key-scan 的代价/机制）。重装会重置 `S_SETTLE/S_DRAWN` 并重播 `S_ARMED`，
   所以关闭后的第一次 Playback 解码要按"重装后"读（`S_CSETTLE/S_CDRAWN` 保留关闭当刻值）。
3. **`S_LOGKIND=2` 会在同一会话里持续**：`S_CLOSELOG` 保持 1，后续每次重装都以 kind 2
   写最新快照；卡上永远是同一次会话最后一次关闭的状态，不是"第一次关闭"的历史。
4. **`S_DMAGIC` 依赖"开机后这块 RAM 不是我们的"**：`0x847C0D00` 位于 program 映像区
   （bridge 在 `0x847C0000`、payload 到 `0x847C0C00`），上电时是映像字节而非上一次的
   快照，所以首次装载会清零。若某天真出现"热重启保留 RAM"，旧快照会被当成新快照
   记录——目前没有可靠的 boot epoch 计数来区分，列为已知风险。
5. **word0 `0x20` 的物理含义仍未实测**（推断为 SET），本版没有改动。
6. **SET 位仍不在 armed 释放掩码里**（`KEY_MASK0=0x40C`），保持上一版的取舍。
7. **`S_CR*` 仍没有 surface 无效计数**（预算内取舍），上一版已列。
8. **`g95_addr_lint.py` 对 sim/audit/preflight 的剩余 4 处命中是既有的**：
   `g95_menu_draw_sim.py` 的 2 个 unicorn 映射基址（`0x84000000`、`0x84150000`）和
   consumer 续点 `0x84151152`。项目规则要求 builder 过 lint（本版 builder PASS）；
   本轮没有新增命中——新增的两个映射基址已改成 `B.KEYSCAN_SITE/B.EVENT_HOOK/B.UI_HOOK`
   推导。修掉这 4 处是纯清理，超出本任务范围，未动。
9. **`g95_addr_audit.py` 不适用于插件 blob**：它审计 flash UPD（bridge/payload/hook），
   传 `G95LDR.BIN` 会报 `not a UPD image`。本版未改 flash，未运行该审计。
