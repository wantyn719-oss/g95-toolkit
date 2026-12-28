# G95 回放文字菜单 + LUT 执行层（menu_text_lut）

- 日期：2026-12-13
- 起点：`archive/snapshots/2026-12-13_f1b1c80f_menu_text/`（`f1b1c80f…`，3,328 B，**已实机 PASS**、已加锁）
- 产物：`archive/experiments/menu_text_lut/G95LDR.BIN`
- SHA-256：`92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb`
- 大小：**87,752 B（0x156C8）**，插件窗口 `0x847D0000..0x847F0000`（128 KiB）内
- 状态：**离线门禁全 PASS，未上机**。按规则 13 不写 `VERIFIED.md`

本文件新建，未修改基线快照；基线 `f1b1c80f` 的按键半部与显示半部按**字节**复用（不是重写）。

---

## 1. prior-art 记录

| 来源 | 节点（file:line / 章节） | 机制 | G95 对应物 | 相同/不同 | 本机验证 |
|---|---|---|---|---|---|
| `frxncyyy/nova`（索引 `prior-art-g85-nova.md` §5.2） | `lut3d.c:4-16` | section = `image+0x14E4`；`+0x00` unit、`+0x04` flags、`+0x06` 零、`+0x08` mode、`+0x0C` 729 节点、`+0xB70` 8 B 签名；`+0xB78` 起 builder 所有 | 同构 | 相同 | preflight 从 `03_program.bin` 解码 `0x041DBB78`/`0x041DBA66` 断言字段偏移与 729 节点 |
| 同上 §5.3 | `lut3d.c:82-85`、`feat.c:918` | flags `0x05` 仅色度、`0x07` 全 Y+Cb+Cr；flags 不缓存，每次 push | G95 flags 字节 `+0x04` | 相同 | 提交函数 `0x041DBB78` 首段 `ldrb r0,[r4,#4]` 逐位取用 |
| 同上 §5.4 | `lut3d.c:48-57`、`feat.c:557,926-927` | 签名 `+0xB70`；serial 每次表变化 `++`；硬件仅签名/mode 变化才重载 729 节点 | 同构 | 相同 | `0x041DBA8A` `add r0,r4,#0xb70` + `bl 0x0437F20C` 比较 + `movs r2,#8` 复制 |
| `hoangphi01/novax9`（`prior-art-gx9.md` §6.3） | `docs/CAPTURE-LUT-SPEC.md` §5 | byte0..2 = serial[23:0]（比较）、byte3 = `'L'`（忽略）、`+4` = `0x5800\|serial[31:24]`、`+6` = `0x4c33`；固定签名冻结 saved JPEG | 同构（`research/evidence/lut_signature_gx9_finding_2026-12-12.json`） | 相同 | 本构建写 `(serial&0xFFFFFF)\|0x4C000000` 与 `(serial>>24)\|0x4C335800`；sim 断言两次换 look 签名递增 |
| `prior-art-gx9.md` §6.4 | G95 对应段 | live `0x8405C506` BL + still `0x8405C99E` 尾跳都到 `0x8405BB78`；**尾跳必须 b.w** | 直接对应 | 相同 | preflight 用编码位断言原始字是 `b.w`（不是 `bl`），替换字也是 `b.w` |
| 本项目 `g95-lut-two-path-static.md` | 全文 | live/still 两条路径；trampoline 保存/恢复 LR；不得 5 槽/固定偏移写 | 本构建 | 相同 | sim 从真实钩子地址进入，live 返回 site+4、still 返回调用者 LR |
| 本项目 `acros_flags_finding_2026-12-12.json` | `fix.state` | 每 look flags：OFF=0、Velvia=7、Acros=5 | flags 表（数据驱动） | 相同（但需重验，见 §5） | audit 断言 flags 表 `[0,7,5]` 且 stub 从表读取 |
| 本项目 `incident_2026-12-10_still_hook_bl_freeze.json` | 全文 | still 尾跳改成 BL → 覆盖 LR → 死机 | 禁止项 | 相同 | audit/preflight 双保险：编码位断言 + sim 真实 LR 返回 |
| 本项目 `incident_2026-12-11_state_ring_unmapped_freeze.json` | 根因 | 换插件未还原旧 live/still 钩子 → 半按死机 | 安装器先还原 | 相同 | audit 断言“还原指令在打新钩子之前”；sim 预置旧跳板字 |
| 本项目 `g95_menu_text_lut_hw_2026-12-12.json` | `log.fields.lookptr` | `a59342ca…` 实机 `lookptr=0x847E4000`（Velvia），`lut_install=1` | 表布局 | 相同 | 本构建 `TABLE_OFF=0x14000` → Velvia 恰在 `0x847E4000`，preflight 直接比对日志字符串 |

