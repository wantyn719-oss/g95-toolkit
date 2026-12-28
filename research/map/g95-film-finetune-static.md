# G95 高画质胶片微调（色调 / 8 通道 HSL / 颗粒 / LUT 拟合）— 静态逆向与架构设计（2026-12-21）

> 目标固件：Panasonic DC-G95（MC381）官方 V1.2（`03_program.bin`、`05_postboot1.bin`）
> 地址换算：全部经 `g95-tools/g95_addr.py` 校验（program link `+0x7FE80000`；common `+0x80000000`）。
> 状态：**核心引擎地址全部字节级确认（与 GX80 `pstyle.c` / `g9grain.c` 完全同源）**；`C-Log1` 已按用户确认永久取消（G95 原厂自带真 `V-Log L`）。

---

## 0. Prior-Art 记录（铁律 0）

- **prior-art: `third_party/repos/nova/developer/src/pstyle.c`**（GX80 v1.2 `dayPSTYLE`）：
  - 45 行 × `0x18 B` 色调描述符表 + 42 B 曲线记录（双缓冲指针翻转绕过缓存相等检查）+ `0x13E B` 色彩家族表（8 通道 HSL / 矩阵 / 饱和度）。
- **prior-art: `third_party/repos/nova/developer/src/grain.c` & `g9grain.c`**（GX80 v1.2 `eveGRAIN` / `G9G`）：
  - 原生粗糙黑白颗粒权重表 `{0xC0, 0xA0, 0x80, 0x60, 0x40}`；
  - `g9grain.c` 在 `blend` 调用点挂钩，利用 **G9 3×3 卷积核 + 亮度加权包络 `{64, 68, 115, 100, 64}`**（高光/暗部干净、中间调有机银盐颗粒，约 `8.3 KiB` 静态工作区）直接处理静态 JPEG Y 平面——画质远优于平铺噪点。
- **prior-art: `third_party/repos/nova/developer/tools/cube2gx3.py`**（`fit_table()`）：
  - 相比点采样，使用 `25³` 密集 RGB 网格最小二乘 + 主动集边界拟合 + 精确硬件节点比例（`63 → 255`，非 `252`），可显著降低 `9³` 6-bit 硬件 LUT 在肤色/渐变区的量化误差。

---

## 1. 已字节级验证的 G95 原生引擎地址

### 1.1 Photo Style 色调曲线表与 8 通道色彩家族表（`pstyle`）

| 符号 / 角色 | link VA | common VA | runtime VA (`g95_addr`) | 字节级证据 |
|---|---:|---:|---:|---|
| `PS_DESC_TABLE`（色调描述符表） | `0x04673C50` | `0x044F3C50` | `0x844F3C50` | 59 行（`0x00..0x3A`）× `0x18 B` = `0x588 B`；前 45 行 `id == row` 45/45 吻合；字面量引用于 `0x04185C50` |
| `PS_TONE_RECS`（42 B 曲线记录） | `0x0467346E..0x04673C24` | `0x044F346E..0x044F3C24` | `0x844F346E..0x844F3C24` | 43 条唯一记录，每条精确 `0x2A = 42 B` |
| `PS_FAMILY_TABLE`（色彩家族 / 8 通道 HSL） | `0x046741D8` | `0x044F41D8` | `0x844F41D8` | 紧接描述符表之后（`0x04673C50 + 59×0x18`）；**11 族（`fam 0..10`）× `0x13E B`**；`+0x20`/`+0x32` 与 GX80 `rom_fam` 签名逐字节吻合；字面量引用于 `0x0433C910/D140/EAB0/F2F4/F76C/FFA8` |
| 描述符读取函数 | `0x04185AF6` | — | `0x84005AF6` | 被 `0x04184FF8`（`0x04184FEC`）调用；含 `[0x03F15000+0x1F4]` 覆盖检查 |
| 色调刷新上层入口 | `0x04185A4C` | — | `0x84005A4C` | 被 `0x04346AD8 / B02 / B34 / B46 / EBE` 调用 |
| 色彩家族寄存器构建器 | `0x0433C724..0x0433FFxx` | — | `0x841BC724..` | 读取 `0x044F41D8` 并写入 `[0x061584E8+0xAAA..]` 等寄存器镜像 |

