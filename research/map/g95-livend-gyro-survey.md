# G95 新功能静态逆向调研：机内真·Live ND & Gyroflow 陀螺仪导出

> 日期：2026-12-20 | 目标固件：Panasonic DC-G95 (MC381) 官方 V1.2（`03_program.bin`、`05_postboot1.bin`）
> 地址换算：全部遵循 `g95-tools/g95_addr.py`（program link `0x04000000+off` → runtime `+0x7FE80000`；postboot1 `0x047F0000+off` → runtime `+0x80000000`）。

---

## 0. Prior-Art 记录（铁律 0）

- **prior-art: `Elaina0510/nova` (`ui-fav-recent-perf`, commit `8489b5c2`..`380543f2`, PR #29)**
  - 源码：`developer/src/expo.c`（§4 `Live ND (Multi Exp.)`）、`developer/src/stillfx.inc`、`developer/src/g9grain.c`、`developer/src/snap.c`、`developer/src/lutc.c`、`docs/building-gx85-og169.md`。
  - **核心突破（GX85 v1.3 实机验证稳定）**：松下原厂「多重曝光（Multiple Exposure）+ 自动增益（Auto Gain）」底层使用 Q10 动态滑动平均 + 乒乓双缓冲，**没有任何 4 张上限**；原厂仅用 1 字节 RAM 上限（GX85 `S_BASE + 0xFF = 0x01F601C7`）限制为 `1..4`。仅在进入多重曝光时将该字节改为 `4/8/16/32/64`（ND4–ND64），退出时恢复，再可选通过 UI 回调自动确认 `Next` + 触发快门 + 拍满 `Exit`，中途按任意物理按键立即中止。
  - **附带印证**：`docs/building-gx85-og169.md` 独立测出 GX85 Venus 9 干净上限 ~`307 Mpx/s`（`4592×2584@24p = 285 Mpx/s` 稳过），与我们在 G95 实机测出的 ~`300 Mpx/s`（`4608×2592@25p = 298.6 Mpx/s` PASS、`@30p = 358.0 Mpx/s` 紫屏）完全一致。
  - **不盲搬项评估**：`stillfx.inc` / `g9grain.c` / `snap.c` 均为 2026-12-15~19 刚写的快速迭代实验代码；`C-Log 1` 与重度 `8-band HSL` 受限于松下老机身 `9×9×9` 6-bit LUT 硬件精度（且 G95 原厂已有真 V-Log L），暂不优先搬运。
- **prior-art: `Lucas-Qh-Lai/lumix-s5-all-in-one` (`v1.2.0-beta`, 2026-12-20)**
  - S5 专属硬件不可搬：CEVA-XM4 AI 对焦芯片、CDU 33³ 12-bit LUT、全画幅 6K / 10-bit / 96MP。
  - 可借鉴纯软件思路：AB 点电动拉焦（用户两支镜头 `H-FS12032` 12-32mm & `H-HS35100` 35-100mm f/2.8 均有电子 AF 马达）、回放高倍放大/批量删图、对焦点放大。
- **prior-art: `doubleloves/lumix-s5m2x-research` (B 站 UP 主 `醒目不醒目`)**
  - S5M2X SD 卡“越快越卡”系新一代 Linux 4.19 `sdd.ko` 8 字节协商 Bug，与 G95 RTOS 单槽体系不同。

---

## 1. 新功能 ①：G95 机内真·Live ND（原厂多重曝光硬件引擎）— **100% 实锤可行**

### 1.1 字节级已证实的 G95 多重曝光硬件引擎（`03_program.bin`）

| 符号 / 角色 | program link VA | runtime VA (`g95_addr`) | 字节级证据 |
|---|---:|---:|---|
| `ME_STATE` 结构体 | RAM `0x0631D8C0` | `0x0631D8C0` | `[+0x00]` `u16 n`（已拍张数）；`[+0x04]` `u32 active`；`[+0x2C]` `u32 auto_gain`（0=OFF, !=0=ON） |
| **Q10 动态自动增益计算** | `0x0438B568` | `0x8420B568` | `ldrh r2, [r0]`（`n`）；`movw r0, #0x400`；`lsls r1, r2, #1`；`udiv r0, r0, r1`（`gain_new = 1024/(2n)`）；`lsls r1, r2, #11`；`adds r2, #1`；`udiv r1, r1, r2`（`gain_acc = 2048n/(n+1)`）；**纯动态 `UDIV`，零 4 张上限！** |
| **硬件混合权重寄存器写入** | `0x043BDC7E` | `0x8423DC7E` | `strh.w r0, [r2, #0x38c]`；`strh.w r1, [r2, #0x38e]`；`bx lr` — 直接写 Venus 9 硬件混合增益 |
| **乒乓双缓冲切换** | `0x0438ADCE` | `0x8420ADCE` | `subs r1, r0, #1`；`(n-1) % 2` — 仅使用 2 个乒乓缓冲，**无 4 帧固定数组上限！** |
| 合成保存（Exit） | `0x0438ADAC` | `0x8420ADAC` | 读取 `ME_STATE` 并完成乒乓合成 |
| 重拍（Retake） | `0x0438AE38` / `0x0438AE6A` | `0x8420AE38` / `0x8420AE6A` | `[ME_STATE+0] -= 1` 并释放上一帧 |
| 步骤分发器 | `0x0438B502` | `0x8420B502` | 按状态码分发启动/混合/完成 |
| 启动配置写入 | `0x0438B6B4` | `0x8420B6B4` | 写入 `0x05ECED34` 等配置结构 |

### 1.2 待补齐的最后 4 个 UI/设置层地址（v13.0-zh 实现前置）
1. `ME_LIMIT_RAM`：多重曝光目标张数（1..4 字节），验证写入 `4/8/16/32/64` 后原厂多重曝光提示与结束判定自然延展。
2. `ME_UI_ACTIVE` / `ME_UI_COUNT`：UI 层多重曝光运行中标志与当前张数（对照 `ME_STATE 0x0631D8C0`）。
3. `ME_PROMPT_FLAG`：每拍完一张弹出「下一张 / 重拍 / 退出」提示框时的 RAM 标志。
4. 自动连拍 UI 触发路径：`Next` 确认、`Exit` 确认、快门全按触发（及按任意物理按键立即中止保护）。

---

## 2. 新功能 ②：G95 机内陀螺仪数据导出给 Gyroflow — **100% 实锤可行**

### 2.1 字节级已证实的 G95 五轴防抖（BIS）陀螺仪通道（`03_program.bin` / `05_postboot1.bin`）

| 符号 / 角色 | program link VA | runtime VA (`g95_addr`) | 字节级证据 |
|---|---:|---:|---|
| BIS 共享内存控制指针 | RAM `0x05EC5EA8` | `0x05EC5EA8` | `ptr = [0x05EC5EA8 + 0x58]` 指向 IBIS DSP 共享内存基址 |
| **高频 3 轴陀螺仪 FIFO 读取** | `0x042C3EAA` | `0x84143EAA` | 从 `ptr + 0x6F4` 拷贝 `0xC0` B（3 轴 × 16 采样 × `i32` = 192 B）与 `ptr + 0x7B4` 拷贝 `0xC0` B |
| 3 轴实时值 / 状态读取 | `0x042C441C` / `0x042C4436` | `0x8414441C` / `0x84144436` | 读取 `ptr + 0x874/878/87C` 与 `ptr + 0x434/438/43C` |
| **100 Hz 实时陀螺仪轮询** | `0x043D8150` / `0x043D83A8` | `0x84258150` / `0x842583A8` | 由 `0x0425A084` / `0x0425A0B6` 驱动，检查时钟间隔 `>= 10 ms`（`0x0A`）后调 `0x042C3EAA` 拉取 16 点队列 |
| 原厂出厂校准日志器 | `0x0434E742..0x0434E82E` | `0x841CE742..0x841CE82E` | 收集 `0x4B0`（1200）条 × `0x60` B 样本，按 9×`%08lx` 格式写 `A:\gyro_yaw.txt` / `A:\gyro_pit.txt` |
| `05_postboot1.bin` 符号表 | `0x049FAB58..0x049FAC00` | `0x849FAB58..0x849FAC00` | `BIS GYRO X/Y/R`、`OIS GYRO X/Y/R`、`BIS DRIVE X1/X2/Y`、`BIS POS X1/X2/Y` |

### 2.2 v13.1-zh 实现路线
- 挂钩录像起停标志（已有 78-caller 实证 `REC_STATE_VA = 0x05ECAD00`）+ 同步拉取 `0x042C3EAA` 或 `0x05EC5EA8` 3 轴陀螺仪缓冲，低缓冲（`< 0x10000000`）分块流式写 SD 卡 `.gcsv` 文件，直接兼容免费开源 **Gyroflow**。