三库都没有直接对应物的部分：无。G85/NOVA、GX9 两库覆盖了本节全部机制；Luminol 未涉及 LUT 提交。

---

## 2. 起点与改动清单

### 2.1 起点（`f1b1c80f…`，实机 PASS）

回放模式三行文字菜单：Playback 加载 → AF/AE 开菜单 → 再按循环选中 → Playback 退出关闭。
按键半部来自 `b748ec5b`（实机 PASS），显示半部为冻结 swap + 1024×768 双缓冲绘制。

### 2.2 保留（逐字节 = `f1b1c80f`）

| 部分 | 复用方式 | 证明 |
|---|---|---|
| 按键 stub（`0x847D04C0`，194 B） | 直接调用 `g95_menu_text_build.build_stub()` | audit：与快照镜像逐字节相同（9 段空 diff） |
| 显示：funnel trampoline / swap / draw / text / font / strings | 直接调用基线生成函数 | 同上 |
| 日志函数、ARM cache helper、路径 `A:\G95MENU.BIN` | 直接调用基线生成函数 | 同上 |
| 菜单文字 `LUT OFF` / `VELVIA 50` / `ACROS` | `T.LABELS` | audit 断言 `LABELS == ("LUT OFF","VELVIA 50","ACROS")` |
| 预检/审计的既有断言 | 全部保留（新工具重写并扩展，未删除任何基线检查项） | 基线 9 段字节对比 + 新 LUT 检查并存 |
| 状态字段 `0x00..0x5C` 语义 | 常量直接取自 `T` | audit 逐项比对 24 个冻结字段偏移 |

按键逻辑未改：先调原扫描、只读 `ks`、绝不写 `ks`（audit 断言 stub 内无 `str ... [r4...]`；全镜像无 `ks` 字面量）。

### 2.3 新增（仅本构建）

| # | 内容 | 位置 | 说明 |
|---|---|---|---|
| 1 | live 钩子 | `0x8405C506`（原 `bl 0x8405BB78`）→ `bl 0x847D0D00` | trampoline 保存 `{r0-r3,lr}` → 共享 stub → `b.w 0x8405BB78` |
| 2 | still 钩子 | `0x8405C99E`（原 `b.w 0x8405BB78`）→ **`b.w 0x847D0D40`** | 编码断言不是 BL；LR 由 trampoline 保存/恢复 |
| 3 | 共享 stub | `0x847D0D80`，328 B | 首次调用按 unit 备份 stock；`LUT OFF` 逐字节还原 |
| 4 | section 写入 | `+0x04` flags、`+0x06` 零、`+0x08` mode=7、`+0x0C` 729 节点、`+0xB70` 8 B 签名 | `+0x00` unit **从不写** |
| 5 | serial | 状态 `+0x78` | 换 look +1；installer 每次加载 +1；格式 `(serial&0xFFFFFF)\|0x4C000000`、`(serial>>24)\|0x4C335800` |
| 6 | flags 数据驱动 | `0x847D3FF0` 表 `[0,7,5]` | stub 用 `ldrb` 从表取，不写死 |
| 7 | 两张表 | `0x847E4000` Velvia（idx 122）、`0x847E4B64` Acros（idx 289） | NOVALUTS.BIN 打包，CRC/SHA 双向钉死 |
| 8 | 安装器还原 | live/still/UI/event 旧钩子先还原再打新 | 旧字：`bl 0x847C0F00`、`b.w 0x847C0F40`、UI `0x847F0034`、event `0x842DAF82` |
| 9 | 日志扩展 | `A:\G95MENU.BIN` 0x80 → 0x88 B | 追加 `+0x60` live 站点字、`+0x64` live 安装、`+0x68` still 站点字、`+0x6C` still 安装、`+0x70` 当前表指针、`+0x74` flags、`+0x78` serial、`+0x7C` dirty(按 unit 位)、`+0x80` stock 位、`+0x84` unit |

