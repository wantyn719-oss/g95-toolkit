# NOVA（GX80/GX85）实现对照与 G95 移植参考

> 2026-12-11 全项目阅读结论。NOVA 仓库：`third_party/repos/nova`（MIT + Commons Clause）。
> 目的：搞清楚 NOVA 的“独立菜单 + 功能开关 + LUT 选择”到底怎么实现，
> 以及 G95 要复刻它缺什么。**地址全部是 GX80 的，只当架构参考，不可照搬。**
>
> 2026-12-12 更新：逐节点 `file:line` 索引见
> `research/map/prior-art-g85-nova.md`；本文保留总体架构结论。

## 1. 一句话架构

NOVA = 一次性刷底座 + 每次卡挂载加载 `GX80LDR.BIN` 到 RAM +
**常驻 RTOS 任务** + **key-scan 钩子** + **自己的菜单/显示层** +
**图像引擎推送前改 LUT 寄存器镜像**。

不是“插件入口同步调用一次”，也不是“用某个参数事件循环 look”。

## 2. 启动层

- 底座只加一个 BL + SD loader blob：GX80 `0x1a7ee0` 的 BL 改到
  `0x3f000` loader；loader 在**每次卡挂载**时把 `a:\GX80LDR.BIN`
  复制到 `0x800000`，检查 `GXLD`，跳到入口。
- `nova_entry()`：固件版本检查、DISP 安全启动、崩溃循环保护、
  清 BSS/拷 `.data`，创建任务（优先级 150，24 KiB 栈）。
- `nova_task()`：等相机 UI 就绪（UI app 1、live-view 模式 0x18、
  稳定 0.6 s）→ 加载 `NOVA.CFG` → 安装 key hook → 应用功能 →
  主循环（菜单、定时器、HUD、自动保存、webcam）。
- 安全：RAM-only；无卡/删 `GX80LDR.BIN` 回原厂；safe start
  （按住 DISP）、crash-loop breaker（`NOVA.RUN`）、warm-restart
  unhook journal、任务死掉 1.5 s 后自动归还按键/屏幕。

**G95 差距**：当前 128 KB 插件是同步入口，没有任务、栈、常驻循环；
完整菜单需要新 loader/任务/内存架构。

## 3. 控制层：按键 + 菜单

### 按键

> **第 0 条铁律的实例（2026-12-11）**：先读 NOVA 的
> `developer/src/tramp.S` 和 `fw.c`，不要在 G95 上盲猜。
> 关键源码：`key_tramp` 替换 `0x1651da` 的 `bl 0x164f82`，先调原扫描，
> 再 `key_after(ks)`；`install_key_hook` 用 `p_code_patch`；
> `p_code_patch` = 写 4 字节 → `dcache_clean` → `nv_icache_all()`；
> `nv_icache_all` 用 **`ICIALLUIS`/`BPIALLIS`** 广播刷所有核。
> G95 对应：正常模式 key scan 调用点 `0x83F78EF6`（`0x040F8EEE` 内，
> mode 0）；MENU 位 = 状态前两字的 `0x10`。之前钩 `0x83F79060`
> （`0xE002` 服务模式分支）是错的。

- GX80 key-scan 调用点 `0x1651da`，原始 `bl 0x164f82`
  （字 `0xfed2f7ff`）。`key_tramp` 先调原扫描（`0x164f83`），
  再进 `key_after(ks)`。
- `HOLD_SCANS 55`（约 0.55 s）：按住 MENU/SET 时把 MENU 位从
  相机输入里藏掉；提前松手补发 8 次扫描 → 相机自己的 MENU 正常打开；
  按到阈值 → 设置 `S.open=1`，向 NOVA 任务队列推事件 → 打开菜单。
- 菜单打开时所有键对相机隐藏，只发给 NOVA；方向键重复、拨盘转上下/
  左右；关闭后等物理松手再归还。1.5 s 看门狗防任务死掉。
- 其他钩子：touch `0x182408`、Fn `0x217e3a`、UI 消息循环 `0xa355c`。

### 菜单/显示

