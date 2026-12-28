# G95 Standard tone/colour 基底与线性 WB 字段（2026-12-10）

> 方法：只读 G95 自己的 `firmware/decoded/03_program.bin`（链接地址，文件偏移 =
> VA − 0x04000000），Thumb 反汇编 + 调用图。NOVA 的 `wb_scale3`/`lut3d.c`
> 只作结构线索；所有偏移以 G95 指令为准。**GX80 的 +0x10/+0x2E/+0x44/
> +0x4C/+0x54 不能直接套用。**

## 1. 候选线性增益字段（G95 实测；WB 未证实）

函数 `0x4343508`（`push {r4,lr}`，被 `0x4367B76` 在图像初始化里调用）：

```
0x4343510  bl 0x41f2aac          ; 取 image bank (index 0)
0x434352a  movw r4,#0x400        ; 1.0 in x1024
0x4343532  loop 8x:
0x434353c    strh r4,[r2,#0x10]  ; bank + 0x10 + 2*i  = 0x400
0x4343542  loop 8x:
0x434354e    strh r3,[r2,#0x2e]  ; bank + 0x2e + 2*i  = 0x10 的副本
0x4343552  ldrh r1,[r0,#8]; strh r1,[r0,#0x3e]
0x4343558  loop 4x:
0x4343560    ldrh r3,[r2,#0x10]!
0x4343566    strh r3,[r2,#0x34]  ; bank + 0x44 + 2*i
0x4343568    strh r3,[r2,#0x3c]  ; bank + 0x4c + 2*i
0x434356a    strh.w r3,[r2,#0x44]; bank + 0x54 + 2*i
0x4343572  loop 8x:
0x434357c    strh.w r4,[r2,#0x59c]; bank + 0x59c + 2*i = 0x400
```

### G95 字段表

| 偏移 | 大小 | 默认 | 用途（G95 证据） |
|---|---|---|---|
| `+0x10..+0x1E` | 8 × u16 | 0x400 | 主增益表（疑似 WB，**未证实**） |
| `+0x2E..+0x3C` | 8 × u16 | 0x400 | 上表的 8 个副本 |
| `+0x44..+0x4A` | 4 × u16 | 0x400 | 前 4 个的副本 |
| `+0x4C..+0x52` | 4 × u16 | 0x400 | 前 4 个的副本 |
| `+0x54..+0x5A` | 4 × u16 | 0x400 | 前 4 个的副本 |
| `+0x59C..+0x5AA` | 8 × u16 | 0x400 | 另一组 8 个默认增益 |
| `+0x08` | u16 | 0 | 由 `0x434352e` 清零，`+0x3E` 复制它 |

### 1.1 Setter 搜索（2026-12-10）：ARM 程序内没有实际 WB setter

- 逐个扫描调用 image bank getter `0x41F2AAC` 的函数：写
  `+0x10..+0x1E` 的只有三类“同一值写满”的默认/复位路径：
  - `0x4343508`：8×0x400，并复制到 `+0x2E/+0x44/+0x4C/+0x54`；
  - `0x41FA626`：同一 r2 写 8 个（另一 unit/bank）；
  - `0x4343298`：同一 r0 写 6+5 个（另一 unit/bank）。
- 唯一“多源寄存器”写入 `0x41D257A` 不是 WB：它从 `0x432DB84` 取 4 个
  u32，拆成 4×4 u16，循环 `0x3C` 次（60×16 u16 的**表展开**）。
- PSM 二进制有 `whitebalance`/`AWB` 字符串（`rootfs2_extract/psm`）；
  WB 设置走 PSM/成像子系统。G95 更新镜像不含成像子系统固件
  （`still-jpeg-pipeline.md` §2.4）。
- **结论**：这 8 个字段是**默认增益表**；实际 WB 增益/通道顺序不在可
  分析的 ARM 程序里。**不能确认 B,Gb,Gr,R 或“4 CFA ×2 单元”**；
  `wb_scale3` 不能按 GX80 的 4 增益偏移直接移植。Film WB 暂缓。

