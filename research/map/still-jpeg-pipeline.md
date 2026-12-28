# 静图/JPEG 管线与 LUT 接入点审计（2026-12-08）

> 问题：G95 的静图 JPEG 在哪里编码？能否在 SD 插件/RTOS hook 路径上插入
> 3D LUT（富士胶片效果）？
> 结论：**静态证据指向硬件 JPEG 编码器（Venus Engine）；所有活动 ARM
> 组件里没有软件 RGB/YUV→JPEG 编码器，也没有可插入 LUT 的颜色处理阶段。**
> 仅有的 `img_jpeg.c` / `avp_stl_*` 代码是 32MB 演示卡镜像里的**旧固件残留**，
> 不属于当前固件。

## 1. 审计范围

| 组件 | 大小 | JPEG 相关发现 | 判定 |
|---|---|---|---|
| `program` | 0x970000 | `a:\%08d.jpg` 文件模板、`Exif` 资源表（file 0x7586B0）、`VENUS 12bit CCD IMAGE` Exif 字符串、`VENUS`/HDMI 日志 | 只做**文件/Exif 封装**，无编码器 |
| `postboot1` | 0x440000 | 54×JFIF、23×Exif、95×DQT、109×DHT；`FDL Font`、EGL/DMP 图形栈 | JPEG 只是**资源**；UI/图形组件 |
| `postboot2` | 0x740000 | 139 条 STC C++ 签名：`DecStl`、`EncMov`、`DecMov`、`DecMultiStl`… **无 `EncStl`** | 有 MOV 编码、STL **解码**，无静图编码 |
| `postboot3/4` | 0x20000 各 | 无 | 小存根 |
| `postboot5` | 0x1C0000 | `/%010lu.jpeg` 文件名、HTTP XML；无编码器字符串 | 媒体/网络辅助 |
| `zimage`/`dtb`/`rootfs2` | — | 无 avp/apu/venus/jpeg 设备或固件字符串；rootfs2 仅有 Wi-Fi 固件 | 无 AVP 固件 |
| `focus_selec`（组件 37） | 0x2000000 | `img_jpeg.c`、`avp_stl_expand_jpeg.c`、`[BODY JPEG CACHE]`、`avp_stl_thumb.c`、ArcSoft 2013、WPA 日志 | **FAT12 演示卡镜像**；这些代码在已分配簇的**旧数据残留**里，非活动固件 |

## 2. 关键证据

### 2.1 program 只封装、不编码

- 文件模板：`a:\%08d.jpg`（file 0x265BBB）。
- Exif 资源表：file 0x7586B0 起，`"Exif"` 字符串 + 资源指针；另有
  `VENUS 12bit CCD IMAGE`（file 0x419414，Exif Make/Model 字段）。
- 全文件**没有** `JFIF`/`DQT`/`DHT`/`JPEG`/`JPG` 字符串，也没有
  标准 JPEG 量化表（zigzag 的 `10 0B 0A 10 18 28 33 3D…` 在全部组件中
  0 次命中）。
- 结论：`program` 拿到的是**已经编码好的 JPEG 码流**，负责命名、Exif、
  DCF 目录与写卡；不参与像素→JPEG。

### 2.2 postboot2 只有 EncMov，没有 EncStl

139 条签名覆盖：
`StcCodecControllerDecMov/DecMultiStl/DecStl/DecStreaming`、
`StcCodecControllerEncMov`、`StcCodecEncMovMultiOutputController`、
`StcApiSequencer`、`StcStandardController*` 等。
**没有任何 `StcCodecControllerEncStl` 方法**——静图编码不在 STC 层。

### 2.3 32MB“focus_selec”是演示卡镜像，不是固件

- 组件 37 解出后是 FAT12 文件系统：BPB 位于 0x6600，
  `DCIM/100_PANA/P1000001.MP4`（21,527,446 B，GX8 样片）、
  `PRIVATE/PAVC/LUMIX/CONTENTS.B00`、`GROUPINF.B00` 等。
- `img_jpeg.c`/`avp_stl_*` 的 Thumb-2 代码位于
  **GROUPINF.B00 的已分配簇**（cluster 1467 起，FAT 链有效），
  同一区域还有 ArcSoft 2013 版权、wpa_supplicant、AVS_AVP_Zoom 等
  **互不相关的旧固件片段** → 说明该 FAT 镜像是覆盖在旧固件上写入的，
  空闲/已分配簇里保留了旧数据。
- 这些旧代码属于 **GX8 时代**（样片 DMC-GX8、2013/2015 时间戳），
  不是 G95 V1.2 的活动代码，不能作为 hook 目标。

### 2.4 AVP/APU 固件不在更新镜像的可分析组件里

