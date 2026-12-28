# G95 RAM 快照诊断插件（2026-12-10 离线）

> 用途：如果 `ui_event_probe` 的事件日志不能给出按键信息，用这个插件在
> **正常开机、只读**的情况下抓 RAM 快照，对比按键前后的内存变化。
> 不刷 flash；热路径只写 RAM 标志，文件写在加载器上下文。

## 1. 插件

| 项 | 值 |
|---|---|
| 文件 | `archive/experiments/ram_snapshot/G95LDR.BIN` |
| 大小 | 1536 B |
| SHA-256 | `5a26c928e7e664ea61a2e7348cb5fff11cd17c2639b2828ea8b177144a6290f3` |
| hook | `0x847F0034`（原字 `0x22149905`，新 BL `d0f764ff`） |
| trampoline | `0x847C0F00` |
| 触发 | press `0x6D106` / release `0x6D107`（**候选，未证实 Playback**） |

触发类型可用 `G95_SNAP_PRESS` / `G95_SNAP_RELEASE` 环境变量重建，
等事件日志确认后再定。

## 2. 抓取范围

| 区域 | 地址 | 大小 | 说明 |
|---|---|---|---|
| R0 | `0x04970000` | `0x00100000` | program BSS 起始 |
| R1 | `0x05E00000` | `0x00400000` | RTOS / A: 句柄附近 |
| R2 | `0x06C00000` | `0x00030000` | UI 任务栈附近 |

每张快照 ≈ 5.4 MB；最多 4 张：`A:\G95RAM0.BIN` … `G95RAM3.BIN`。

文件格式：

```
0x00 'G95R'  0x04 u32 seq  0x08 u32 count=3  0x0C u32 header=0x40
0x10 3 x {u32 addr, u32 size}
0x28..0x3F 0
0x40 三段数据依次拼接
```

## 3. 工作方式

- 首次加载：写 `G95RAM0.BIN` 基线；安装 hook。
- 之后每次 **press**（且已由 release 重新 arm）把 `SNAP_REQ=1`、
  guard=0；下一次 UI 循环加载器重载，安装器写 `G95RAM1/2/3.BIN`。
- hook 只写 `SNAP_ARMED/SNAP_REQ/guard`，不调 FS；5.4 MB 写在加载器
  上下文，和选择器日志同一路径。
- 安装器幂等：hook 已装则跳过。

## 4. 离线验证

```bash
python g95-tools/g95_ram_snapshot_build.py
python g95-tools/g95_ram_snapshot_audit.py
python g95-tools/g95_ram_snapshot_sim.py
python g95-tools/g95_ram_diff.py A.bin B.bin
```

- 静态审计 PASS：G95P/CRC、7 个外部 BL、trampoline 的 press/release/
  armed/req/guard、路径和区域表。
- Unicorn sim PASS：首张 `G95RAM0` 头/数据正确；release→press 置
  req/guard；第二张 `G95RAM1` 正确；disarmed press 不触发；hook 幂等。
- `g95_ram_diff.py` 已用合成快照验证：能输出变化地址/范围。

## 5. 以后实机步骤（**先跑事件日志，不够再用**）

1. 卡根写 `archive/experiments/ram_snapshot/G95LDR.BIN` 为 `G95LDR.BIN`。
2. 正常开机，按一次 Playback → 写 `G95RAM0.BIN`（基线）。
3. 按一个键；再按一次 Playback → 写 `G95RAM1.BIN`。
4. 重复按键+Playback，得到 `G95RAM2/3.BIN`；正常关机。
5. 卡插电脑，复制 `G95RAM*.BIN`；`g95_ram_diff.py` 对比相邻快照。
6. 如果 5.4 MB 写入导致卡顿，等几秒；异常拔电池，flash 未变。

**注意**：press/release 类型未证实；若 Playback 不产生快照，用事件
日志里的实际类型重建。不要拿快照差异直接当按键码，先在差异里找
小范围、可重复的变化。