### 2.4 刻意不加

24 look、滚动窗口、d-pad 导航、armed 窗口、settle 窗口、吞键 consumer、close 写日志、Strength、持久化。
本次目标只有“3 行菜单 + 选中的 look 真的生效”。

---

## 3. 行为

1. Playback 加载插件 → 安装器还原旧钩子、打 4 个钩子（key/funnel/live/still）、state 清零、serial=1、写日志。
2. AF/AE 开菜单（`sel=0` = `LUT OFF`）：stub 只备份 stock，不改 section，画面为原厂。
3. AF/AE 循环：`sel=1` Velvia（flags 7）、`sel=2` Acros（flags 5）；下一帧 live 与下一次 still 提交即写入 section，JPG 跟随。
4. 再选回 `LUT OFF`：按 unit 逐字节还原 stock，画面回原厂。
5. Playback 退出关闭菜单并清 guard；下次 Playback 重载：serial+1（强制重传），stock 保留（不重采）。

---

## 4. 内存预算（脚本输出）

```
installer    used   578  off    0x20  max   704  free   126
log          used    78  off   0x2e0  max   192  free   114
sync         used   222  off   0x3a0  max   288  free    66
stub         used   194  off   0x4c0  max   320  free   126
helper       used    24  off   0x620  max    32  free     8
tramp        used    32  off   0x640  max    64  free    32
swap         used   210  off   0x680  max   288  free    78
draw         used   556  off   0x7a0  max   640  free    84
text         used   134  off   0xa20  max   288  free   154
font         used   208  off   0xb40  max   224  free    16
strings      used    24  off   0xc40  max   192  free   168
live_tramp   used    20  off   0xd00  max    64  free    44
still_tramp  used    20  off   0xd40  max    64  free    44
lut_stub     used   328  off   0xd80  max   384  free    56
flags        used    16  off  0x3ff0  max    16  free     0
tables       used  5832  off 0x14000  max  5832  free     0
```

窗口：`0x847D0000 + 0x156C8 = 0x847E56C8 < 0x847F0000`。
stock 缓冲：`0x847E8000`（unit0）/ `0x847E96F8`（unit1），各 `0xB78`，结束 `0x847EA270`，均在窗口内且不覆盖镜像。

---

## 5. flags 限定（重要）

- G95 `Acros=5`、`Velvia=7` 的结论是在**签名固定**（`0x4C000001/0x4C335800`）时测得的；
  `research/evidence/lut_signature_gx9_finding_2026-12-12.json` 已指出固定签名会让 saved JPEG 冻结在本次开机第一张表，
  因此“Acros 仍是彩色”可能来自陈旧的 Velvia 表，而非 flags 错。
- 本构建签名每次换 look 递增，所以 **flags=5/7 必须在实机上重新验证**。
- 若上机后 Acros 不是黑白：**先怀疑 flags**（把 `LOOKS[1]["flags"]` 改成 7 重构建），
  不要先怀疑 LUT 链路；链路已由 selector2 + 本 sim 双重证明。

---

## 6. 验收命令原始输出

```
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
ADDRESS LINT PASS: 1 file(s), no hand-typed program runtime literals
```

