# 回放模式菜单设计：不吞键、不抢 Playback（2026-12-12，v2）

> 背景：ring 调用点 `0x841511C8` 已验证为负——钩子装上、Playback 仍进回放。
> 原厂 Playback 动作不在 program 的 ring 路径；继续找“吞 Playback”成本高。
>
> **v2 变更**：v1 假设后拨盘在 `ks+0x26/+0x2A`，实机 `dial_pos=dial_neg=0`。
> 静态复核发现 `0x04270FCC` 的 `strh r0,[r5,#0x26]` 是**字面量池被误当指令**
> （该函数是临界区 `ldrex/strex` + `msr cpsr_c`，`0x04270FA4` 已 `pop`）。
> 结论：拨盘不在 key-scan 快照里；**放弃拨盘选择**，改用已实机验证安全的
> AF/AE 键循环选择。证据 `research/evidence/dial_ks_offset_negative_2026-12-12.json`。

## 1. 设计

**把回放模式本身当成菜单环境。**

- 按 Playback 进回放后，拨盘只切照片，**不改快门/光圈**；
- 在回放里按 **AF/AE LOCK**：
  - 第一下：打开菜单状态（sel=0）；
  - 之后每按一下：选中项循环 `0 → 1 → 2 → 0`；
- 按 **Playback 退出回放**：菜单关闭（close++），清 loader guard；
  - 再按一次 Playback 会让 loader 重载并写最终日志；
- **不拦任何键**：Playback 正常进出回放，AF/AE 正常发；相机不改拍摄设置。

不需要 key consumption，不需要长按/双击，不需要拨盘，不需要时间基准。

## 2. 状态机

- 钩 `0x83F78EF6` 只读，先调原扫描；
- `ks` word3 `0x20` = Playback：上升沿翻转“回放模式”标志；
- `ks` word0 `0x400` = AF/AE：回放模式下
  - 菜单关：打开，`sel=0`，`open_count++`；
  - 菜单开：`sel=(sel+1)%3`，`steps++`；
- 离开回放（Playback 上升沿且回放标志从 1→0）：
  - 菜单开则 `close_count++`、清菜单位；
  - 清 loader guard，使下一次 Playback 重载并写日志；
- 不写 `ks`，不钩 key-scan 内部，不装显示/LUT 钩子。

## 3. 构建与验证

- 构建：`g95-tools/g95_menu_playback_build.py`
- 插件：`archive/experiments/menu_playback/G95LDR.BIN` SHA `b748ec5b…`（1,920 B）
- 审计：`g95_menu_playback_audit.py` PASS
- 地址 lint：`g95_addr_lint.py` PASS
- 仿真：`g95_menu_playback_sim.py` PASS
  - 第一下 AF/AE：open=1、sel=0、guard 不动；
  - 后续 AF/AE：sel 1→2→0→1（steps=4），菜单保持开；
  - Playback 退出：close=1、菜单关、guard 清；
  - 离开回放后 AF/AE 被忽略；
  - 再进回放：AF/AE 再次打开，sel 归 0；
  - 不写 `ks`。

## 4. 实机确认：PASS（2026-12-12）

一次纯回放测试（拔电池 10 s → 开机 → Playback → AF/AE 一下 →
AF/AE 再两下 → Playback 退出 → Playback 再按一次写日志）结果：

- `A:\G95MENU.BIN` SHA `fc2bf72c…`，128 B；
- `open_count=1`、`close_count=1`、`sel=2`、`steps=2`、`flags=2`
  （回放模式位=1、菜单位=0）；
- 站点字 `0xDB03F057`（我们的 BL），`scans=hits=2548`；
- 不写 `ks`，相机全程正常，未改拍摄设置。

证据 `research/evidence/menu_playback_cycling_hw_2026-12-12.json`；
阶段归档 `research/stages/P1_3_B4a_2026-12-12.md`。

## 5. 未决

- 菜单显示（B4b）：OSD/GFX plane 画三行占位列表 + 选中项；
- 24 个 look 的列表用循环选择会太长；等显示/菜单层完成后再决定
  是否找回拨盘路径或做分页。