**和 GX80 的差别**：GX80 `wb_scale3` 是 4 个增益写 `+0x10/+0x2E/+0x44`
（并从 `+0x4C/+0x52` 取 pristine 副本）；G95 是 **8 个候选增益（WB 未证实）**
`+0x10..+0x1E`，再复制到 `+0x2E..+0x3C`，前 4 个复制到
`+0x44/+0x4C/+0x54`，另外还有 `+0x59C..+0x5AA` 的第二组 8 个。
**不能把 `wb_scale3` 的 4 增益偏移直接搬过来。**

**尚未确认（不猜）**：8 个增益的通道顺序/含义（4 CFA × 2 组？），以及
非默认的实际 WB setter 函数；下一步找写 `+0x10..+0x1E` 的非 0x400 路径。

## 2. Standard tone/colour 基底

### 2.1 style 应用入口（默认 = index 0）

`0x434358C`（被 `0x4367B80` 调用，`r0=0`、`r1=[r5+0xC]`、`r2=bank`）：

```
0x4343594  bl 0x41f2aac          ; image bank
0x434359e  bl 0x41d1670          ; resolve style record (r0 = 0 => default)
0x43435a2  ldr r0,[sp]           ; style record
0x43435a6  ldr r1,[r0,#8]        ; tone field
0x43435aa  bl 0x43438a4          ; write tone flags
0x43435b2  ldr r1,[r0,#0xC]      ; colour field
0x43435b6  bl 0x433f5f8          ; write colour flags
```

- `0x41D1670` 先 `bl 0x43042C4`（style 表查找）和 `bl 0x4304572`
  （style 参数），再 `bl 0x436DF92` 取记录。
- `0x43042C4`：style 表基址 `0x06318FE4`（RAM 指针表）；
  `0x43042D0` 的默认表基址 `0x46C5654`；
  `0x43046F4` 是 12 字节矩阵表（0x46C5600/0x46C5770/0x46C5572/
  0x46C53C8…）。
- 调用者 `0x4367B5C` 传 `r0=0`，所以 **style 表 index 0 = 调用者默认
  style**；名字是否叫 “Standard”、index 0 的精确记录/矩阵，**静态未证实**
  （见 §2.4）。

### 2.2 tone/colour 标志写入

`0x43438A4`（tone 标志，来自 style record +8）：

```
0x43438aa  add.w r0,r0,#0x33c
0x43438ae  str r2,[r0]           ; bank+0x33C = u32
0x43438b0  and r2,r1,#1
0x43438b4  strh r2,[r0,#4]       ; bank+0x340 bit0
0x43438b6  ubfx r1,r1,#1,#1
0x43438ba  strh r1,[r0,#6]       ; bank+0x342 bit1
```

`0x433F5F8`（colour 标志，来自 style record +0xC）：

```
0x433f602  str r2,[r0,#0x7c4]
0x433f606  str r2,[r0,#0x7d4]
0x433f60a  add r0,r0,#0x7c8
0x433f616  str r3,[r0]           ; +0x7C8
0x433f620  strd r3,r2,[r0,#4]    ; +0x7CC/+0x7D0
0x433f628  strh r2,[r0,#0x10]    ; +0x7D8
0x433f62e  strh r1,[r0,#0x12]    ; +0x7DA
```

### 2.3 图像 job 使用的 tone/colour 记录

`0x41F940A` / `0x41FA022`（image job 命令组装）读取并复制：

- `bank+0x578`（0x18 字节），`bank+0x57C`/`+0x580`；
- `bank+0x964`、`bank+0x988`、`bank+0xA68`（指向 0x24/0xE0 字节块）；
- `bank+0xA8C` 的 u16 字段。

这些是 G95 图像 job 实际送硬件的 tone/colour 记录入口；不是 GX80 的
`+0x5C/+0x68/+0x800`。

