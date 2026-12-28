# 文字菜单重建报告（menu_text，2026-12-13）

## 0. 结果

| 项 | 值 |
|---|---|
| 新 builder | `g95-tools/g95_menu_text_build.py`（+ `_audit.py` / `_sim.py` / `_preflight.py` / `_egl.py`） |
| 镜像 | `archive/experiments/menu_text/G95LDR.BIN` |
| 大小 | **3,328 B**（0xD00） |
| SHA-256 | `f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f` |
| 起点 | `archive/snapshots/2026-12-13_b748ec5b_menu_playback_verified/`（实机 PASS，未污染） |
| 门禁 | 6 条命令全 PASS（见 §6） |
| 实机 | **未上机**（见 §7） |

## 1. prior-art 记录

| 项 | 内容 |
|---|---|
| 来源项目 | `frxncyyy/nova`（GX80/G85）、`third_party/repos/gx9-nova-menu/port/gx9/hookdraw`（GX9）、S5/Luminol 索引（无对应物） |
| NOVA 文件/函数 | `developer/src/fw.c:245-255`（`key_after`：原扫描在前，自己处理在后）；`fw.c:196,232-241`（长按/短按）；`disp.c:57-89,170-181`（swap trampoline、写回 index、`return 1`、`eglWaitClient` 排空）；`disp.c:251-273`（`disp_own`，冻结后单缓冲绘制） |
| 做什么 | 钩住唯一 swap funnel：菜单打开时不再交换，写回当前 index、排空 GPU、返回成功，然后直接往 scanout 缓冲画 |
| G95 对应物 | funnel `0x048DE41E`（patch `0x848DE420`，原字 `0x3A14B570`，续 `0x848DE424`）；屏幕记录 `S=[0x07F9F810+0x2C]`；按键钩 `0x83F78EF6`（原字 `0xFE84F177`，目标 `0x840F0C02`） |
| 相同/不同 | 相同：funnel 语义（surface, &idx → 1 = 已处理）、原扫描在前、只读 `ks`、冻结后双缓冲直写。不同：G95 没有 plane A/B/C 可见性层、没有 34 ms 交还、没有 `NOVA.RUN` 崩溃环；G95 面板 1024×768/stride 4096/32 bpp，GX80 是 720×480。地址、键值、时序全部在 G95 本机重新验证，未照搬 |
| 本机验证 | `g95_menu_text_egl.py` 从 05_postboot1 的 EGL 导出表反查 name→func；`_audit.py` 对真实固件核对原字/签名/调用者；`_sim.py` 用真实 funnel 续体字节跑“放行/冻结”两条路；`_preflight.py` 输出 `research/preflight/menu_text_2026-12-13.json` |
| no prior art | “最小 5×7 字模 + 3 行固定窗口”在三个库里都没有现成实现（NOVA 是 8 TABS/多页/滚动 + 134 KB 字库）；本版只做 3 行、15 个字模 |

补充（显示文本的 `eglWaitClient` 选择）：NOVA `disp.c` 的抑制路径调 `eglWaitClient`，不是
`eglWaitGL`；G95 导出表里两者相邻但不同（见 §4），这也是历史死机的成因。

## 2. 起点与改动清单

起点 `b748ec5b…` 的 builder 原样复制到新文件，**只增不改**：

| 部分 | 处理 |
|---|---|
| `build_stub()` 按键状态机 | **逐条照抄**，`g95_addr_lint`/审计用“与冻结快照逐指令归一化比较”证明逻辑未漂移 |
| `build_log()` / `build_installer()` 的还原段 / `build_sync()` / ARM cache helper | 照抄；sync 只**多**清一个漏斗页，installer 只**多**打一个漏斗补丁 + 3 个诊断字段 |
| 状态布局 | 0x00–0x40 全部保留原语义；0x44 起追加 `draws/S/front/fsite/finst/eglw/bufb`；`STATE_BYTES` 仍 0x80（日志仍 128 B，老日志含义不变） |
| 新增 | funnel 跳板、swap 体、draw、text 渲染、字模/字符串/指针表 |

