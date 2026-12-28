# G95 显示/OSD/swap 静态定位（2026-12-11）

> 只读静态结论。地址：代码 link = `0x04000000 + offset`；
> 数据指针/跨组件调用 = PA `0x03E80000 + offset`（这次的关键纠正）。
> 运行时换算用 `g95_addr.py`，不要手算。

## 1. 地址族纠正

- program 代码 link VA：`0x04000000 + off`。
- program 数据指针、postboot1 调 program 的跨组件地址：
  **PA `0x03E80000 + off`**。
- 证据：`AVIO_PLANE_SetOsdDisplaySource` 的格式串在文件
  `0x5ED2F4`，link 函数 `0x041C8D2A` 的 literal 是 `0x0446D2F4`
  = `0x03E80000 + 0x5ED2F4`；postboot1 用 `bl 0x04048CFA`
  （= PA）调它，而不是 link `0x041C8CFA`。

## 2. AVIO plane source（菜单真正该画的地方）

### SetOsdDisplaySource

| 项 | 值 |
|---|---|
| link 入口 | `0x041C8CFA` |
| PA 入口（postboot1 调用） | `0x04048CFA` |
| 日志格式串 | 文件 `0x5ED2F4` / PA `0x0446D2F4` |
| core apply | `0x041C8942`；lock `0x041C8908` / unlock `0x041C94B6` |
| AVIO 命令 stub | `0x0432AF6E`，命令常量 `0x0A8C` |

描述符（r4）：

| 偏移 | 含义 |
|---|---|
| +0x00 | out（输出 index） |
| +0x04 | layer（plane id） |
| +0x08 | addr（scanout buffer 地址，bus/PA 形式） |
| +0x0C | stride（字节，`(stride+0x3F)>>6` 使用） |
| +0x10/+0x14 | h / v |
| +0x18/+0x1C | hsize / vsize |
| +0x20/+0x24 | hz / vz |
| +0x28 | mode/flag |

shadow：基址 `0x05F910B4`；每 output 0x40 B 记录
`0x05F910C0 + out*0x40`；output 5 特殊记录 `0x05F91140`；
锁字 `0x60000 + out*0x40`（ldrex/strex，IRQ off）。

### SetGfxDisplaySource

- link `0x041C8FCC` / PA `0x04048FCC`；
- 日志格式串文件 `0x5ED360` / PA `0x0446D360`；
- 描述符与 SetOsd 同基布局，另有 area 处理。

### postboot1 调用点

| 调用点 | 目标 | 含义 |
|---|---|---|
| `0x04837848` | `bl 0x04048CFA` | SetOsd plane |
| `0x0483673E` | `bl 0x04048FCC` | SetGfx plane |

SetOsd wrapper `0x048377AC`（caller `0x04835B14`）填描述符：
buffer 地址从 `[r2]` 经 bus 地址转换
（`0x10000000/0x20000000/0x40000000/0x80000000` 映射）；
stride 从 `[r2+0xC]`；几何从 `[r3+...]`。

Plane 描述符表：`0x07F9F920`，每 (out,layer) 0x14 B：
`+0 buf0 / +4 buf1 / +8 u16 w / +0xA u16 h / +0xC u32 stride`；
双击缓冲 flip `0x04837898`；示例几何 360×480（`0x168×0x1E0`）。

## 3. Visibility / overlay mask

| 项 | 地址 |
|---|---|
| SetVisibility | `0x041CFD62`（字符串 `0x041CFFF8`） |
| GetVisibility | `0x041CFEFE` |
| applier（mask byte → vendor record） | `0x041CFB8A` |
| register-mask clear | `0x041CFFBC`，锁 id 0x13 |
| area setters | `0x041CFE38` / `0x041CFE86` |
| mask 记录表 | `0x05F91084 + key*15 + index` |
| applier byte 表 | `0x05EC52E4 + out` |
| visibility 锁 | `0x604C0`（`0x60000 + 0x13*0x40`） |

applier 位：bit7 master、bit5/4/2/1/0 分别写 record
`[sp+8]/[sp+4]/[sp+18]/[sp+14]/[sp+10]`；bit3/6 走另一支。
GX80 NOVA 的 visibility applier 也用锁 id 0x13；G95 同样是 0x604C0，
这是强对应证据。