### 2.4 Style 表 RAM 0x06318FE4 的初始化（2026-12-10）

- 代码里只有两个引用：
  - `0x43042C4`：`ldr r1,[pc,#0x3c]` → `0x06318FE4`；
    `ldr r0,[r1 + index*4]`（getter）；
  - `0x430471C`：`ldr r1,[pc,#0x88]` → `0x06318FE4`；读前 12 字节到输出
    （reader，不写）。
- **没有 ARM 写入/初始化代码**：`0x06318FE4` 是运行时/PSM/成像缓存；
  精确的 index 0 指针/数据不能静态确定。
- 静态候选（只作数据，不作结论）：
  - `0x43042D0` 默认表基址 `0x46C5654`（16 个 float）；
    前 16 words：`3f3f2f11 3ee5a1dc 3df9722c bdbc44b5 be0dd723
    bd858d23 3cefcd4d 3d8b20fa 3d228e07 bc5c5185 bd2f079d
    bcefaf9b 3bdb12f6 3cdeb964 3ca2158f 3c2dd840`；
  - `0x4304310` 12 字节矩阵表 `0x46C5600`/`0x46C5770`/`0x46C5572`/
    `0x46C53C8`；`0x46C5600` 前 16 words：`3c90c403 3c561fbd
    3c22c6df 3ba8956f 3f800000 3f5e0f4f 3f09bce2 3e311007
    bd97a418 be1024d5 bd96d36c 3cc246fd 3d8a837d 3d2da2e3
    bc355212 bd2dc18a`；
  - `0x43042F4` 指针池：`0x46C5572`/`0x46C54E4`/`0x5ECE5E8`/
    `0x46C5D64`/`0x46C53C8`/`0x46C5654`；
  - `0x436DF92` 的 style/look 表：`0x46CB0D0`（16 B 项）/
    `0x46CAF38`（12 B 项）；这些项是 packed float/参数，
    `+8/+0xC` **不是已证实的指针**。
- 结论：**index 0 = 调用者默认 style**（`r0=0`），但名字是否叫
  Standard、以及 index 0 的精确矩阵/记录，**静态不能确认**；
  不把任何候选硬叫 Standard。

### 2.5 tone/colour 记录 0x18/0x24/0xE0 布局（2026-12-10）

复制/消费路径：

- `0x41FA022`：`bank+0x578` 0x18 → stack；`bank` 前 0x24；读
  `+0x57C/+0x580`，随后清零 `+0x57C/+0x580`（和 `+0x414`）。
- `0x41F940A`：`bank+0x964` 0x24、`+0x988` 0xE0、`+0xA68` 0x24 →
  命令缓冲。
- `0x41DC598`：读 `+0x964`/`+0x578` 等的 `+4/+8`，打包 0x2C 输出。
- `0x41DC13A`：消费/清零 `+0x57C/+0x580/+0x414`。
- `0x41FA626`：reset `+0x988` 的 `+0x08..+0x24`（u16）、`+0x28..+0x38`
  （u32）、`+0x3C=0x3FF`、`+0x3E=0x400`、`+0x40..+0x4A`（0）；
  reset `+0xA68` 的 `+0x04..+0x16`（u16）。

字段布局（偏移/宽度，**不含语义名**）：