镜像布局（插件基址 `0x847D0000`）：

```
0x0020 installer          0x02E0 debug log
0x03A0 cache sync         0x04C0 key stub    (b748ec5b 逻辑)
0x0600 log path           0x0620 ARM cache helper
0x0640 swap trampoline    0x0680 swap body
0x07A0 draw               0x0A20 text renderer
0x0B40 font map+glyphs    0x0C20 row string pointers
0x0C40 strings            size 0x0D00
```

## 3. 保留 / 新增 / 刻意不加

| 保留（来自 b748ec5b，逻辑一行未改） | 新增（本任务唯一实质改动） | 刻意不加（今天五轮里来源不明的东西） |
|---|---|---|
| 按键钩 `0x83F78EF6`：先调原扫描 `0x840F0C02`，再读 `ks` | funnel 补丁 `0x848DE420` → `b.w 0x847D0640`，跳板重放 `push {r4,r5,r6,lr}` + `subs r2,#0x14` 后跳 `0x848DE424` | 60 帧 settle 窗口 |
| 只读 `ks`（`0x06258348`），**绝不写** | 菜单位（`S_FLAGS` bit0）置位时冻结 swap、写回 front index、返回 1 | drawn gate |
| Playback 上升沿切回放标志；AF/AE 第一下开菜单、之后循环 0→1→2→0 | 双缓冲直画 1024×768 / stride 4096 / 32 bpp：暗底 + 白框 + 3 行条 + 选中行高亮 + 白块标记 | armed“等松键”窗口 |
| 离开回放关菜单并清 guard（下次 Playback 重载并写日志） | 三行文字 `LUT OFF` / `VELVIA 50` / `ACROS`，5×7 自建字模（15 字，208 B） | consumer sanitizer（吞键） |
| 日志 `A:\G95MENU.BIN`，128 B 原始状态 | `draws` 计数（每次成功冻结绘帧 +1），追加在 +0x44 | close 时刻写日志 |
| 首次装载 `S_FLAGS=2`（回放模式、菜单关） | 面板布局门：w=1024/h=768/stride=4096/bufA/bufB 非空且对齐，否则原样放行 | 24 look / 滚动窗口 / per-look serial |
| 安装器先还原 live/still/UI/事件旧钩子 | `eglWaitClient 0x8490F872`（导出表反查），**不是** `eglWaitGL` | LUT 钩子/serial（下一步再接） |

“不加”的理由：`a59342ca…`（2026-12-12 实机 PASS）没有这些；settle/armed 是为“自动开菜单”加的，
而自动开菜单从未实机成功。**没有 settle 的替代保护**是：菜单位只在回放里按 AF/AE 后才置位，
安装时写 `S_FLAGS=2`（bit0=0），swap 里第一件事就是 `tst r0,#1 / beq 放行`，因此冻结永远发生在
显示就绪、用户主动开门之后；再加面板布局门，布局不符就完全不画。

## 4. `funnel_site` 线索的结论

昨天日志 `funnel_site = 0xBA4EF6F2`，今天构建写入 `0xBAAEF6F2`，本版写入 `0xB90EF6F2`。三者都是
**我们自己的 `b.w` 补丁字**（写在 `0x848DE420`，被安装器回读记进日志），差别只在跳板位置：

| 日志值 | 解码 | 跳板地址 | 插件内偏移 |
|---|---|---|---|
| `0xBA4EF6F2`（昨天） | `b.w #0x847d08c0` | `0x847D08C0` | +0x8C0 |
| `0xBAAEF6F2`（今天五轮） | `b.w #0x847d0980` | `0x847D0980` | +0x980 |
| `0xB90EF6F2`（本版） | `b.w #0x847d0640` | `0x847D0640` | +0x640 |

