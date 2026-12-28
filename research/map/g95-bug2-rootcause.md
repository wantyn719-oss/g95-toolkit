# bug2（NOVA 菜单内按 Playback 闪照片）— 根因与修复设计（2026-12-22）

> 状态：**根因已定位；修复已集成 v13.12（`a3b0e386…`），离线门禁全 PASS；待实机验收。**
> 历史：r9 曾保存/恢复共享邮箱 `0x03EA9210`，实机仍闪 → 该邮箱不是正确路径。

## 0. 集成陷阱（已入事故档）

v13.0/13.3 的安装器包装器会 `exec` 上一版 `build_installer_v120` 的源码，然后按
**函数名** `ns["build_installer_v120"]` 取回执行。补丁副本若改名（如
`build_installer_v120_bug2`），会被静默替换回原版 v12.0 函数，补丁丢失且构建
仍然“成功”。事故：`research/evidence/incident_2026-12-22_installer_name_shadow.json`。
门禁：`g95-tools/g95_bug2_gate.py`（最终镜像搜 mm 对 + 固件原字 + 布局）
与 `g95-tools/g95_bug2_installer_sim.py`（执行镜像里真实的 hook 块）。

## 1. 根因

- 按键扫描 `0x04270C02` 在每次扫描时调用 `0x0426FA7A`；
- `0x0426FA7A` 把**完整 0x54 字节按键状态**（源 `0x06258348`）复制到消息缓冲，
  然后发送 **RTOS 消息 ID `0x000EC001`**（队列参数 r0=0xC6、r1=8、r2=0xE、r3=0，
  栈参数：`0xEC001`, payload, 0, -1）；
- payload 布局与按键状态一致：**word3 在 +0xC，Playback = bit 0x20**；
- NOVA 的 key_stub 只过滤了自己读的 `KEY_STATE`，但**这条 0xEC001 消息仍带着
  Playback 位**发给原厂 UI/APU → 闪现上一张照片。
- r9 保存/恢复的 `0x03EA9210` 是另一条邮箱（`0x04270080` 只写 word0|word1），
  不含 Playback，所以修不到点上。

## 2. 修复设计（已验证）

在 `0x0426FA98`（复制完成之后、发送之前）插入跳板，进入插件 stub：

```
if (STATE_VA+0x0C bit0 == 1)          // NOVA 菜单打开
    payload = [sp_orig+0x10]
    word3   = [payload+0xC]
    if (word3 & 0x20) word3 &= ~0x20  // 只在消息副本里清 Playback
    [payload+0xC] = word3
原指令补回：r0 = 0x000EC001; r3 = r4-1
返回 0x0426FA9C
```

- 只改**消息副本**，不改物理按键状态（避免 2026-12-11 sender 改 ks 死机的老问题）；
- 菜单关闭时不动作，Playback 正常；
- 原指令 `0x0426FA98` 4 字节 = `B4 48 63 1E`（`ldr r0,[pc,#0x2d0]; subs r3,r4,#1`），
  逐字节校验后才打补丁；
- 卸载（换版本/字体失败）必须把该站点恢复原字 —— 加入 font_unhook 列表。

## 3. Unicorn 验证结果

用真实 `03_program.bin` 跑 `0x0426FA7A`（stub 掉 alloc/copy/send）：

| 场景 | 0xEC001 消息 | payload word3 |
|---|---|---|
| 菜单打开（STATE+0xC=1） | 已发送 | **0x00000000**（Playback 已清） |
| 菜单关闭（STATE+0xC=0） | 已发送 | 0x00000020（原样） |

stub 54 B；跳板 4 B；站点原字 `0x1E6348B4`。

## 4. 集成清单（v13.12）

1. 新增 stub 块（放 `RESERVE_OFF`，预算 4,000 B 足够）；
2. 安装器/sync 流程中：字节校验 + 写 `bl stub` 到 `0x840EFA98`；
3. `font_unhook` 列表加入 `(0x840EFA98, 0x1E6348B4)`；
4. 预检 JSON：记录站点原字、目标、模式；
5. 离线：插件 sim（菜单开/关两场景）+ 真实 loader sim + 全量回归；
6. WYSIWYG 无变化（不改 UI）；
7. 快照 + 写卡 + 单次实机（菜单内按 Playback 不闪、菜单外 Playback 正常）。

## 5. 风险

- 站点在按键事件路径上，每条 0xEC001 都会经过 stub（开销 ~10 条指令）；
- 若 `[sp_orig+0x10]` 布局因固件版本不同而变，消息可能写错 → 预检必须断言；
- 卸载恢复必须覆盖该站点，否则换回旧版后 Playback 会被永久过滤。