| 块 | 大小 | 布局（G95 指令证据） |
|---|---|---|
| `+0x578` | 0x18 | +0x00 u32 指针/flag；+0x04/+0x06/+0x08/+0x0A/+0x0C/+0x0E/+0x10/+0x12/+0x14/+0x16 十个 u16。Apply `0x41D61A2` 用 +0x04/+0x08 的位、+0x0C..+0x16 的值写硬件全局；`+0x57C/+0x580` 是 +0x04/+0x08 的 u32 |
| `+0x964` | 0x24 | +0x00 u32 指针/flag；+0x04/+0x08 被 getter 读；图像 job 整块 0x24 复制。**不是已证实的 3×3 矩阵** |
| `+0x988` | 0xE0 | +0x00..+0x07 头；+0x08..+0x24 u16、+0x28..+0x38 u32、+0x3C=0x3FF、+0x3E=0x400、+0x40..+0x4A 被 reset；整块 0xE0 复制。**表头+字段，不是已证实的平铺表** |
| `+0xA68` | 0x24 | +0x00..+0x03 头；+0x04..+0x16 十个 u16 被 reset；整块 0x24 复制；`+0xA8C` 之后的 u16 是另一个记录（`0x41F97B6` 读 +0xA/+0xC/+0xE） |
| `+0x590` | 复合 | `0x41D626E`：+0x00 指针；+0x04/+0x08/+0x1C/+0x1E/+0x20/+0x24/+0x28/+0x9A/+0x9C 字段；+0xC..+0x1A 8×u16、+0x2A.. 7×8B 位域；写硬件全局。**指针+字段+表**，不是平铺矩阵 |

**未确认（不猜）**：字段语义名（对比/饱和/矩阵行等）不在 ARM；apply
只把它们映射到硬件全局，最终由成像硬件解释。`0x18/0x24/0xE0` 不能
按名字硬叫“tone/colour 矩阵”。

## 3. 结论与未完成

**已确认（G95 指令证据）**：

- 候选增益表：`+0x10..+0x1E` 8×u16，默认 0x400；副本 `+0x2E..+0x3C`；
  前 4 副本 `+0x44/+0x4C/+0x54`；第二组 `+0x59C..+0x5AA`。
  **只有默认/复位写入者**；实际 WB setter 不在 ARM 程序。
- 默认 style = style 表 index 0（调用者 `r0=0`）；名字/精确记录未证实；
  tone/colour 标志字段 `+0x33C` 和 `+0x7C4..+0x7DA`；图像 job 记录
  `+0x578/+0x964/+0x988/+0xA68/+0xA8C`。

**未确认（下一步，不猜）**：

1. **WB**：实际 setter/通道顺序不在 ARM；WB 设置在 PSM/成像子系统；
   Film WB 暂缓。要确认只能做只读 WB 实验（改 WB 后读 image bank）或
   成像子系统固件 RE——都不在当前硬件测试计划内。
2. style 表 RAM 0x06318FE4：静态只有读、无写/初始化；运行时/PSM/
   成像缓存；index 0 的精确矩阵/记录不能静态确认（静态候选：
   0x46C5654 默认表、0x46C5600 等）。
3. tone/colour 记录：偏移/宽度/复制/reset 已确认（§2.5）；语义名/矩阵行
   不在 ARM，apply 写硬件全局；不硬叫矩阵。

## 4. 复现

```python
# 0x4343508 默认 WB（8×0x400 + 副本）
# 0x43438A4/0x433F5F8 tone/colour 标志
# 0x41F940A/0x41FA022 图像 job 记录
# 0x43042C4/0x43042D0 style 表查找
# setter 搜索：callgraph callers['0x41f2aac'] → 逐个函数扫 strh 到
#   +0x10..+0x1E/+0x2E..+0x3C/+0x44..+0x5A；只有同值默认写入
# 0x41D257A 是 60×16 u16 表展开，不是 WB
# PSM strings: archive/experiments/rootfs2_extract/psm → whitebalance/AWB
# style RAM 0x06318FE4：只有 0x43042C4 getter + 0x430471C reader；
#   无写/初始化；静态候选 0x46C5654、0x46C5600…、0x46CB0D0/0x46CAF38
# tone/colour：0x41FA022/0x41F940A 复制；0x41DC598 getter；
#   0x41DC13A 消费；0x41FA626 reset；0x41D61A2 apply(+0x578)；
#   0x41D626E parser(+0x590)
```

文件偏移 = 链接地址 − 0x04000000；Thumb 反汇编；调用图见
`research/map/callgraph.json`。