结论：**不是两段不同的固件代码**，只是各自镜像里跳板槽位不同；没有需要“对齐”的常量，也不需要手写。
本版跳板地址由 `g95_addr` 派生（`PLUGIN_LOAD+0x640`），补丁字由 keystone 汇编后用 capstone 反解核对。
风险点只有一个：换插件时必须让安装器重写这个字（已实现：原字 `0x3A14B570` 或已是本版 `new_fb` 都重写，
`install=1` 只在原字时报告）。

### 4.1 顺带纠正一处文档错误（未改文档）

`research/map/g95-swap-hook-static.md` §4 写“调 `eglWaitClient`（`0x84911102`）”，但 G95 导出表里
`0x04911102` 是 **eglWaitGL**；`eglWaitClient` 是 **`0x8490F872`**（`prior-art-g85-nova.md` §3.5 写对了）。
本版按导出表取 `0x8490F872`，并在审计/预检里断言“`bl #0x84911102` 不得出现”。该 md 属于禁区，未修改。

导出表（05_postboot1，link `0x04BCB7BC`，33 项 `{name, func}`，空 name 结束）：

```
0x04bcb814  eglWaitClient   name 0x04b5338a  func 0x0490f873 -> 0x0490f872   (使用)
0x04bcb884  eglWaitGL       name 0x04b531b3  func 0x04911103 -> 0x04911102   (禁止)
0x04bcb894  eglSwapBuffers  name 0x04b5335a  func 0x049111ab -> 0x049111aa   (= funnel 的 BL，反证表配对正确)
```

`eglWaitClient` 体：`push {r4,r5,r6,lr}` → `bl 0x0490e4e8(thread_state->client, 0x3000)` → 失败写 error、
成功返回 1（EGLBoolean）；`eglWaitGL` 同形但是另一个入口。

## 5. 内存预算（构建器脚本输出）

`archive/experiments/menu_text/menu_text_report.json` 的 `budget` 段：

| 段 | 偏移 | 已用 | 上限 | 余量 |
|---|---|---|---|---|
| installer | 0x020 | 404 | 704 | 300 |
| log | 0x2E0 | 78 | 192 | 114 |
| sync | 0x3A0 | 222 | 288 | 66 |
| key stub | 0x4C0 | 194 | 320 | 126 |
| ARM helper | 0x620 | 24 | 32 | 8 |
| swap tramp | 0x640 | 32 | 64 | 32 |
| swap | 0x680 | 210 | 288 | 78 |
| draw | 0x7A0 | 556 | 640 | 84 |
| text | 0xA20 | 134 | 288 | 154 |
| font map+glyphs | 0xB40 | 208 | 224 | 16 |
| strings+ptrs | 0xC20 | 36 | 192 | 156 |

字模只有 15 个 5×7 字形（`A C E F I L O R S T U V 5 0` + 空白/备用）+ 96 B ASCII→槽位表 = 208 B；
没有搬 NOVA 的 134 KB 字库，没有 24 look 表。

栈：单函数最大 **21 words（84 B）**（log：`push {r4-r7,lr}` + `sub sp,#0x40`）；
显示链 trampoline→swap→draw→text = **33 words（132 B）**。都远小于 1 KiB。