```
warning: deprecated since v7, use 'dsb'
        mcr p15, 0, r0, c7, c10, 4
        ^
warning: deprecated since v7, use 'isb'
        mcr p15, 0, r0, c7, c5, 4
        ^
{
  "plugin": "C:/g95\\archive/experiments/menu_text_lut\\G95LDR.BIN",
  "size": 87752,
  "sha256": "92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb",
  "base": {
    "snapshot": "archive/snapshots/2026-12-13_f1b1c80f_menu_text",
    "sha256": "f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f",
    "reused_verbatim": [
      "key stub",
      "funnel trampoline",
      "swap body",
      "draw",
      "text renderer",
      "font",
      "strings",
      "log writer",
      "ARM cache helper"
    ]
  },
  "keyscan_site": "0x83f78ef6",
  "keyscan_orig": "0xfe84f177",
  "new_bl": "0xdae3f057",
  "stub": "0x847d04c0",
  "funnel_site": "0x848de420",
  "funnel_orig": "0x3a14b570",
  "new_fb": "0xb90ef6f2",
  "live": {
    "site": "0x8405c506",
    "orig_word": "0xfb37f7ff",
    "orig_instr": "bl 0x841dbb78",
    "stale_word": "0xf4fbf364",
    "new_word": "0xf3fbf374",
    "new_instr": "bl 0x847d0d00",
    "tramp": "0x847d0d00",
    "target": "0x8405bb78"
  },
  "still": {
    "site": "0x8405c99e",
    "orig_word": "0xb8ebf7ff",
    "orig_instr": "b.w 0x841dbb78",
    "stale_word": "0xb2cff364",
    "new_word": "0xb1cff374",
    "new_instr": "b.w 0x847d0d40",
    "tramp": "0x847d0d40",
    "target": "0x8405bb78",
    "rule": "tail branch: b.w only, LR saved/restored by the tramp"
  },
  "lut_stub": "0x847d0d80",
  "lut_stub_len": 328,
  "lut_orig": "0x8405bb78",
  "state_va": "0x847c0d00",
  "state_magic": "0x554e454d",
  "state_bytes": 136,
  "state_fields_appended": {
    "0x60": "S_LUTSITE",
    "0x64": "S_LUTINST",
    "0x68": "S_STILLSITE",
    "0x6C": "S_STILLINST",
    "0x70": "S_LASTPTR",
    "0x74": "S_LOOKFLAGS",
    "0x78": "S_SERIAL",
    "0x7C": "S_DIRTY",
    "0x80": "S_STOCKED",
    "0x84": "S_UNIT"
  },
  "section_layout": {
    "unit": "+0x00 (never written)",
    "flags": "+0x04",
    "zero": "+0x06",
    "mode": "+0x08 (7)",
    "nodes": "+0x0C (729 x u32)",
    "signature": "+0xB70 (8 B)",
    "bytes": 2936,
    "beyond": "+0xB78 builder-owned, written nowhere"
  },
  "serial": {
    "field": "0x78",
    "bump_on": [
      "every installer load",
      "stub: applied table change",
      "stub: leaving a look (lastptr 0)"
    ],
    "word0": "(serial & 0xFFFFFF) | 0x4C000000",
    "word1": "(serial >> 24) | 0x4C335800"
  },
  "flags": "data driven per look: OFF=0, Velvia 50=7, Acros 100=5",
  "flags_table": {
    "LUT OFF": 0,
    "VELVIA 50": 7,
    "ACROS": 5
  },
  "tables": [
    {
      "name": "Velvia 50",
      "label": "VELVIA 50",
      "sel": 1,
      "index": 122,
      "flags": 7,
      "offset": "0x14000",
      "va": "0x847e4000",
      "bytes": 2916,
      "crc32": "b9886f33",
      "sha256": "4872ef9fb408d714dd25bbf53c3983eef967d29e3f04051cce015da9bd70ee2c"
    },
    {
      "name": "Acros 100",
      "label": "ACROS",
      "sel": 2,
      "index": 289,
      "flags": 5,
      "offset": "0x14b64",
      "va": "0x847e4b64",
      "bytes": 2916,
      "crc32": "c1f8c1cc",
      "sha256": "8060d4b424f7c779917ed9820a69e35999dd7b3aa2f37c6639c1f24b72bc7f92"
    }
  ],
  "stock": {
    "buffer": "0x847e8000",
    "per_unit": "0xb78",
    "units": 2,
    "bytes": 2936,
    "capture": "first stub call per unit, before any look write",
    "restore": "LUT OFF (stub sees sel=0 and dirty=1)"
  },
  "labels": [
    "LUT OFF",
    "VELVIA 50",
    "ACROS"
  ],
  "rows": 3,
  "budget": {
    "installer": {
      "used": 578,
      "offset": "0x20",
      "max": 704,
      "free": 126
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
    },
    "live_tramp": {
      "used": 20,
      "offset": "0xd00",
      "max": 64,
      "free": 44
    },
    "still_tramp": {
      "used": 20,
      "offset": "0xd40",
      "max": 64,
      "free": 44
    },
    "lut_stub": {
      "used": 328,
      "offset": "0xd80",
      "max": 384,
      "free": 56
    },
    "flags": {
      "used": 16,
      "offset": "0x3ff0",
      "max": 16,
      "free": 0
    },
    "tables": {
      "used": 5832,
      "offset": "0x14000",
      "max": 5832,
      "free": 0
    }
  },
  "lengths": {
    "installer": 578,
    "log": 78,
    "sync": 222,
    "stub": 194,
    "helper": 24,
    "tramp": 32,
    "swap": 210,
    "draw": 556,
    "text": 134,
    "font": 208,
    "strings": 24,
    "live_tramp": 20,
    "still_tramp": 20,
    "lut_stub": 328,
    "flags": 16,
    "tables": 5832
  },
  "window": {
    "load": "0x847d0000",
    "size": 87752,
    "end": "0x847e56c8",
    "limit": "0x847F0000"
  }
}
built C:/g95\archive/experiments/menu_text_lut\G95LDR.BIN
```