- `34_apu_boot`（256 KB）是带 C++ 运行时的 ARM 二进制；
  `35_apu_inst` 只有 11 KB（高熵，疑似加密指令）。
- `zimage`/`dtb`/rootfs2 中没有 avp/apu/venus 相关固件文件
  （rootfs2 只有 `WIFI_RAM_CODE_MT6630` 等 Wi-Fi 固件）。
- 静图/色彩处理运行在**独立成像子系统**（Venus 硬件 + 其固件），
  更新镜像不包含可分析的该固件 → 无法定位 LUT 插入点。

## 3. 对 LUT/富士胶片效果的结论

1. **不可行（当前架构）**：SD 插件运行在 RTOS 按键上下文，只能调用
   program 里的 FS/缓存等函数；它无法接触 Venus 硬件编码前的 RGB/YUV
   数据，也没有软件编码器可供“编码前改像素”。
2. 相机自带的 `Photo Style`（Cinelike D/V 等）参数在成像子系统里，
   属于硬件/固件内部表，不能通过菜单 XML 或插件注入新的 3D LUT。
3. 若未来要尝试 LUT，只有两条路，且都超出本项目的 SD 插件模型：
   - 逆向/替换成像子系统固件（当前镜像里没有可分析的副本）；
   - 在 PC 端做 RAW 后期（完全不影响相机内 JPEG）。
4. 建议对用户的诚实表述：**“机内 LUT/富士胶片模拟”在 G95 上不是
   软件可解锁项，而是成像硬件/固件的能力边界。**

## 4. 复现

```bash
# 1) 活动组件无软件编码器
python - <<'PY'
import os
pat=bytes([0x10,0x0b,0x0a,0x10,0x18,0x28,0x33,0x3d])
for fn in os.listdir('firmware/decoded'):
    d=open('firmware/decoded/'+fn,'rb').read()
    if pat in d: print('canonical DQT in',fn)
PY

# 2) focus_selec 是 FAT12 演示镜像
python - <<'PY'
import struct
d=open('firmware/decoded/37_focus_selec.bin','rb').read()
base=0x6600
print(d[base+0x36:base+0x3e])          # "FAT12"
print(d[0x10040:0x1004c])              # "P1000001MP4"
print(d.find(b'avp_stl_expand_jpeg.c'))# 0x16e2618
PY
```

*数据来源：`firmware/decoded/` 全部 29 个组件、UPD 目录、以及服务模式只读
RAM 实测（组件布局见 `postboot2-map.md` §7）。*
---

## 6. 重要修正（2026-12-08，基于 NOVA 源码）

**上一节的“LUT 不可行”结论下得过于绝对，需要修正。**

NOVA（GX80/G85）实现 82 种胶片模拟和实时 LUT 的方式**不是软件逐像素处理**，
而是：

1. 相机固件在每帧/每次成像任务里，会构造一块 **寄存器映像（register image，
   GX80 上是 0x210C 字节）**，然后交给 Venus 图像引擎硬件。
2. 图像引擎内部有一个**硬件 3D LUT 晶格**（9×9×9、每节点 6 bit），本来用于
   Monochrome/Creative Control 等 ROM 色调模式。
3. NOVA 在“寄存器映像即将写入硬件”的调用点挂 hook
   （GX80：`0xf7024` 构建函数，`0xe6842` 调用点），每帧改写：
   - `image+0x14E4` 段：`+0x04` flags（0x05 或 0x07）、`+0x06` u16 0、
     `+0x08` mode=7（custom）、`+0x0C` 起 729 节点 × (u16 a, u16 bc)；
   - 另有 tone（0x5C/0x68）、chroma（0x800）、WB（0x4C…）段。
4. 因为 hook 在图像处理任务的推送路径上，LUT **同时作用于 JPEG 和实时取景**。

**对 G95 的含义**：
- 我之前只排查了“ARM 软件里有没有 RGB→JPEG 编码器”，漏掉了“图像引擎寄存器
  映像里的 3D LUT 段”这条硬件参数路径。
- G95 是更新的 Venus 引擎，**很可能有同类 3D LUT 晶格**（甚至更强）。
- 因此 LUT 不是“架构上不可能”，而是：**还没找到 G95 的寄存器映像构建函数
  与 LUT 段偏移**。
- 下一步 RE 目标：找 G95 的 image-processing push 函数（等价于 GX80
  `0xf7024`/`0xe6842`），再定位 LUT 段（mode 7、flags、729 节点表）。
  找到后可由插件在每帧推送前改写，实现机内 LUT/胶片模拟。

**证据来源**：`frxncyyy/nova` 仓库 `developer/src/lut3d.h`、`lut3d.c`、
`feat.c`（2026-12-08 读取）。地址/偏移是 GX80 的，**不可照搬**，只作为
结构线索（铁律 5）。