- `menu.c` 1420 行 + `pages.c`/`ui.c`/`gfx.c`/`assets.c`/`can.c`/
  `filmdb.c`；屏幕 720×480。
- 按 48 行一条带画进相机 OSD（band buffer 720×48×4 = 138 KiB），
  不是整屏 framebuffer。
- 菜单打开：冻结 swap funnel `0x964408`、屏蔽多余 overlay 平面，
  NOVA 拥有屏幕；关闭时在下一个完整固件帧原子交还。
- OSD 双缓冲 `0x0564cd00`/`0x059d0d00`，stride 5120（1280 px），
  像素 `0xRRGGBBAA`。
- HUD 在 swap 钩子里合成，只画固件不用的区域。
- 页面：Home 磁贴、Film 架、Live LUT、Video、Exposure/Focus、
  Overlays、Interface、Tools、About；S9 菜单 145 个相机设置 +
  My Menu + NOVA 标签。

**最小可行菜单**：`plat` + `gfx` + `assets` + `ui` + `menu` +
`pages` + 一个 band 渲染/输入循环；胶片架/S9/主题可选。

## 4. 执行层：LUT/胶片

### 一个硬件 3D LUT，图像推送前改寄存器镜像

- GX80 图像引擎 push 钩子：`0xe6842`，原始 `bl 0xf7024`
  （字节 `10 f0 ef fb`）。`ip_tramp` 先调固件自己的 lookup
  （`0xf7025`）拿到 **0x210C 字节寄存器镜像**，再 `ip_edit(image,type)`
  → `feat_ip_edit()`。
- 在**每次推送硬件之前**编辑镜像：
  1. `wb_scale3`：WB 增益 `+0x10/+0x2e/+0x44`，从原始副本
     `+0x4c..+0x52` 缩放（B/Gb/Gr/R，40..250%）；
  2. `tone_install`：42 B tone record → 段 `0x5c/0x68`；
  3. `chroma_install`：段 `0x800` 的 4 个增益；
  4. `lut3d_apply_packed`：3D LUT 段 `+0x14E4`，729 节点，
     mode 7，flags **0x07**（absolute；0x05 只应用 chroma）；
  5. `mg_grain_edit`（视频/live Texture）。
- LUT 段：`+0x000` unit（A=live/video，B=stills，builder 写，不要碰）；
  `+0x004` flags；`+0x008` mode（7=custom，节点来自本段）；
  `+0x00C` 729×{u16 Y, u16 (Cr|Cb<<6)}；`+0xB70` 8 B signature
  （表变才重载）。节点顺序是 GX80 硬件的 8 个奇偶子格。
- **JPEG 没有单独的 LUT 钩子**：stills 也走同一个 `0xf7024` builder，
  只是 unit B；`lut3d_apply_packed` 不写 unit 字，所以同一个 hook
  同时覆盖 live 和 stills。JPEG 引擎用处理后的镜像开发。
- **still 路径的代码补丁只用于颗粒**：`0x126694`/`0x24a324`
  两个 development-request builder 的 `LDRD` 换成 BL stub；
  这不是 LUT 路径。

### 胶片 = 固定 Standard 基底 + LUT + Strength + WB + Grain

- LUT film：`look.rec = rec_standard`，family = Standard，
  `lut` = NOVALUTS.BIN 记录；tone base 固定 100%，Strength 只作用于
  LUT（`lut9_strength` 向 identity 混合）。
- 一个硬件 LUT，合成规则：
  `T = userLUT(film(x))`（Live LUT 基底 = camera style）；
  V-Log 基底时 `T = userLUT(lift(x))`；只有 film 时 film at strength。
- Film WB：每支胶片有 ab/gm 偏移，先缩放线性 RGB 增益，再上 LUT。
- 表源：`NOVALUTS.BIN`（326 条 2212 B 记录）、`LUTnn.GX3`、
  `LUTS\*.CUB`（机上转换 2..65 节点）、`LOOKnn.GXL`。
- 持久化：`NOVA.CFG` 的 `look/look_strength/film_var/grain/lut/
  lutname/wb_ab/wb_gm` 等；按名字重定位 LUT。

## 5. 内存/构建