```
warning: deprecated since v7, use 'dsb'
        mcr p15, 0, r0, c7, c10, 4
        ^
warning: deprecated since v7, use 'isb'
        mcr p15, 0, r0, c7, c5, 4
        ^
G95P header OK: size=0x156c8 crc=0x02bcbd06 sha=92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb
address model OK: key 0x83F78EF6, live 0x8405C506, still 0x8405C99E, commit 0x8405BB78, tables 0x847E4000
state OK: 0x00..0x5C unchanged (log keeps its field meaning), LUT fields appended at 0x60..0x84, log 0x80 -> 0x88 B
frozen halves OK: key stub, display half, log, helper, font and labels are byte-identical to f1b1c80f (empty diff in 9 spans)
display/font inherited checks OK: eglWaitClient by name, gate < draw < drain, no eglWaitGL, panel constants, leaf renderer, labels
firmware OK: live bl / still b.w both -> 0x041DBB78, r0 = image+0x14E4, still pops LR before the tail branch (caller LR)
commit ABI OK: 0x041DBB78 reads unit[0]/flags[4]/zero[6]/mode[8], mode 7 -> 729 nodes at +0xC, signature +0xB70 via 0x0437F20C
hook words OK: live = bl tramp, still = b.w tramp (kind asserted from the encoding, not from the assembler)
trampolines OK: push {r0-r3, lr} / blx stub / pop {r0-r3, lr} / b.w 0x8405BB78 on both paths
LUT stub OK: unit never written, 729 nodes, mode 7, per-look flags, serial masks, per-unit stock capture/restore, no external calls
tables OK: Velvia 50 (idx 122, flags 7) at 0x847e4000 crc b9886f33; Acros 100 (idx 289, flags 5) at 0x847e4b64 crc c1f8c1cc
installer OK: stale live/still/UI/event restored first, live BL + still b.w patched, state 0x88 cleared, serial bumped, log 0x88 B
sync OK: plugin (0x56C8, includes tables/tramps) + 6 hook pages + state cleaned, I-cache/BPIALL helper
log OK: A:\G95MENU.BIN, len 0x88, frozen field offsets
safety OK: no FS/ks in hot paths, stack max 17 words, display chain 33 words, LUT chain 14
MENU TEXT LUT STATIC AUDIT PASS
```