## 4. UI/EGL surface 与 swap

- UI 显示状态结构：`0x07E67C84`（literal `0x048F1A28`/`0x048F1B8C`）
  - `+0x00` EGLDisplay；`+0x0C` EGLSurface；`+0x1C` DMP surface；
  - `+0x20` display/mode index；`+0x28` mode arg。
- 显示打开：`0x048F165E`；`eglGetDisplay 0x0490E260`、
  native surface `0x0491857A`、`eglChooseConfig 0x0490E88A`、
  `eglCreateWindowSurface 0x0490F1B6`、`eglBindAPI 0x0490F814`。
- surface 默认 **1024×768**（0x400×0x300）；format 0x1C →
  DMP internal 6 → **两平面 YUV semiplanar**（medium-high）。
- DMP surface 描述符 0x38 B：`+0 "DWD\0"`、`+0xA w`、`+0xC h`、
  `+0xE stride`、`+0x10 format`、`+0x18/+0x1C/+0x20/+0x24` 平面指针、
  `+0x2C size`、`+0x30/+0x32` aligned w/h。
- EGL 导出表 `0x04BCB7A4`；`eglSwapBuffers` 名 `0x04B5335A` →
  impl `0x049111AA`。
- UI present 包装 `0x048F1AD0`（唯一 caller `0x048EED5A`）：
  `eglSwapBuffers(display=[0x07E67C84], surface=[0x07E67C84+0xC])`，
  写统计环 `0x07FCA3B4`，再调 `0x048DE5E2`/`0x04917B94`/`0x04917D46`。
  这是 G95 最接近 NOVA `0x964408` 的 swap funnel。
- 播放/缩略图 present：`0x048DE41E` / 包装 `0x048DE420`。

## 5. osdover / osddata

- `19_osdover.bin` 开头 `FDL Font`，7 个字体头，是 OSD 字体/资源容器；
- `20_osddata.bin` 是整数/浮点表，不是 framebuffer；
- program 里有 FDL 字体/文本渲染代码（`0x0419B600..`），不是扫描缓冲。

## 6. 负结果

- GX80 的 OSD0 `0x0564cd00` / OSD1 `0x059d0d00`、stride 5120、
  `0xRRGGBBAA`、720×480 **不适用于 G95**；
- G95 没有静态固定的一对 OSD 缓冲地址；走运行时 plane 描述符
  `0x07F9F920` 和 DMP surface；
- `SetOsd/SetGfx` 在 program 内没有直接 link-VA `bl` 调用者，
  只有 postboot1 的 PA 调用；不要因此认为它们没用；
- `osdover/osddata` 的目标地址（`0x1E40000`/`0x2720000`）没有被
  program 直接引用，是组件/rootfs 加载机制。

## 7. 对最小菜单的意义

**不要直接写 EGL/DMP UI surface**：它是 GPU 所有、1024×768、
很可能是 YUV 半平面；写 RGBA 会破坏实时画面。

正确路径：
1. 用 `AVIO_PLANE_SetOsdDisplaySource`（PA `0x04048CFA`）或
   `SetGfx`（PA `0x04048FCC`）设置一个 OSD/GFX plane 的 scanout buffer；
2. 用 `SetVisibility` / applier 控制 plane 可见性；
3. 菜单渲染到自己的 buffer（或 AVIO 提供的 plane buffer），
   在 present funnel（`0x048F1AD0`/`0x049111AA`）前后做冻结/交还；
4. 先在 PC/Unicorn 模拟，最后只读实机确认 `0x07E67C84+0x1C` 的
   DMP surface、`0x05F91084`、`0x07F9F920` 的 buffer/stride/format。

## 8. 只读实机探针（未来，需授权）

- 读 `0x07E67C84` 16 dwords；解引用 `+0x1C` 读 0x38 B DMP surface；
- 读 `0x05F91084`（0x30 B）、`0x05F910C0`（2×0x40）、
  `0x05EC52E4`（0x30 B）、`0x07F9F920`（4×0x14 B）；
- 在回放/DISP/菜单开关前后对比；
- 读 `0x604C0` 确认 visibility 锁活动。
