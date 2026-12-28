# G95 UI 事件诊断插件（2026-12-10）

> **2026-12-10 二次修正：这不是按键映射工具。** `0x6D101..0x6D108` 的
> handler 已确认在处理 4×140 B 的图像/样式参数记录；`0x847F0034` 是
> **参数事件**钩子，不是按键钩子。插件只记录这些参数事件的类型。
> 按键扫描路径仍未找到；不要把本日志当按键→事件类型映射。
>
> 状态：构建/静态审计/插件 Unicorn/真实 payload 全链路离线 PASS；
> 尚未实机。实机不需要刷 flash。

## 1. 它记录什么（以及不记录什么）

`g95-ui-key-path.md` 定位了 UI 事件循环/getter/类型/分派表。2026-12-10
二次拆 handler 后确认：

- `0x4803B68` 把 payload `+0xC..+0x18` 指向的记录复制到 `global + 140*i`
  的 4 条样式记录；
- `0x48032A0` 同；`0x48033DC/0x48033E6` 处理 4 条 `u16[+0xC]` 计数；
- `0x480396A` 处理 4 条 140 B 样式记录。

所以 `0x6D101..0x6D108` 是**图像/样式参数更新事件**，不是按键。
`0x847F0034` 钩子能记录的是这些参数事件的类型/顺序，**不能**给出
Menu/Playback/Fn 的按键映射。按键扫描路径仍未找到。

## 2. 设计

```
postboot1 0x847F0034 (原 05 99 14 22)
        BL
        ↓
trampoline 0x847C0F00
  r1 = [caller sp+0x14]        ; event pointer
  type = [r1+8]
  append type to ring 0x847C0DA0
  guard 0x847C0E00 = 0          ; request one reload/log
  restore r1/r2; return 0x847F0038
```

- 环 `0x847C0DA0`：`'EVT1'` + `u32 count` + 16 × `u32 type` = 72 B。
- 钩子**只写 RAM**，不在 UI 热路径调用 FS/UI。
- guard 清零后，下一次 UI 循环的 loader 走**开发用 reload 路径**
  （guard 高 16 位 `0x600D`、bit0=0），重新读插件、调用安装器、再把
  guard 置回 `0x600D0001`。
- 安装器把环原样写成 `A:\G95EVT.BIN`（72 B 二进制），然后检查/安装钩子
  （已安装则跳过，幂等）。
- 第一次加载时环 magic 无效：初始化环 + 装钩子，不写日志。
- 之后每个事件触发一次重载/写日志；最终卡上的文件是**完整序列**
  （最多 16 个事件）。

## 3. 地址与文件

| 项 | 值 |
|---|---|
| 插件 | `archive/experiments/ui_event_probe/G95LDR.BIN`，1536 B |
| SHA-256 | `56c6c995620e893a14738d1e918c83b44bfeaaa64012bef0e1ccab0598fd9b30` |
| hook | `0x847F0034`（原字 `0x22149905`；新 BL `d0f764ff`） |
| trampoline | `0x847C0F00` |
| ring | `0x847C0DA0`（72 B） |
| guard | `0x847C0E00` |
| 日志文件 | `A:\G95EVT.BIN`，72 B |

日志格式：

```
0x00 'EVT1'  0x04 u32 count  0x08 16 × u32 event type
```

## 4. 离线证据（全部 PASS）

```bash
python g95-tools/g95_ui_event_probe_build.py
python g95-tools/g95_ui_event_probe_audit.py
python g95-tools/g95_ui_event_probe_sim.py
python g95-tools/g95_ui_event_probe_loader_sim.py
python g95-tools/g95_ui_event_log.py <G95EVT.BIN>
```

- 静态审计：G95P 头/CRC/flags、安装器外部 BL 精确落在 `LOG_VA`/`SYNC_VA`、
  日志函数 5 个 FS 入口、trampoline 的 ring/guard/r1/r2 形状、路径。
- 插件 Unicorn：首次加载初始化 + 装钩子；两次事件追加；第二次加载
  72 B 日志等于环；环满 16 个不溢出；guard/r0/r3 语义正确。
- 全链路 Unicorn：真实 `68eb2f0a` payload → UI-first → A: gate →
  `G95LDR.BIN` 读取/CRC/G95P → 插件安装 → 钩子 → 第二次 payload 写日志。

## 5. 实机步骤（仅用于表征 `0x6D10x` 参数事件；不是按键映射）

> 用户 2026-12-10 已选择**暂不实测**。以下只是以后可选的步骤；
> **不要**拿它当按键映射测试。

1. 卡根写 `archive/experiments/ui_event_probe/G95LDR.BIN` 为 `G95LDR.BIN`
   （用 `g95_sdcard.py`；不需要 `G95LUT.BIN`，留着也不影响）。
2. **正常开机**（不是服务模式），按一次 **Playback** 加载插件（与选择器
   一样）。画面应正常；此时环初始化、钩子已装，还没有日志。
3. 正常使用/切换模式，让相机产生 `0x6D10x` 参数事件；不必逐键按。
4. 正常关机（**不要拔电池**）。日志在每次事件后的重载时已经写卡。
5. 卡插电脑，复制 `A:\G95EVT.BIN`，运行：
   `python g95-tools/g95_ui_event_log.py G95EVT.BIN`
6. 打印出的序列只说明**参数更新顺序**，不说明 Menu/Playback/Fn 按键。

**异常处理**：如果卡顿/黑屏/按键无响应，拔电池 5–10 秒；flash 未变，
RAM 钩子和环清空。重新来即可。

## 6. 注意 / 未证实

- 环只有 16 个事件；一次测试别产生太多事件。
- 钩子每个事件请求一次 reload，UI 可能有短暂停顿；这是 loader 的
  **开发用 reload 路径**（`PLUGIN_FLAGS=0` 的设计用途），不是新机制。
- 全链路 sim 把真实 UI getter 换成了 stub；它验证的是 loader/插件/日志
  链路，不模拟真实事件消费。第一次实机要观察是否漏事件/卡顿。
- 日志是**参数事件序列**；它不能反推 Menu/Playback/Fn。
- 按键映射仍未确认：本插件记录的是参数事件；要映射按键，必须先找
  key scan（键矩阵/GPIO/子 MCU 消息/PSM 动作表），再对那个路径做日志。

## 7. 依据

- `g95-ui-key-path.md`：UI 循环/getter/事件类型/分派表。
- `g95_ui_event_probe_build.py` / `_audit.py` / `_sim.py` /
  `_loader_sim.py` / `g95_ui_event_log.py`。
- loader 开发 reload 语义：`g95_loader_v2_build.py` 的
  `PLUGIN_FLAGS=0` 注释与 guard 检查。