## 6. 门禁命令完整输出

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
[exit 0]
```

```
$ python g95-tools/g95_addr_lint.py g95-tools/g95_menu_text_build.py
ADDRESS LINT PASS: 1 file(s), no hand-typed program runtime literals
[exit 0]
```

```
$ python g95-tools/g95_menu_text_build.py
{
  "plugin": "C:/g95\\archive/experiments/menu_text\\G95LDR.BIN",
  "size": 3328,
  "sha256": "f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f",
  "keyscan_site": "0x83f78ef6",
  "keyscan_orig": "0xfe84f177",
  "keyscan_target": "0x840f0c02",
  "new_bl": "0xdae3f057",
  "stub": "0x847d04c0",
  "key_state": "0x6258348",
  "state_va": "0x847c0d00",
  "state_magic": "0x554e454d",
  "state_bytes": 128,
  "path": "A:\\G95MENU.BIN\u0000",
  "funnel_site": "0x848de420",
  "funnel_orig": "0x3a14b570",
  "funnel_cont": "0x848de424",
  "new_fb": "0xb90ef6f2",
  "tramp": "0x847d0640",
  "swap": "0x847d0680",
  "draw": "0x847d07a0",
  "text": "0x847d0a20",
  "screen_ctx": "0x7f9f810",
  "egl_wait_client": "0x8490f872",
  "egl_wait_client_source": {
    "export_table": "0x4bcb7bc",
    "name_addr": "0x4b5338a",
    "func_word": "0x490f873"
  },
  "egl_wait_gl_not_used": "0x84911102",
  "labels": [
    "LUT OFF",
    "VELVIA 50",
    "ACROS"
  ],
  "rows": 3,
  "budget": {
    "installer": {
      "used": 404,
      "offset": "0x20",
      "max": 704,
      "free": 300
    },
    "log": {
      "used": 78,
      "offset": "0x2e0",
      "max": 192,
      "free": 114
    },
    "sync": {
      "used": 222,
      "offset": "0x3a0",
      "max": 288,
      "free": 66
    },
    "stub": {
      "used": 194,
      "offset": "0x4c0",
      "max": 320,
      "free": 126
    },
    "helper": {
      "used": 24,
      "offset": "0x620",
      "max": 32,
      "free": 8
    },
    "tramp": {
      "used": 32,
      "offset": "0x640",
      "max": 64,
      "free": 32
    },
    "swap": {
      "used": 210,
      "offset": "0x680",
      "max": 288,
      "free": 78
    },
    "draw": {
      "used": 556,
      "offset": "0x7a0",
      "max": 640,
      "free": 84
    },
    "text": {
      "used": 134,
      "offset": "0xa20",
      "max": 288,
      "free": 154
    },
    "font": {
      "used": 208,
      "offset": "0xb40",
      "max": 224,
      "free": 16
    },
    "strings": {
      "used": 24,
      "offset": "0xc40",
      "max": 192,
      "free": 168
    }
  },
  "installer_len": 404,
  "log_len": 78,
  "sync_len": 222,
  "stub_len": 194,
  "tramp_len": 32,
  "swap_len": 210,
  "draw_len": 556,
  "text_len": 134,
  "font_len": 208,
  "strings_len": 24
}
built C:/g95\archive/experiments/menu_text\G95LDR.BIN
warning: deprecated since v7, use 'dsb'
        mcr p15, 0, r0, c7, c10, 4
        ^
warning: deprecated since v7, use 'isb'
        mcr p15, 0, r0, c7, c5, 4
        ^
