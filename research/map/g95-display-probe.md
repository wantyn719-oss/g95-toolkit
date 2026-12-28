# G95 显示/plane 只读探针（P1.3-B4b 第一步，2026-12-12）

> 目的：在画菜单之前，拿到 G95 回放时真实的 OSD/GFX plane 描述符
> （buffer/stride/几何）和 UI/DMP surface 指针。**只读，不装钩子，不改显示。**

## 1. 探针做什么

插件 `archive/experiments/display_probe/G95LDR.BIN` SHA `63f7cb7f…`（896 B）。
loader 在第一次 Playback 时运行它的入口；入口把下列结构复制到
`0x0639A140` 的 0x240 B 缓冲，然后用已验证的 FS 路径写
`A:\G95DSP.BIN`：

| 偏移 | 来源 | 长度 |
|---|---|---|
| 0x00 | 头：`DSP1`、版本、UI 地址、UI 长度 | 0x10 |
| 0x08 | UI 显示状态 `0x07E67C84` | 0x30 |
| 0x40 | DMP surface 指针（UI+0x1C）+ 长度 + 0x38 B 描述符 | 0x40 |
| 0x80 | plane 描述符表 `0x07F9F920` | 0xA0 |
| 0x128 | visibility shadow `0x05F91084` | 0x40 |
| 0x170 | visibility records `0x05F910C0` | 0x80 |
| 0x1F8 | visibility applier `0x05EC52E4` | 0x40 |

DMP 指针不在 `0x04000000..0x08000000` 或未对齐时，该块写长度 0 + 全 0，
探针继续，不 deref 野指针。

## 2. 静态依据

- plane 表 `0x07F9F920` 在 postboot1 的 literal（文件 `0x472a8`，
  函数 `0x04837132`）；表项按 `out*0x14`：
  `+0 buf0 / +4 buf1 / +8 u16 w / +0xA u16 h / +0xC stride`。
- UI 状态 `0x07E67C84` 在 postboot1 present 包装 literal（文件 `0x101a28`）；
  `+0x00` EGLDisplay、`+0x0C` EGLSurface、`+0x1C` DMP surface。
- `0x05F91084`/`0x05F910C0`/`0x05EC52E4` 在 program `0x041CFFF0` 附近
  的 visibility 代码里。
- 这些地址都在相机自己在用的 RAM 范围内；探针只读。

## 3. 验证链

- 构建：`g95-tools/g95_display_probe_build.py`
- 审计：`g95_display_probe_audit.py` PASS（头/CRC、固定地址、单一外部
  log 调用、只写探针缓冲）
- 仿真：`g95_display_probe_sim.py` PASS（UI/DMP/plane/shadow/records/vis
  全部复制；DMP 野指针路径写 0；FS 写 0x240 B）
- 地址 lint：PASS

## 4. 实机步骤（一次，纯回放）

1. 拔电池 10 s → 开机；
2. 按一次 Playback，等 2 秒；
3. 关机，卡回电脑，读 `A:\G95DSP.BIN`（576 B）。

不装任何钩子，不改显示，不改拍摄设置；探针跑完相机保持原厂行为。

## 5. 第一次实机读回（2026-12-12）

日志 `A:\G95DSP.BIN` SHA `faef4c4b…`，576 B。结论：

- UI 状态 `0x07E67C84` 几乎全 0（`+0x2C=4`），DMP 指针 0 →
  **回放不走 EGL/DMP surface**，与 present 包装 0 命中一致。
- plane 表 `0x07F9F920`：
  - entry 0：buf `0xD0030000`/`0xD0000000`，**512×384**，stride 512，
    每 buffer 0x30000 B（8-bit 风格）；这是回放图像 plane，不是菜单目标。
  - entry 1：buf `0xD007F000`/`0xD010F000`，几何 0。