- **待补 1 轮细节（实现前）**：锁定 G95 的 `PS_REQUEST` / `PS_SETTINGS` / `PS_HOLDER` RAM 基址（对标 `0x04346AC0` 附近 `[0x06392DA8+0xF1D]` 与 `0x03F15000`），以及 11 个家族的准确风格映射表与 `0x13E B` 内 8 通道 HSL 偏移。

### 1.2 胶片颗粒阶段（原生粗糙黑白 + G9-style 有机颗粒）

| 符号 / 角色 | link VA | runtime VA (`g95_addr`) | 字节级证据 |
|---|---:|---:|---|
| 颗粒 Worker 函数入口 | `0x041D3C9E` | `0x84053C9E` | 拷贝 `0x58 B` 请求到 `sp+0x1AC` |
| **G9G 精确 `BL` 钩子点** | **`0x041D4126`** | **`0x84054126`** | 原指令 **`00 f0 78 f8`**（`bl 0x041D421A`），`r0 = sp+0x2E8` 拷贝自 `sp+0x1AC`（`rq - 0x13C`），与 GX80 `g9grain.c` `0x000E3B52` **完全同构** |
| 原生 Blend Worker | `0x041D421A` | `0x8405421A` | 读 `[r0+0x50]`（`0..4`），查权重表后返回 `1` |
| 原生颗粒权重表 | link `0x0475843A` / comm `0x045D843A` | `0x845D843A` | `u16[5] = {0xC0, 0xA0, 0x80, 0x60, 0x40}` |
| IPC 颗粒调用 | `0x042077DC` | `0x840877DC` | `IPC 0x8101 / 0x8102`（3 调用点：`0x041D4284 / 0x041FA59C / 0x04226C50`） |

- **待补 1 轮细节**：确认触发 `0x041D4106` `[sp+0x1E4]` 的请求构建器标志位（候选 `0x041F26E6` / `0x041F2708` 的 `ldrd [r0, #0x78]`），以便在不开启粗糙黑白的情况下对普通彩色照片注入 `g9grain` 有机颗粒（并确认仅影响静态 JPEG、不碰 RAW）。

### 1.3 `05_postboot1.bin` 已确认的原生微调字段字符串
- `M_FILMMODE_ADJ_{GRAIN_EFFECT, FILTER, CHROMA_PHASE, SATURATION, CONTRAST}`
- `ucHilightShadow_{Shadow, Hilight}`、`ucIContrast`
- `M_RAW_DEVELOPMENT_EFFECT_{SHARP, NR, GRAIN, CONTRAST, HILIGHT, SHADOW, ...}`

---

## 2. 两条并行无冲突的画质升级路线

### 路线 B1（纯离线 PC 工具，**不改 `G95LDR.BIN`，可立刻与 Gyroflow 并行**）
- 升级 [g95_lut_pack.py](file:///c:/g95/g95-tools/g95_lut_pack.py) 输出更高质量的 `G95LUTS.BIN`：
  1. 移植 `cube2gx3.py` 的 `fit_table()`（`25³` 最小二乘 + 主动集约束 + `code_to_v6` 精确 `63 → 255`）；
  2. `.cube` 采样由三线性升级为**四面体插值（tetrahedral）**，减少色相扭曲；
  3. 预留色卡校准开关（后续实拍验证 G95 管线是 BT.601 还是 BT.709）。
- 与 `v13.1-zh` 插件 100% 兼容，随时独立生成对比测试。

### 路线 B2（插件端微调引擎 + `DATA_OFF` 迁移）
- **前置步骤**：`v13.1-zh` 的 `DATA_OFF` (`0x5C88..0x7E88`) 仅剩 **`288 B`**，而 `RESERVE` (`0x8948..0xEE60`) 有 **`25,896 B`** 空闲（120 KiB 字库低位空白区也还剩 `85,760 B` ≈ 591 个新汉字）。
- **步骤顺序**：
  1. 先把 `DATA_OFF` 整体迁移进 `RESERVE`（一次性留足 16 KiB 字符串区，原 `8.7 KiB` `DATA_OFF` 洞可回收给代码）；
  2. 补齐 `PS_REQUEST/HOLDER`、`0x13E B` 8 通道 HSL 偏移与 `[sp+0x1E4]` 颗粒开关字节验证；
  3. 在插件端实现「胶片配方微调」：**LUT 强度 + 对比度/高光/阴影 (Tone) + 8 通道 HSL 偏移 + G9-style 亮度加权银盐颗粒**（可存 `G95CFG` / JSON 配方理念参考 `lumix-s5-all-in-one`）。