## 6. v13.12 集成结果（2026-12-22）

- 镜像 `a3b0e386aecf…`（131,024 B），字体 `7f706a1b…` 不变；
- stub 54 B @ `0x847DDED0`（reserve 前 0x40 槽），hook 块 32 B；
- `g95_bug2_gate.py` PASS 12/12（含固件原字 `0x1E6348B4`、站点 prologue、
  `[sp+0x10]` payload 槽位、stub 菜单开/关两场景）；
- `g95_bug2_installer_sim.py` PASS 3/3（执行镜像里真实 hook 块：原字→写 BL；
  异字→不动；BL 解码到 stub）；
- `g95_nova_v13_12_zh_verify.py` ALL PASS（preflight 9/9、ISA、E2E、WYSIWYG）；
- **实机负结果（2026-12-22）**：菜单内按 Playback **仍然闪照片**（用户：
  “还是闪了一下”）。离线全 PASS 不代表该路径就是原厂回放触发路径。
  证据 `research/evidence/incident_2026-12-22_bug2_v1312_negative.json`。

## 8. 结论（2026-12-22 深夜）：bug2 在插件按键层不可修，结案

v13.13（`f4212f9c…`）实机结果：菜单内按 Playback **仍然弹一瞬画面**。
同时，v13.13 的安装诊断证明 **v13.12 的 `0xEC001` 消息钩确实装上了**
（`G95MENU.BIN` 0xFE=`0xEE` = 已写入 BL 的低字节）。

三次尝试与结果：

| 版本 | 改动层 | 结果 |
|---|---|---|
| r9 (v10) | 共享邮箱 `0x03EA9210` 保存/恢复 | 无效 |
| key-drop | 共享事件环写 `0x042D11C8` 抑制 | 无效（仍进回放） |
| v13.12 | `0xEC001` 消息副本清 Playback 位 | 无效（钩子已确认装上） |
| v13.13 | key_stub 内 IRQ-off 清 `ks[3] bit5` | 无效 |

⇒ **原厂 Playback 动作既不读 program 的 `ks`，也不读 `0xEC001` 消息副本**。
物理 Playback 很可能由 companion/APU/显示层直接处理（与真 GND / Gyroflow
同类的“插件层拿不到”边界）。继续修需要做 **显示层遮挡工程**
（在回放 present 面上覆盖我们的菜单/黑帧），工作量大、成功率未知，
且用户已确认该现象只是“一瞬间”，不影响功能。

**决定：bug2 结案，不再在按键/消息层尝试。** 卡上回到 v13.11
（`2a465e05…`，用户确认“没问题了”）。若将来做显示层项目，再单独立项。

## 9. 相关事故

- `incident_2026-12-22_installer_name_shadow.json`（补丁函数名被上层 exec 覆盖）
- `incident_2026-12-22_bug2_v1312_negative.json`（v13.12 实机负结果）
- `incident_2026-12-22_black_frames_v1313.json`（v13.13 诊断写坏 ColorChecker
  状态字节 0xFD/0xFE，冷启动首批照片全黑；已回退 v13.11）

## 附录：v13.13 设计（历史，已证伪）

历史负结果：r9 共享邮箱恢复无效；key-drop 环写抑制无效；v13.12
`0xEC001` 消息副本清位无效。共同点：**它们都只改了“按键事件消息”这一层**，
原厂回放可能直接消费 `ks`（`0x06258348`）或走另一条状态通道。

v13.13 改在**已经实机稳定运行的 key_stub** 里（它本来就用 IRQ-off 清
MENU/DISP/AF-AE 来吞原厂动作）：

- 当 `S_FLAGS bit0 == 1`（NOVA 菜单打开）时：
  `ks[3] (0x06258348+0xC) bit5 (0x20) &= ~0x20`，IRQ off，单字写；
- 菜单关闭时不动作，Playback 正常；
- 位置在 `0x0426FCE4`（状态构建）返回之后、扫描函数发送状态之前，
  因此 `0xEC001` 及其他基于 `ks` 的消费者都拿不到 Playback 位；
- 诊断：安装器把 `0x840EFA98` 的**运行时原字**是否匹配记录到
  STATE `0xFD`（1=装上，0=跳过）、低字节到 `0xFE`，随安装时的
  `A:\G95MENU.BIN` 落盘 —— 用于判定 v13.12 的 hook 到底有没有装上；
- 离线：`g95_bug2_gate_v1313.py` 9/9 PASS（Unicorn 执行镜像里真实的
  吞键块：菜单开→0x0、菜单关→0x20、无位→不动）；v13.13 全套 verify PASS。