[exit 0]
```

```
$ python g95-tools/g95_menu_text_audit.py
G95P header OK: size=0xd00 crc=0xfa00d685 sha=f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f
address model OK: key 0x83F78EF6, funnel 0x848DE420 -> 0x848DE424
firmware OK: original words, unique funnel signature, eglSwapBuffers call, index write-back at [S+0x0E]
EGL OK: eglWaitClient name@0x4b5338a -> 0x490f872 (runtime 0x8490f872); eglWaitGL 0x4911102 not used
hook words OK: bl -> key stub, b.w -> funnel trampoline
key stub OK: logic identical to the b748ec5b snapshot, ks read-only, original scan first, guard cleared on close only
installer OK: key + funnel patched, diagnostics logged, S_FLAGS=2 on first load (menu bit clear)
sync OK: 8 regions cleaned + I-cache/BPIALL helper
log OK: A:\G95MENU.BIN, 0x80 B state, draws appended at +0x44
trampoline OK: original prologue replayed, continues at 0x848DE424
swap OK: menu bit gate, layout gate, two draws, index kept, eglWaitClient drain, draws++
draw OK: 5 rects + 3 bars + marker + text, only bl -> renderer
text OK: 5x7 glyphs, 4x scale, 24 px cell, leaf
data OK: 3 labels ('LUT OFF', 'VELVIA 50', 'ACROS'), 208 B font
safety OK: no FS in hot paths, ks written nowhere, stack max 21 words, display chain 33 words
MENU TEXT STATIC AUDIT PASS
[exit 0]
```

```
$ python g95-tools/g95_menu_text_sim.py
installer: key site bl, funnel b.w, S_FSITE/S_FINST=1, S_EGLW=0x8490f872, S_FLAGS=2 (menu closed)
AF/AE in playback: open=1, sel=0, guard preserved
AF/AE cycles sel 1,2,0,1 (steps=4)
funnel: freeze, index kept, eglWaitClient=1, eglWaitGL=0, draws=1, box/borders/bars/marker pixels OK in both buffers
text: white pixels per row [1296, 1408, 1280], distinct bitmaps, control area empty
second entry: same pixels (idempotent), draws=2, index 0 kept
sel=2: highlight moved to row 2
menu closed: real funnel body runs (eglSwapBuffers=1, idx=0), no drain, draws unchanged
layout gate: width 720 -> pass-through, no draw
surface gate: misaligned S -> pass-through, no draw
playback exit: menu closed, close=1, guard cleared (reload next)
ks writes: none outside the key words the test itself set
write set: 446527 stores, all inside state/scanout/stack/funnel bookkeeping
MENU TEXT STUB+SWAP SIM PASS
[exit 0]
```

```
$ python g95-tools/g95_menu_text_preflight.py
hook key_scan: site 0x83f78ef6 orig 0xfe84f177 Thumb (BL, T1)
hook swap_funnel: site 0x848de420 orig 0x3a14b570 Thumb (b.w, T4)
eglWaitClient: 0x8490f872 (table 0x4bcb7bc)
first frame: gate@5 < draw@58 < drain@64; installer sets S_FLAGS = 2 (playback mode, menu closed)
layout: 3328 B at 0x847d0000, b.w distance -1105376, every section fits
plugin 3328 B sha f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f
wrote C:/g95\research/preflight\menu_text_2026-12-13.json
MENU TEXT PREFLIGHT PASS
[exit 0]
```

## 7. 已知缺口

1. **未上机。** 本报告所有结论都是离线（静态 + Unicorn + 真实固件字节）。
2. 冻结后**每帧重画**（无 dirty 标志）：因为按键桩必须与 b748ec5b 逐字节一致，不能在按键路径里置
   dirty。代价是每个被抑制的 swap 都重画两个缓冲；单帧耗时未在硬件上测量（仿真里一次冻结约
   44 万次存储）。若实机卡顿，下一步在显示钩子里加“变更才画”而不碰按键路径。
3. 像素通道序仍未实机确认（证据是“32 bpp，顺序待定”）。菜单用灰阶底+白字+白块标记，
   两种通道序下都可读；选中的蓝/灰色差不再是唯一线索。
4. `draws` 是“成功冻结并画的 swap 次数”，不是“用户可见帧数”；对照昨天 `draws=5` 时要注意语义
   （昨天为 dirty 驱动，本版为每帧驱动，数值会明显更大）。
5. 未接 LUT：本镜像只画菜单，`LUT OFF/VELVIA/ACROS` 是文字标签；套表是下一步（沿用已实机的
   live/still 双路径）。
6. `archive/snapshots/README.md` 与 `PROCESS.md` §3.1 的“当前快照/已实机验证”表需要主代理更新
   （本任务禁止修改这两份文件）。
7. 构建器会产生 keystone 的 `deprecated since v7` 警告（ARM cache helper 的 `mcr`），与 b748ec5b
   同源，不影响产物。

## 8. 快照

`archive/snapshots/2026-12-13_f1b1c80f_menu_text/`（源码原样 + 镜像 + 报告 + `SNAPSHOT.md`）。
本版**未上机**，按规则 13 不写 `VERIFIED.md`。
