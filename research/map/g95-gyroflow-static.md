# G95 Gyroflow 3 轴陀螺仪导出 — 静态逆向与探测设计（2026-12-21）

> 目标固件：Panasonic DC-G95（MC381）官方 V1.2（`03_program.bin`、`05_postboot1.bin`）
> 地址换算：全部经 `g95-tools/g95_addr.py` 校验（program link `+0x7FE80000`；postboot1 `+0x80000000`）。
> 状态：**静态地址已闭合，待最小只读实机采样探针实测真采样率 / 轴向符号 / 物理单位**。

---

## 0. Prior-Art 与硬件说明

- **5 轴防抖 vs 3 轴陀螺仪**：陀螺仪只测 3 个旋转角速度轴（Pitch / Yaw / Roll）；5 轴是**执行器**（机身 `BIS DRIVE/POS X1, X2, Y` + 镜头 `OIS DRIVE/POS X, Y`）。`05_postboot1.bin` 无 BIS 加速度计。导出给 Gyroflow 时应关闭 IBIS/OIS（避免机身补偿掉旋转导致过校正，除非后续额外记录残差位置）。
- **prior-art**: `research/map/g95-livend-gyro-survey.md` §2（补全反汇编与调用链，并修正一处表头偏移笔误：`OIS POS X` 位于 `0x049FAA7C`，`BIS GYRO X/Y/R` 位于 `0x049FAB60/6C/84`，原稿 `0x049FAB58` 指向 `BIS HPH Y` 的 `'BIS'` 标签）。

---

## 1. 已字节级验证的 G95 陀螺仪地址与调用链

| 符号 / 角色 | link VA | runtime VA (`g95_addr`) | 字节级证据 |
|---|---:|---:|---|
| BIS 共享内存指针基址 | RAM `0x05EC5EA8` | `0x05EC5EA8` | `ptr = [0x05EC5EA8 + 0x58]`；`03_program.bin` 12 处字面量引用（`0x042C19D0..0x042C4DB8`） |
| `GYRO_FIFO_READ`（双 `0xC0 B` 拷贝） | `0x042C3EAA` | `0x84143EAA` | **1 个 BL 调用者** `0x043D8194`；拷贝 `ptr + 0x6F4`（`0xC0 B`）与 `ptr + 0x7B4`（`0xC0 B`） |
| `GYRO_POLL_100HZ` | `0x043D8150` | `0x84258150` | **1 个 BL 调用者** `0x0425A084`（任务 `0x04259F7E`）；检查 `[0x05F9EC80+2]` bit 10、时间差 `>= 0x0A` 后调 `0x042C3EAA` |
| `GYRO_RT_READ_A`（实时 3 轴） | `0x042C441C` | `0x8414441C` | **1 个 BL 调用者** `0x043D83C0`；读 `[ptr + 0x874 / 0x878 / 0x87C]` |
| `GYRO_RT_READ_B`（校准 3 轴） | `0x042C4436` | `0x84144436` | **1 个 BL 调用者** `0x04349698`；读 `[ptr + 0x434 / 0x438 / 0x43C]` |
| `GYRO_POLL_ALT` | `0x043D83A8` | `0x842583A8` | **1 个 BL 调用者** `0x0425A0B6`（需 `0x0425A084` 返回 `1`） |
| `GYRO_CAL_SCALE`（灵敏度/极性） | `0x04349698` | `0x841C9698` | 常量 `3300.0`、`1000.0`、`64.0`；除灵敏度 `[r4+0x34/+0x36]`；`[r6+0x25E]` bit0/bit1 翻转 X/Y 极性 |
| `TICK_NOW` / `TICK_DIFF` | `0x0437863E` / `0x04378644` | `0x841F863E` / `0x841F8644` | `0x0437F3BC(1)` 读 `[0x05ECBE90[1]+4]`；差值公式 `((now - last) / 54) << 5 / 1000` |
| `REC_STATE_VA`（录像起停） | RAM `0x05ECAD00` | `0x05ECAD00` | 已有 78-caller 实证 |

### FIFO 数据排布（已反汇编确认，`0x043D81B0..0x043D81E6`）
- 两块各 `0xC0 B` = **3 轴 × 16 采样 × `i32`**，轴步长 `lsl #6` = `64 B`（`[axis][sample]` 排布，非交错）。
- 块 0（`ptr + 0x6F4`）：`0x043D81C0..CC` 直接累加 16 个 `i32` 并算方差（`16*x[i] - sum`，末位 `asr #12`）。
- 块 1（`ptr + 0x7B4`）：`0x043D81D0..E2` 右移 `asr #10` 累加，方差用 `sbfx r1, r1, #6, #22`（`asr #6`）。
- （注意：此前 `addw #0x6f4` 的另一命中 `0x04348F36` 属于 unrelated 结构体，不是 BIS。）

---

## 2. 仍需最小只读实机探针实证的 3 个未知量（禁止猜测）

1. **真实采样率与 FIFO 语义**：`0x043D816A` 比较 `TICK_DIFF >= 10` 后拷贝的 16 点是 **1600 Hz 新样本块**（每 10 ms 刷满 16 点）还是 **16 点滑动窗口/过采样**？同时用墙钟 1 秒标定 `0x04378644` 的真实单位（确认 `10` = `10 ms` 还是其它时钟）。
2. **轴序、正负号与 `deg/s` 比例 (`gscale`)**：需手持做 Pitch / Yaw / Roll 各约 90° 的单轴旋转，对照 `0x6F4` / `0x7B4` / `0x874` 解出 Gyroflow `.gcsv` 的 `orientation` 与 `gscale`。
3. **落盘策略与视频配对**：`bg_task` 在录像时已暂停 SD 卡写入（避免写卡抢占导致丢帧）。因此：
   - **探针阶段**：仅在 RAM 环形缓冲记录 10–30 s 数据，**等 `REC_STATE_VA` 1→0 停录后**再经 `LOWBUF`（`< 0x10000000`）分块写 `A:\G95GYRO.BIN`（绝不干扰 MP4 写入）。
   - **正式版**：按录制起停切分 `A:\G95GYRO\G0001.GCSV`（配时间戳 / 后续如定位到 `P110xxxx` 计数地址再自动同名配对），并附 PC 端转换脚本 `g95_gyro_to_gcsv.py`。

---

## 3. 推荐合并顺序

- 本静态文档与 `g95-film-finetune-static.md` 已并行完成。
- **插件写入 (`G95LDR.BIN`) 建议串行单变量验证**：先基于已加锁 `v13.1-zh` (`482445da…`) 推出 **`v13.2-zh`（Gyroflow 只读探测 / `.bin` 抓取）** → 实测标定 3 个未知量并跑通 Gyroflow 消抖 → 再合入正式 `.gcsv` 导出。