- GFX 记录 `0x05F910C0`：**addr `0x80030000`，720×240，32 bpp，
  enabled=1，stride/64=45 → stride 2880**。
  - `0x80030000` 是物理 `0x00030000` 的 cached high-VA alias
    （MMU map：0x80000000-0x8FFFFFFF = Bank 0 alias），CPU 可写；
  - 720×240×4 = 0xA8C00 B，stride 720×4=2880。
- 记录大小是 0x44（SetGfx 拷贝 0x44 B），不是 0x40。
- vis `0x05EC52E4`：out 0 的 `0x99`，多个 overlay 位开着；菜单不能假设
  独占全屏。

**下一步可见性测试**：插件 `10ad13c7…` 在同一次 Playback 里
（1）写 0x380 B 日志（含 GFX 原始一行样本），（2）在 GFX plane 的
(328,88) 画 **64×64 白色块**并清 cache。若屏幕上出现白块，则 plane/
格式/地址全部确认；若没有，日志里的原始像素用于判断格式或 plane
是否被原厂 UI 覆盖。

## 5.1 可见性测试结果：负（2026-12-12）

- 白块**没有出现**；相机只显示回放照片。
- 日志 `A:\G95DSP.BIN` SHA `86cb109f…`；测试地址的 256 B 样本
  **全部非零、高熵**，像图像/压缩数据，不像 OSD 像素。
- 根因：`0x80030000` 是 **display-engine bus address**，不是 CPU 可写
  的 framebuffer。postboot1 `0x048377AC` 的地址转换把 CPU
  `0xC0030000`/`0xD0030000` 映射到 bus `0x80030000`；CPU 的
  `0x80000000` 别名是 Bank 0，不是这块显示缓冲。
- 更关键：回放的 UI surface 是 **EGL/GPU 所有**，present 路径是
  `0x0483788C → 0x048DE41E → eglSwapBuffers 0x049111AA`。
  直接写线性 buffer 不是菜单的正确入口。
- 负结果存档：`research/evidence/display_gfx_write_negative_2026-12-12.json`。

**第二次（CPU alias）负结果**：改用 `0xD0030000`（plane 表 entry 0 的
uncached 地址）写白块，仍然**没看到**。日志 `ef8f8b03…`：
`0xD0030000` 的 256 B 样本仍全部非零、高熵，像照片/图像数据；
`0x05F910C0+0x0C` 在两次运行间从 `0x80030000` 变成 `0x80000000`，
说明它是**瞬时显示 plane 描述符**，不是稳定的 OSD buffer。
结论：回放没有可供 CPU 直接写的线性 OSD 层；菜单只能走
GPU/OpenVG 绘制路径。

**规则修正**：在找到并证明 CPU 可写的 OSD/GL 目标之前，不再写任何
猜测的 framebuffer 地址，也不再让用户做像素测试。

## 5.2 回放 present 静态链（下一步的入口）

```
0x0483787E  ldr r0,[r4,#0x2c]; ldr r0,[r0,#4]; bl 0x048DE41E
0x048DE41E  ldr r2,[pc,#0x100]   ; literal 0x07DF5BBC
0x048DE420  push {r4,r5,r6,lr}
0x048DE422  subs r2,#0x14
...
0x048DE42C  bl 0x049111AA         ; eglSwapBuffers(display=[0x07DF5BAC], surface=r0)
0x048DE430  bl 0x048DDEEC
0x048DE436  str r0,[r4]
```

这与 live-view 的 present 包装 `0x848F1AD0` 是**两条路**；后者在回放里
0 命中。回放菜单必须挂在这条 EGL swap 路径上（或在 GL 层画），
不能靠开机写 framebuffer。

## 6. 拿到数据后

用表里的 `buf0/buf1/w/h/stride` 和 UI/DMP 指针确定：
- 菜单该用哪个 out/layer，buffer 是否可复用/需要自建；
- pixel format 的下一步证据（可能需要读 buffer 内容或找 SetOsd 的 mode）；
- 再设计 3 行菜单的绘制/可见性切换。