- payload 链接 `0x800000`，`_end` 实际 ≤ `0x90A800`（journal 之前），
  `.data` ≤ 8 KiB，FAR `0x7DD300..0x800000`。
- 构建 3 实测：text/rodata/data ~565 KiB，BSS ~428 KiB（band 138 KiB、
  HUD 72 KiB、栈、label 槽、journal、grain ring、scratch）。
- 没有代码压缩/overlay；靠 FAR、租用固件池、复用 band buffer、
  6-bit/4-bit packed 表、单语言块、`-Os` 控制大小。
- loader v6 最多读 1 MiB；完整 NOVA 菜单远大于 G95 的 128 KiB 插件窗口。

## 6. 我们之前错在哪

| 我们做的 | NOVA 做的 |
|---|---|
| `0x6D101` 参数事件当选 look 触发器 | key-scan 钩子，长按/短按分流 |
| still commit 每帧调用（一次拍照 17 次） | 图像推送前改寄存器镜像；每张一次的是 dev-request builder |
| 128 KB 同步插件 | 常驻任务 + 24 KiB 栈 + 138 KiB band buffer + OSD 双缓冲 |
| 在 live/still 调用点分别套表 | 在图像引擎 push 点统一改 LUT 寄存器 |
| 没有菜单 | `menu.c` 1420 行 + pages + gfx + ui + assets |

## 7. G95 要复刻 NOVA 缺什么

| 层 | G95 现状 | 要静态找/做 |
|---|---|---|
| 加载 | 底座第一次回放加载 128 KB 插件 | 按键加载/开机自动；更大 payload + 任务 |
| 按键 | `0x6D10x` 是参数事件；key scan 未找到 | key-scan BL、按键结构、MENU 位、长短按 |
| 显示 | 无 | swap/present funnel、OSD 地址/stride/格式、display ownership |
| LUT | live `0x41DC506`/still `0x41DC99E` 能套表 | **图像引擎 push + 寄存器镜像 + LUT 段布局**；不是继续修 still 触发 |
| 每张一次 | still commit 是每帧 | development-request builder（若需要 grain/per-photo） |
| 菜单 | 无 | 移植 `menu/gfx/ui/pages`，按 G95 分辨率/OSD 适配 |
| 内存 | 128 KB 插件窗口 | 常驻任务内存方案（G95 自由 RAM + 新 loader） |
| 配置 | 无 | `NOVA.CFG` 式卡上配置、LUTS 目录、持久化 |

## 8. 两条路线

**A. 最小控制层（先验证）**
- 找 G95 key-scan + OSD 画布；
- 小菜单：LUT 开/关、上一个/下一个效果、Strength；
- 复用现有 LUT 表/live/still 套表；
- 可在 128 KB 插件或稍大 payload 做；
- 验证“按键 → 菜单 → LUT”链路，不是完整 NOVA 体验。

**B. 完整 NOVA 式移植（最终目标）**
- 新 loader/payload：常驻任务 + 24 KiB 栈 + 更大内存窗口；
- 移植 menu/pages/ui/gfx/assets，按 G95 显示适配；
- 找 G95 图像 push，做寄存器级 LUT；
- Film shelf / Live LUT / 设置页 / NOVA.CFG；
- 真正的移植项目，不是几次插件迭代。

## 9. 下一步（静态，不做硬件测试）

1. G95 key-scan BL + 原始字节 + 按键结构 + MENU 位；
2. G95 swap/present funnel + OSD 缓冲/stride/格式；
3. G95 图像引擎 push + 0x210C 等价寄存器镜像 + LUT 段布局；
4. G95 development-request builder（每张一次）；
5. G95 自由 RAM/loader 能否支持常驻任务；
6. 菜单引擎先进 PC 模拟器，用 G95 mock 跑通，再谈相机。

## 10. 不可照搬

- 所有 GX80 地址、hook 点、OSD/swap 地址、状态结构、Photo Style 表；
- GX80 loader/installer 的签名/包格式/RAM key 流程；
- `port13` 只是 GX80 v1.2→v1.3 的重定位工具，不是跨机型移植工具；
- LUT 节点顺序/段偏移/flags 语义必须用 G95 固件证据重新确认。
