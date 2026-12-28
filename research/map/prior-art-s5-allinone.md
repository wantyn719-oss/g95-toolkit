# 第六库：LUMIX S5 All-in-One / AI-AF Models（只读参考）

> 来源：`Lucas-Qh-Lai/lumix-s5-all-in-one`、`Lucas-Qh-Lai/lumix-s5-ai-af-models`
> 本地只读克隆：`third_party/repos/lumix-s5-all-in-one/repo`、`third_party/repos/lumix-s5-ai-af-models/repo`
> **从不执行**其中任何程序/脚本；只读源码与文档。

## 0. 速查表

| 主题 | S5 做法（file:line） | G95 对应物 | 能否搬 |
|---|---|---|---|
| MF 半按放大辅助 | `s5p3_pkgs/mfasst.c`：MF 模式下检测半按快门，向按键消息函数 `0x06642D22` 注入 0x58 B 摇杆中心包（源 `0x08CA967C`），60 ms 后释放 | G95 的 MF 放大触发键/按键消息路径（待定） | 机制可搬，地址不可 |
| A/B 电动拉焦 | `s5p3_pkgs/abfocus.c`：镜头马达位置读数 `0x06661248`；LENS_CMD 派发 `0x0664F5BA`（0x1D 绝对移动+速度、0x22 停止）；目标/速度/标志 `0x090C60C0/CC/C9`；镜头已装/就绪 `0x090C66D4/0x090C680C`；对焦模式 `0x08CC1818`；半按中止 `0x090C6094`；1 kHz 计时 `0x08B26380` | G95 的镜头命令派发/马达位置/镜头标志（待定位） | 机制可搬，地址不可 |
| AI 主体识别模型 | `lumix-s5-ai-af-models`：CEVA-XM4 DSP、117 层 PVANET-lite、INT16 QAT、5 个 4 MiB 模型 | G95 是否有 CEVA-XM4/AI AF 未确认，大概率无此 DSP | 模型不可搬；只作资料 |

## 1. MFASST.S5P（半按 MF 放大）

- 触发条件：`MF_DISP_MODE != 2`、`MF_LENS_MOUNTED == 0`（电子镜头已装）、
  `MF_FOCUS_MODE_VA == 2`（MF）、半按上升沿。
- 动作：复制 22 个 u32 的按键锁存包 → 清若干字节 → `pkt[8]/[9] |= 0x10`（摇杆中心按下）
  → 调 `MF_KEY_MSG_FN(0, pkt)`；60 ms 后 `pkt[8] &= ~0x10`、`pkt[11] |= 0x10` 释放。
- 安全：只在 MF；镜头未装直接跳过；卸载时释放按键。
- **对 G95 的启示**：G95 也有 MF 放大（对焦环/按键触发）。若能找到等价的
  “按键消息注入”入口，就可在半按快门时自动触发放大；否则可研究 SET/方向键事件注入。
  G95 已知 key-scan 状态位（MENU 0x10/DISP 0x40/AF-AE 0x400）与 UI 分发器
  `0x842DAF82`，但“在 key-scan 内改 ks”曾导致半按死机 → 注入必须走消息层，不能改 ks。

## 2. ABFOCUS.S5P（A/B 电动拉焦）

- 纯整数 Q15 Smoothstep `s(t)=3t²−2t³`，按时间把马达位置从 A 推到 B；
  每次发送绝对位置命令（0x1D），速度 = 步长×8（有上限，避开驱动分支清零陷阱）。
- 状态：IDLE/ARMED/MOVING/ARRIVED/ABORTED；半按快门、切 AF、镜头拔出 → 立即停止。
- 防覆盖：当前位置与上次目标差 >256 连续 2 次 → 判定被用户/相机接管 → 停止。
- 安全门：电子镜头已装 + 镜头就绪 + 预测函数为真；只在 MF 模式运行。
- **对 G95 的启示**：Lumix 镜头命令集（0x1D 绝对移动、0x22 停止）大概率同源；
  先在 G95 program/postboot1 里找“镜头命令派发”和“马达位置读取”，
  再用只读探针确认，最后才做写命令。

## 3. AI-AF 模型项目

- 目标机型 S5/S5D（Venus Engine v10 + CEVA-XM4 DSP），模型是 DSP 的 INT16 权重包，
  与 ARM 插件无关；G95 是否带 CEVA-XM4 未确认（本项目未发现 AI 主体识别菜单/模型组件）。
- 可借鉴的只有：模型打包/量化流程、评测方法、README 的组织方式；**不能把模型或地址搬到 G95**。

## 4. 下一步（G95 侧，离线优先）

1. 在 `03_program.bin` / `05_postboot1.bin` 搜镜头命令派发（命令号 0x1D/0x22、
   “LENS_CMD”类字符串、镜头就绪/已装标志）；
2. 找马达位置读取函数（返回 u16 位置、被 UI 显示或 AF 逻辑调用）；
3. 找 MF 放大的触发入口（菜单项/按键事件/显示放大函数）；
4. 以上都用**只读**探针确认后再谈写命令；写命令前必须过 FMEA（半按/拔镜头/关机/
   镜头不支持 0x1D 的降级）。