```
installer: key bl, funnel b.w, live bl, still b.w; LUT/STILL install=1; state cleared 0x88 B, serial=1, stock/dirty clear
key half: menu opens in playback, AF/AE cycles 1,2,0,1, guard kept
LUT OFF at load: unit-0 stock captured, section byte-identical, serial stays 1, commit still called with the section
sel=1: Velvia table, flags 7, mode 7, signature serial 2, unit untouched, r0-r3 preserved
same look again: identical section, serial not bumped
sel=2: Acros table, flags 5 (data driven), signature serial 3
still path: b.w site, unit-1 stock captured separately, Acros on the still section, live section untouched
LUT OFF: both units restored byte for byte from their own stock copy, second OFF is a no-op
reload: hooks idempotent, load bump 5 then look bump 6, stock kept, Velvia re-uploaded with a new signature
display: freeze, index kept, eglWaitClient only, pixels OK, white per row [1296, 1408, 1280], three distinct labels
display gates: menu closed and width!=1024 pass the swap through
write set: 5254 stores, all inside state/sections/stock/stack
ks: no writes outside the key words the test itself set
MENU TEXT LUT SIM PASS
```

```
hook key_scan: 0x83f78ef6 None Thumb BL
hook swap_funnel: 0x848de420 None Thumb (4-byte prologue)
hook lut_live: 0x8405c506 0xfb37f7ff 
hook lut_still: 0x8405c99e 0xb8ebf7ff 
hook live_tramp: 0x847d0d00 20 0x8405bb78 (runtime of the firmware commit)
hook still_tramp: 0x847d0d40 20 0x8405bb78 (runtime of the firmware commit)
commit 0x041DBB78 <- live bl, still b.w; section 0xB78; unit +0 never written
tables: Velvia 0x847e4000 crc b9886f33, Acros 0x847e4b64 crc c1f8c1cc; flags 0/7/5
layout: 87752 B at 0x847d0000, stock 0x847e8000+0x16f0, every section fits
plugin 87752 B sha 92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb
wrote C:/g95\research/preflight\menu_text_lut_2026-12-13.json
MENU TEXT LUT PREFLIGHT PASS
```

---

## 7. 已知缺口

1. **未上机**。全部结论为离线（真实固件字节 + Unicorn + 静态审计 + 预检）。
2. **flags=5/7 需重验**（见 §5）。
3. stock 按 unit（0/1）各一份；固件若出现第三种 unit 值，stub 按 0 处理。
4. “LUT OFF 还原”依赖首次调用时 section 是原厂内容。安装器会还原旧钩子，但无法知道 section 是否已被
   别的插件写脏；若在别的 LUT 插件生效期间换卡加载本插件，stock 可能采到那个 look。现实操作是同一次开机内
   半按/回放流程，风险低；后续可加 `A:\G95CFG.TXT` 或 magic 版本化。
5. 729 节点每帧复制（selector2 实机已证明安全），单帧耗时未实测。
6. 24 look、Strength、持久化、d-pad 导航按任务要求未做。
7. `archive/snapshots/README.md`、`PROCESS.md` §3.1 活动版本表待主代理更新（本任务禁改）。

---

## 8. 构建产物

| 项 | 值 |
|---|---|
| 镜像 | `archive/experiments/menu_text_lut/G95LDR.BIN` |
| SHA-256 | `92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb` |
| 大小 | 87,752 B（0x156C8） |
| 连续两次构建 | 同 SHA（确定性） |
| 快照 | `archive/snapshots/2026-12-13_92e8ad7a_menu_text_lut/` |
