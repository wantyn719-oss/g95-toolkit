# 前人资料 ①：G85 / GX80 NOVA 关键节点 → G95 对应索引

> 用途：以后遇到问题，先按“节点”查本文件，直接找到 NOVA 的源码位置、
> 它怎么解决、G95 对应哪个地址/函数、我们做到哪一步。
>
> 范围：`third_party/repos/nova`（frxncyyy/nova，GX80/G85）。所有 NOVA 地址都是
> GX80 的，**只当线索**；G95 地址来自本机 `firmware/decoded/03_program.bin`、
> `g95_addr.py` 和已存证据。
>
> 配套文档：`prior-art-gx9.md`（两个 GX9 项目）、`prior-art-luminol-s5.md`
> （S5/Luminol）。
>
> **怎么查**：先看 §0 速查表 → 找到节点 → 按章节看 `file:line` 和
> “G95 对应”；需要复查时直接按文件行号打开 `third_party/repos/nova`。
> 速查表的“状态”列区分：实机 PASS / 离线 PASS / 未做 / 不能搬。

## 0. 速查表（先看这张）

| 节点 | G85/NOVA 的位置/做法 | G95 对应 | 状态 |
|---|---|---|---|
| 一次性底座 | flash 内 loader v6 + `0x1a7ee0` 一条 BL；`GXLD` 头 | `68eb2f0a…` 底座（bridge/payload） | 已刷，读回确认 |
| 卡上插件 | `a:\GX80LDR.BIN` → `0x800000`，entry +8 | `G95LDR.BIN`，`G95P` 头，entry +0x20 | 实机 PASS |
| 崩溃环 | `a:\NOVA.RUN` 的 starting/ready/skipped | 未做 | 可借鉴 |
| 按键钩子 | `0x1651da` `bl 0x164f82`（原字 `0xfed2f7ff`）→ `key_tramp` | `0x83F78EF6`（原字 `0xFE84F177`）→ `0x840F0C02` | 实机映射 PASS |
| 按键状态 | `0x01fc88bc`；`+0x26/+0x2a` 拨盘增量 | `0x06258348`；拨盘不在 ks | 实机 PASS（拨盘负结果） |
| 按键隐藏 | 菜单开时 `ks[0]=ks[1]=0` | **不能改 ks**；consumer 拷贝清 `0x2F` | 离线/仿真 PASS，未上机 |
| 显示冻结 | 唯一 funnel `0x964408`；写回 idxp，return 1 | `0x848DE41E` patch `0x848DE420`；续 `0x848DE424` | 实机 PASS（旧版） |
| 显示交还 | `disp_swap_post` 复制整帧，34 ms 等待 | 未做交还；回放退出由原厂接管 | 未做 |
| 菜单 | `menu.c`/`pages.c`，8 个 TABS，多页/滚动 | 3 行固定窗口，d-pad/SET | 第一版实机 PASS |
| LUT 写入口 | `feat_ip_edit` ← `0xe6842`（原 `bl 0xf7024`） | live `0x8405C506` + still `0x8405C99E` → `0x8405BB78` | 实机 PASS |
| LUT flags | 生产 `0x07`；`0x05` 只 chroma | OFF=0/Velvia=7/Acros=5 | Velvia 实机；Acros 待重验 |
| LUT 签名 | serial 初值 `0x4E560000`，每次表变 ++ | 旧构建固定 `0x4C000001`；已修为 per-look serial | 离线/预检 PASS；未上机 |
| 胶片库 | `filmdb` 96 行 + `looks` 96 行，326 记录 | 24 表嵌入 `lut_multilook2` | 离线；待 serial 修复 |
| Strength/WB/颗粒 | `lutc.c`/`film_wb_of`/`grain.c` | `g95_lut_compose.py` 离线 | 未接菜单 |
| 风格与 RAW | NOVA 自述：风格/颗粒 “JPEG only; RAW files are never touched”（`README.md:75`、`docs/features.md:46`） | look 套在显影提交路径（`0x041DBB78`），RAW 落盘不经过 | **实拍验证 PASS**（2026-12-28，`evidence/raw_look_verification_2026-12-28.json`）；同日用户用**原厂单色模式**反向确认同样的“先黑白再彩色”（`evidence/raw_mono_style_user_2026-12-28.json`）；见 §5.7 |
| 任务/内存 | 24 KiB 栈，prio 150；48 行 band 138 KiB | 128 KB 插件，整幅双缓冲直写 | 架构不同 |
| 桌面向导 UI | `installer/README.md`（`python3 -m gx80inst wizard` 一屏一步、`install --dry-run` 演练）、`docs/installation-first-time.md`（第一段 “You do not choose anything”；先免责/许可 + 机型表，失败单列一节） | `g95-wizard/app.py`：6 步安装 + 说明专区 + 救砖两条路径 | 机制借用（2026-12-28 界面整理） |

---

## 1. 入口 / 加载

### 1.1 一次性 flash 包

- 包 = 官方固件 + 项目公钥 + `0x3f000` 处的 loader blob +
  `0x1a7ee0` 的一条 BL（v1.3 是 `0x1a7f5c`）。
- NOVA 自身**从不写 flash**；所有功能在卡上 payload。
- 源码：`INSTALLER.md:101-120`、`loader JSON`、`ENGINEERING-NOTES.md:9-10`。

### 1.2 loader v6

- 每次卡挂载：把 `a:\GX80LDR.BIN` 复制到 `0x800000`，检查
  `GXLD`（`0x444c5847`），跳到 +8 = `0x800009`。
- payload 由 `nova_payload.ld` 链接。
- loader blob 只重定位 6 处：`fs_open 0x31777c`、`fs_read 0x317888`、
  `fs_close 0x31787a`、`dcache 0x43413c`、`icache 0x434250`、
  原 loader `0x1a77e6`。
- 源码：`fw.c:1-2,581-616`；`DEVELOPERS.md:154-171`。

### 1.3 护栏

- `nova_entry`：`task_alive`（TCB magic `0x54485244` + fn）→ 卡重插
  直接返回；**DISP 按住 = 安全启动**，返回 `-100`；`fwid_detect`
  核对四个程序字，错固件 → `NB_WRONGFW` 惰性任务；`uh_run()` 先还原
  上次 RAM 补丁（`fw.c:572-616,554-569,431-464`）。
- 崩溃环：`a:\NOVA.RUN` 写 `starting`/`ready`/`skipped`；上次未 ready
  则本次 skip，不装 hook/补丁（`fw.c:426-437,482-491`）。
- 就绪门槛：UI app==1、内存模式 `0x03c5b1f4==0x18`、postboot1
  `0x964408` 原字节/B.W、稳定 600 ms，之后才装 hook
  （`fw.c:438-445,470-479`）。

### 1.4 G95 对应

- 底座 `68eb2f0a…`：postboot1 `0x30` 处 `bl 0x047C0000`；bridge
  写 magic + 原始 icache + 跳 payload；payload 等 FS、读 `G95LDR.BIN`、
  校验 `G95P` 头、写 guard `0x600D0001`、跳插件。
- 第一次 Playback（卡挂载完成）加载；无卡/无插件正常开机。
- **差距**：G95 没有 `NOVA.RUN` 崩溃环、没有 DISP 安全启动；
  值得补“上次未 ready 就 skip”的保护。

---

## 2. 按键 / 输入

### 2.1 钩点与调用顺序

- `0x1651da` 的 `bl 0x164f82`（原字 `0xfed2f7ff`）改成 `BL key_tramp`
  （`tramp.S:6-15`；`fw.c:25,245-255,445`）。
- `key_tramp` 保存 `r0`（ks），`blx 0x164f83` 调**真实扫描**，再
  `key_after(ks)`。**原扫描在前，自己的处理在后**。
- `key_after` 运行在固件 key task，约 100 Hz；重活不在这里做。

### 2.2 状态结构

- `0x01fc88bc`：`+0x00` u32 raw mask，`+0x04` 镜像 `ks[1]`，
  `+0x26` i16 拨盘 A 增量，`+0x2a` i16 拨盘 B 增量。
- 固件事件构建器 `0x1648fc` 只从这两个增量生成拨盘事件
  （`gx80_state.h:33-37,203-210`）。

### 2.3 键值（GX80，**不能照搬到 G95**）

`K_HALF 0x01`、UP `0x08`、DOWN `0x10`、RIGHT `0x20`、LEFT `0x40`、
FN2/back `0x80`、PLAY `0x100`、AFAE `0x400`、DISP `0x800`、
MENU/SET `0x1000`、MOVIE `0x2000`、DIAL `0x8000`、FN1 `0x80000`
（`plat.h:44-46`）。

### 2.4 长按 / 短按 / 重复

- 长按 `HOLD_SCANS=55`（100 Hz，约 0.55 s）；按住期间 `ks[0]/ks[1]`
  清掉该位；达到阈值 `S.open=1`，压入 `0x80000000`（S9 长按 MENU
  为 `0x80000001`），`wait_release=1`（`fw.c:196,232-235`）。
- 短按：未到阈值就松开 → `replay_bits=组合键`、`replay_scans=8`
  （约 80 ms），每扫描 OR 回 `ks[0]/ks[1]`，让相机仍收到短按；
  S9+短 MENU 直接开 S9 菜单（`fw.c:236-241,229-230,237`）。
- 方向键按住 40 扫描后每 9 扫描重复（约 11 Hz）；拨盘增量转
  UP/DOWN（peek 模式转 LEFT/RIGHT）（`fw.c:205-217`）。
- 队列：`q_keys[32]`，单生产者；NOVA 任务每轮排空
  （`fw.c:187-189,504-510`）。

### 2.5 菜单打开时隐藏

- `ks[0]=0; ks[1]=0`，并把 `+0x26/+0x2a` 清零；新按下边沿
  `raw&~prev_raw` 压入队列。
- 关闭后 `wait_release=1`，raw 非 0 时继续全清零，直到所有键松开
  才恢复直通；打开瞬间清掉旧 replay，防止迟到按键进入下一个固件画面
  （`fw.c:213-224`）。

### 2.6 菜单内按键映射（`menu.c:459-563`，逐条读源码）

NOVA 的菜单**完全用相机正常按键**，没有“某个键循环选项”：

| 屏幕 | 上/下 | 左/右 | SET(MENU) | 其它 |
|---|---|---|---|---|
| 列表页 `key_page` | 上下移选中行（回绕） | 若该行是开关/选项/数值 → 改值 ±1；否则左=返回上一层，右=进入子页 | 激活该行 | — |
| LUT 页 `key_lut` | 上下移行 | 强度/模式/基底行 → 改值；否则跳到上一个/下一个分组标题 | 应用 | — |
| 胶片架 `key_shelf` | 上下换架（彩色/反转/黑白/电影/Lumix/创意） | 左右换胶片 | 载入/卸载 | PLAY 或 AF/AE → 打开详情 |
| 详情 `key_detail` | 上下切焦点 | 左右换胶片 | 载入 / 进「微调」 | — |
| 首页 `key_home` | 方向键在卡片/磁贴间空间移动 | 同左 | 打开分区 | 拨盘 = 依次循环磁贴 |
| 选择器 `key_picker` | 上下移选项 | 左右跳页 | 确认（危险项需按两次） | Fn2/左 = 取消 |
| 数值 `key_adjust` | 步进 | 步进 | 关闭 | 半按也关闭 |
| 预览 `key_peek` | — | 左右调值 | 返回完整菜单 | DISP/Fn2/MENU 均可 |

- 全局（`menu.c:571-593` 优先级）：S9 打开时转 S9 → 菜单未开返回 →
  **半按快门直接关菜单** → app → 确认框 → 数值 → 选择器 → 预览模式 →
  DISP 进预览 → **Fn2 返回/在最上层关闭** → 各屏幕自己的处理。
- 关闭方式：半按快门，或屏幕角落的 ×。
- 方向键按住 40 扫描后每 9 扫描重复（`fw.c:207-208`），所以长列表可按住滚。

### 2.7 G95 对应

- G95 key-scan 调用点 `0x83F78EF6`（`0x040F8EEE` 内，mode 0），
  原字 `0xFE84F177`，目标 `0x840F0C02`；先调原扫描，再读
  `ks=0x06258348`。**实机验证**：MENU `0x10`、DISP `0x40`、
  AF/AE `0x400`、Playback word3 `0x20`、左 `0x1`、右 `0x2`、
  上 `0x4`、下 `0x8`、SET `0x20`；拨盘不在 `ks`。
- **不能照搬 `ks=0`**：G95 在 key-scan 内部改 `ks` 会让半按快门死机
  （sender 点 `0x04270CB2`/`0x04271204` 已永久放弃）。
- G95 替代：key consumer `0x8415114E`（原字 `0x41F0E92D`，续
  `0x84151152`）把 0x54 B 状态复制到 scratch，并在 `0x042D11C8`
  （原字 `0xFACBF061` = `bl 0x04332762`）把 `r1 = word1 | (word0<<16)`
  发布到共享事件环。**2026-12-14 实现**（镜像 `2f093629…`）：在这个
  调用点清 `r1` 的 `0x002F002F`（左/右/上/下/SET），仅菜单打开或
  关闭那一拍（latch）；`ks` 不动。**实机按回放即死机**（安装完整，
  第一下事件崩溃）；该消费函数无静态调用者、上下文未知。
  复盘：`research/evidence/incident_2026-12-14_drop_hook_freeze.json`。
  隔离探针 `9aaa0776…`（同钩子、不读内存）待上机。
- G95 是事件驱动（约 3 次扫描/2 s），NOVA 的 100 Hz 长按模型
  不能直接搬；长按必须用事件时间戳+定时器，不能数扫描次数。
- 菜单入口：G95 选“回放 + AF/AE 开门”，菜单内 d-pad/SET；
  AF/AE 只开门，不逐项循环。
- **2026-12-19 v10.0-r9 实机负结果**：在 key stub 清 `KEY_STATE` word3
  Playback（0x20）可让 NOVA 菜单不退，但按 Playback 仍闪现“之前拍的照片”；
  r9 先存/后恢复 FCE4 共享邮箱 `0x03EA9210`（`0x03EA9000+0x210`）仍未消除。
  ⇒ 原厂 Playback/照片显示另有消费者，不能只靠清 KEY_STATE 假设；待静态定位
  （`research/evidence/incident_2026-12-19_v10_0_r9_hw_bug2_bug3.json`）。
  另：r9 只修了 Peek 双栏的「关闭叠加+右」，漏了普通菜单 Page1 Row4 的
  `k_film` 分支（同一状态字段必须全写入方审计）。

---

## 3. 显示接管

### 3.1 硬件/固件模型

- GX80 v1.2 只有一个 UI surface，双缓冲 OSD0=`0x0564cd00`、
  OSD1=`0x059d0d00`；所有交换经**唯一 funnel `0x964408`**
  （`disp.h:1-28`）。
- funnel 的六个调用点：begin-LCD/TV、present-LCD/TV、resync-LCD/TV。
- 平面 D（UI 平面）地址由 surface buffer index 算出，冻结 index
  就冻结了 scan-out 地址。
- 平面 A/B/C 是 UI 上面的 overlay（实时直方图等），由
  `0x2b583c` 统一 apply enable；NOVA 冻结时把 A/B/C 关掉、UI 平面强制开。

### 3.2 冻结

- `disp.c:57-89` 的 swap trampoline + `disp_swap_pre/post`；
  被抑制时返回 1，并把当前 index 写回 `*idxp`（`disp.c:170-178`）。
- 抑制路径仍调 `eglWaitClient` 排空 GPU，等价于一次 swap。
- 释放条件：仅 LCD present/resync；HANDOVER 需 app 变化或 400 ms；
  DEAD 任意 present；释放前 `eglWaitClient`，状态转 RELEASING
  （`disp.c:166-181`）。

### 3.3 取得屏幕 / 单缓冲绘制

- `disp_own()`（`disp.c:251-273`）：FREEZING→`wait_gui`→
  `F=lcd_front`→校验 `SHADOW_D`→OWN→`vis_reapply_all`；之后
  NOVA 只写 F。
- `F` 就是当前 scan-out buffer；swap 被抑制后 GPU 不会再把 F 变成
  back buffer，所以可安全单缓冲绘制。
- band 渲染：`fw.c:369-392`，每帧 48 行 band（`BAND_H=48`），
  band 缓冲 `720×48×4=138,240 B`（`fw.c:354`）；band hash 未变则跳过。
- 格式：`gfx.c:362-374` AARRGGBB→`0xRRGGBBAA`，alpha=0 写 0
  （peek 透出实时画面）。

### 3.4 可见性 / 交还 / 恢复

- 可见性：`disp.c:215-230` 拦截 `0x2b583c`，强制 `v[4..6]=0`
  （A/B/C 关）并保证 UI 平面 `v[7]/v[8]` 开；`232-241` 把平面 D
  源地址钉到 F。
- 交还：`disp.c:193-202`，GUI 任务 `dly_tsk(34)`，
  `buf_copy(F,nf)` 复制完整固件帧，回 STOCK 并 `vis_reapply_all`。
- 恢复：`disp.h:54-57`；`disp.c:279-296` 释放超时清空 F；
  `301-311` 热重启 `disp_reset`；`300` `disp_task_dead`。
- 统计：`disp_stats`；四个 violation（shadow/swap/layer/srcpin）必须为 0。

### 3.5 G95 对应

- 回放 swap 漏斗 `0x848DE41E`（patch `0x848DE420`，原字
  `0x3A14B570`，续 `0x848DE424`），与 GX9 `0x0480A442` 同代码签名。
- surface 记录 `S=[0x07F9F810+0x2C]`；实测 `S=0x07F9F760`、
  surface=`0x097AA200`、1024×768、stride 4096、32 bpp、
  bufA=`0x19D5C800`、bufB=`0x19A5C800`。
- 冻结时写当前 idx、drain GPU、返回 1；两个 scanout 缓冲都画。
- **教训**：不能显示未就绪就冻结。G95 加 60 帧 settle：前 60 次
  swap 原样放行，不调 EGL；第 61 帧起才冻结/绘制。
- 等待函数必须是 `eglWaitClient 0x0490F872`（导出表
  name→`0x0490F873`），不是 `eglWaitGL 0x04911103`；调错会死机。
- G95 没有做“交还整帧”的 34 ms 复制；回放退出由原厂接管。
  **如果要长期驻留菜单，需要补交还/恢复路径。**

---

## 4. 菜单 / UI

### 4.0 官方功能清单（`docs/features.md`，2026-11-24 版实测）

GX80 固件 1.2 / 1.3，region EG 实机测试。这份清单是 **G95 功能目标的
基准**——同代或更新的机器默认应可复现，做不到的要给固件证据。

**胶片与调色**
- 82 种胶片 + 14 个 Lumix look，真实 3D 色彩表，由相机自己的色彩硬件应用。
- 胶片架分组：Colour / Slide / B&W / Cine / Lumix / Creative。
- 详情页：色调曲线对比 + 24 色色卡。
- 微调：强度 0–100、同一胶片的其他扫描版本、Film WB（按胶片特性预置
  白平衡偏移）、WB 冷暖 / 色调滑块。
- 颗粒（照片）：胶片默认 / 关 / 低 / 标准 / 高；类型：Lumix（自算细颗粒，
  仅亮度）或 Rough（相机自带颗粒级）。只影响 JPEG，RAW 不动。
- 纹理（视频/实时）：减噪更少、细节更多。
- 色调调整器：对比度、阴影、高光、中间调、黑位、白位 + 实时曲线。
- 色彩混合器：8 个色带的饱和度与色相。

**Live LUT（实时 LUT）**
- 内置 300+ LUT（胶片、观感、伪色）+ 2 个 V-Log LUT。
- 自带 LUT：卡上 `LUTS\` 目录放 `.cube`（2–65 点），扩展名用 `.CUB`，
  主名 ≤8 字符。
- 基底：相机风格（叠在 Photo Style/胶片上）或 V-Log L。
- 不透明度 0–100%，整条链路的色卡预览。

**隐藏的照片风格**
- 真 V-Log L 曲线 + V-Gamut LUT；V-Log L（709 色）。
- Cinelike D / V 出现在相机自己的 Photo Style 菜单里（带名称和图标）。
- L.Monochrome D 曲线（菜单名仍显示 L.Monochrome）。

**视频**
| 功能 | 说明 |
|---|---|
| Open gate 4:3 24p | 3328×2496，接近全传感器高度（裁切 1.11）。需先设 Rec Quality=4K 24p、Aspect Ratio=4:3；不能与 4K Photo 同用 |
| 4K 24p | 24.00p 裁切 / 23.98p 全宽 / 24.00p 全宽（16:9）；含 24.00p 回放修复 |
| 4K 码率 | 125 / 150 / 200 Mbps（所有 4K 模式，含 4K 24p 与 open gate）；需 V60+ 卡。**b20 起对用户隐藏并强制 "Camera"**：b18 实机 125M 录制即停，之后每次录制都停，表全部还原/电源开关重启都无效，只有拔电池；`br_experimental` 仅 USB/仿真（`feat.c:424-431`，2026-12-19 读源码更正） |
| 隐藏画质 | FHD 60p/30p/24p 200M ALL-Intra、FHD 100M / 50M、HD 720 60p（MP4） |
| 取消 29:59 时限 | — |
| Synchro Scan | 快门 = 1/频率，0.1 Hz 步进（创意视频模式），用 DISP 预览 + 拨盘调 |
| 麦克风自动电平关 | 固定增益 |
| Ultraviolet | open gate 专用的紫色创意效果（换传感器色彩相位） |

open gate / 4K 24p / 隐藏画质互斥，不能开时会说明原因。

**叠加层**：画框参考线（2.39:1、2:1、1.85:1、16:9、4:3、1:1、4:5、9:16）、
画框外压暗（20%…全黑）、安全区（90% / 80%）、录制红框、状态角标。
只画在相机没有内容的地方。

**曝光与对焦**：M 档曝光补偿、Auto ISO 最低快门、ISO 自动上下限
（照片/视频）、各测光模式曝光偏移、AF 点放大（Fn）、夜间模式（红色屏幕）、
**NOVA Fn**（两个 Fn 键可指定 32 种功能：AF 点放大、夜间模式、
11 个一键白平衡、10 个一键 Photo Style、录制、录制/回放、操作锁等）、
相机设置保存到卡（`NOVACSnn.BIN`）并校验。

**界面**：语言、菜单风格（NOVA / Lumix S9）、强调色（Lumix 黄、Leica 红、
Teal、Mono）、打开方式（按住 MENU / DISP / Fn1）、实时取景状态角标、
启动指示（关/LED/屏幕/两者）、触摸控制、**相机菜单主题**（把相机自带菜单
改成像新机型，五档）。

**S9 风格菜单**：短按 MENU 打开一个现代菜单，含**全部 145 项相机设置**
（Photo / Video / Custom / Setup / Playback 五个标签）、一个 NOVA 标签、
**My Menu**（收藏项可增删排序，存在卡上）。长按 MENU 仍开 NOVA 自己的菜单。

**工具**：NOVA 设置、恢复默认、**USB 摄像头（1080p 30fps MJPEG）**、
保存/校验相机设置、关于（版本、固件、**快门数**）。

**易用性**：触摸菜单（大磁贴、86 像素行、大 − / + 按钮带按住重复、
动量滚动、左边缘滑动返回）；DISP 预览把菜单缩成一行以便看画面。

### 4.1 数据模型

- `menu.h:3-14`：`item`（label/type/flags/icon/val/choices/min/max/
  step/unit/changed/sub/help/info）和 `page`（title/icon/items/n/side/sub）。
- 类型：TOGGLE/CHOICE/INT/ACTION/SUB/INFO/HEADER。
- `val` 直接指向设置变量；`changed` 是编辑后的动作；`sub` 是子页；
  `help` 是说明；`info` 是动态值。
- 页面内容在 `pages.c`：looks/video/expo/focus/overlay/display/tools/about；
  `TABS[]` 八页（`pages.c:269-277`）。

### 4.2 导航 / 编辑

- 屏幕：HOME/PAGE/SHELF/DETAIL/LUT/APP；section 最多 12，导航栈 10
  （`menu.c:65-73`）。
- `enter`/`build_view`/`build_lut`/`build_home`；`push`/`pop`/`home`/
  `open_section`/`menu_goto_tab`（`menu.c:330-374`）。
- `activate()`（`menu.c:431-444`）：TOGGLE 直接改；CHOICE 3 个以内
  直接循环，否则 open_picker；ACTION 危险项先 confirm；SUB push；
  INT 触摸开 adjust，按键直接 step。
- `change`/`set_int`/`value_text`；picker/confirm/adjust 三个 sheet；
  `menu_key` 优先级 S9→closed→HALF→app→confirm→adjust→picker→
  compact→DISP peek→Fn2 back→screen（`menu.c:571-593`）。
- 行/预览/滚动：`prow`/`lrow`/`draw_list_rows`/`ui_row_highlight`；
  预览 `page.side`；滚动 `more_marks`/`ui_scrollbar`。

### 4.3 渲染

- 逻辑全屏 720×480，但按 band 渲染；`gfx.c:13-15` band/target；
  `gfx.c:28-109` blend/rect/rounded/gradient；`gfx.c:110-244` 文字/图标；
  `gfx.c:254-360` 圆/环/多边形/线；`gfx.c:362-374` present。
- 字体/图标是生成数据：`asset_blob` 134,272 B，`asset_blob_s9`
  73,029 B，`icons_M` 32,536 B；菜单主字体约 67 KiB。
- **128 KiB 预算下不可直接搬**：仅 asset_blob 就超 128 KiB；
  48 行 band 138 KiB 也超。

### 4.4 G95 对应

- 当前 3 行（LUT OFF / VELVIA 50 / ACROS），32 位标签位图约 72 KB；
  d-pad 上下选，SET 关，AF/AE 只开门。
- 24 look 需要：8 位标签掩码（省约 58 KB）→ 3 行窗口滚动/分页；
  数据驱动，不写 24 段分支。
- G95 是整幅双缓冲直写（1024×768×4×2），没有 band 缓冲；
  这比 NOVA 的 48 行 band 更省插件内存。

---

## 5. LUT

### 5.1 唯一写入口

- `feat_ip_edit()`（`feat.c:595-604`）；只从 `cur_plan` 读
  `packed/flags/serial`，调 `lut3d_apply_packed()` + `lut3d_set_flags()`。
- 固件 hook：`0xe6842` 原始 `bl 0xf7024`；`p_ip_hook()` 换成 BL 到
  `ip_tramp`（`fw.c:270-285`；`tramp.S:21-30`）。运行在 IP tasks 34/35，
  **必须短且可重入**。

### 5.2 section 布局

- `image+0x14e4`；`+0x000` unit、`+0x004` flags、`+0x006` u16、
  `+0x008` mode、`+0x00c..+0xb70` 729 nodes、`+0xb70` 8 B signature；
  **`+0xb78` 起属 builder，禁止写**（`lut3d.c:4-16`）。
- 节点打包：`grp_order={0,4,1,2,5,6,3,7}`；硬件轴 `a=Y`、`b=Cr`、
  `c=Cb`；输出 `u16 a` + `u16 bc`（`lut3d.c:21-45`）。

### 5.3 flags

- `0x05` 是 builder 默认，硬件实测仅 chroma、luma 不替换；
- `0x07` 是完整绝对 Y/Cb/Cr，NOVA 生产值；
- `0x0f` 的 bit3 表示 signed 6-bit delta；
- `lut3d_apply_packed()` 先写 `0x05`，`feat_ip_edit` 再覆盖为 `7`
  （`lut3d.h:38-43`，`feat.c:918`）。

### 5.4 签名与 serial

- `+0xB70..+0xB72`=serial[23:0]，`+0xB73`='L'（比较忽略），
  `+0xB74`=0x5800|serial[31:24]，`+0xB76`=0x4C33；
  固件比较 bytes 0-2、u16@4、u16@6（`lut3d.c:48-57`，`:14`）。
- serial 初值 `0x4E560000`，**每次表内容变化 `++lut_serial`**
  （`feat.c:557,926-927`）。
- 硬件只有签名或 mode 变化时才重载 729 节点（`lut3d.h:29-33`）；
  **flags 不缓存**，每次 push 写控制寄存器（`lut3d.c:82-85`）。

### 5.5 胶片应用 / 强度 / WB

- `feat_apply_look()` 先恢复 factory rows/families；LUT 胶片
  (`LK->lut>=0`) 用 `LK->rec`（Standard）、`lstr=100`，Strength 只作用
  于 LUT；tone-record look 才用 `rec_blend` 混合 42 B 记录
  （`feat.c:133-168`）。
- live/JPEG 同一漏斗：`feat_ip_edit()` 忽略 `type`；unit 0=live/movie、
  1=stills，由 builder 写；tone 记录写 `PS_A|PS_B|PS_C|PS_D`
  （`feat.c:597`，`lut3d.c:5-7`，`pstyle.h:36-46`）。
- Strength：Film Strength 用 `lut9_strength()` identity→film
  （`feat.c:924`，`lutc.c:51-58`）；Live LUT Opacity 用
  `ui_lut_strength` + `lut_blend()`（`feat.c:838-847`，
  `menu.c:19,416,450-451`）。
- WB：`film_wb_of()` 按 look id 给 `(ab,gm)`，按 `look_strength`
  缩放；`wb_scale3()` 从原始 `+0x4C..+0x52` 写 `+0x10/+0x2E/+0x44`，
  幂等（`feat.c:559-587,907-915`，`lut3d.c:136-162`）。

### 5.6 G95 对应

- live `0x8405C506` BL + still `0x8405C99E` 尾跳都到 `0x8405BB78`；
  section 布局与 NOVA 同构（unit/flags/mode/729/signature）。
- **still 尾跳必须用 `b.w` 分支**，不能改 BL（会覆盖 LR，已死机）。
- G95 固定签名 `0x4C000001/0x4C335800` 会冻结 still 首张表；
  已修为 per-look serial（`S_SERIAL`，installer 和选 look 时 ++）。
- G95 当前 per-look flags：OFF=0 / Velvia=7 / Acros=5；NOVA 的
  `0x0F` signed delta 模式未验证，不要照搬。
- G95 的 commit `0x041DBB78`（运行时 `0x8405BB78`）调 `0x041DBA66`（运行时 `0x8405BA66`），后者读 `sec+0xB70`、
  调比较器 `0x0437F20C`，与 NOVA 的签名缓存规则一致。

### 5.7 风格与 RAW（2026-12-28 用户提问，实拍验证）

- NOVA 的说法：风格处理只进 JPEG，RAW 不动 —— `README.md:75`
  （“JPEG only, RAW stays untouched”）、`docs/features.md:46`
  （“JPEG only; RAW files are never touched”）。
- 机制上 G95 相同：look 套在显影提交路径（live/still → `0x041DBB78`），
  RAW 由传感器数据落盘，不经过这一步。
- **本机验证**（`research/evidence/raw_look_verification_2026-12-28.json`，
  脚本 `.../raw_look_verification_2026-12-28/rw2_look_check.py`）：
  用户用 False colour 风格经手机 App 遥控拍的 `P1104710.RW2/.JPG`——
  RW2 里内嵌的 1920×1440 预览 JPEG 平均 RGB (27.2, 102.7, 141.5)，
  与相机 JPG (27.0, 102.7, 141.2) 一致（都带风格）；CFA 均值（减黑电平 145）
  R 132.3 / G 284.0 / B 127.7；79,134 个 16×16 块的 R−B 标准差 51.5 DN，
  偏红 > +20 DN 的 20,136 块、偏蓝 < −20 DN 的 18,127 块 → 原始数据是完整彩色。
- 用户观察：Windows 看图软件打开 RW2 时“先蓝一秒、再变彩色”——
  先显示文件里现成的预览（带风格），再换成看图软件自己解码 RAW 的结果。
  手机只显示预览，所以一直是蓝的。这是正常现象，不是文件损坏。
- 想让 RAW 也带风格只能在电脑后期里加；相机不会把 look 烤进 RAW。
- **2026-12-28 用户用原厂单色模式反向确认**：原厂黑白风格 + JPG/RW2，Windows 11 照片打开
  RW2 同样“先黑白、约 1 秒后变彩色”，JPG 一直是黑白。→ 现象来自“文件内嵌预览 + 看图软件
  自己解码 RAW”，与插件无关；也证明原厂和我们的做法一致（风格只进 JPEG/预览）。
  记录：`research/evidence/raw_mono_style_user_2026-12-28.json`。

---

## 6. 胶片库 / 数据库

- `filmdb.c`：96 行，仅 UI 标签（`filmdb.c:101`）；`can.c:232-239`
  校验名字与 `looks` 对齐。
- `looks.c`：96 行执行数据（`looks.c:103`）；82 胶片
  （73 LUT / 8 Recipe / 1 Camera）+14 Lumix；包 326 记录
  （`looks.h:18`）。
- look→表：`looks[i].lut` 是 `NOVALUTS.BIN` 规范记录号；`lutname`
  运行时校验；名字不符时 `feat_film_lut_index()` 重搜；变体 `var[]`
  仅在未 shift 时使用；`feat_lut_table()` 定位 `8 + idx*2212 + 24`
  读 2187 B（`feat.c:706-718,691-695`）。
- 颗粒：`grain.c`/`monograin.c`；功能开关：`feat.c`。

**G95 对应**：24 个富士 look 表已嵌入 `lut_multilook2`（每张 2916 B），
拍照驱动自动换 look；但旧构建固定签名，测试前必须移植 serial。
3 行菜单只放 3 个 look；24 look 需要标签压缩+分页。

---

## 7. 任务 / 内存预算（为什么不能整套搬）

- NOVA 常驻 `nova_task`：`static u8 nova_stack[0x6000]` = 24 KiB，
  prio 150（`fw.c:570,604-610`）；实测最坏 7.3 KiB。
- band 缓冲 138 KiB（720×48×4）；asset_blob 134,272 B；
  asset_blob_s9 73,029 B；icons_M 32,536 B。
- 完整 NOVA 镜像约 608,848 B（build 4），build 2 约 392.5 KiB。
- G95 插件窗口 128 KiB，**不能放完整 NOVA**；只能放：
  - 最小菜单 + 2–3 张表（当前 90,112 B）；
  - 或 24 表 + 8 位标签（预计 78 KB 表 + 少量标签，需重新算）；
  - 不能放 138 KiB band、134 KiB asset_blob、canister 纹理。

---

## 8. 安全 / 恢复

- 所有代码写走 `p_code_patch`：journal 原字节 + 全核 I-cache 失效。
- hook 先原函数；失败尾调用原函数。
- 不在 key-scan 做 FS/显示/大拷贝。
- 显示冻结有 dead-man：`DISP_DEAD_MS 3000`、`DISP_REL_TIMEOUT_MS 1500`、
  `DISP_HANDOVER_ANY_MS 400`；release 超时清透明，不复制半帧。
- 四个 violation 计数器（shadow/swap/layer/srcpin）必须为 0。

**G95 对应**：地址审计 + 预检（hook 原字/模式/prologue/ABI/首帧）+
60 帧 settle + drawn gate + hold cap 1200 + consumer 只改拷贝。
**差距**：G95 没有 dead-man/交还整帧；菜单长期驻留前要补。

---

## 9. G95 移植结论（按优先级）

1. **已可直接用**：key-scan 先原函数后处理；menu 数据驱动；
   LUT section/flags/签名规则；swap 冻结 + 回写 idx。
2. **必须改**：键值、地址、surface 尺寸/stride、ks 处理方式
   （G95 不能改 ks）、长按模型（事件驱动）。
3. **不能搬**：24 KiB 常驻任务、48 行 band、134 KiB 字体、canister、
   GX80 地址常量。
4. **值得补**：`NOVA.RUN` 崩溃环、DISP 安全启动、dead-man/交还整帧。

---

## 10. 源码索引（file:line）

| 主题 | 文件 |
|---|---|
| 跳板/缓存 | `developer/src/tramp.S:6-30` |
| 入口/补丁/任务 | `developer/src/fw.c:1-2,78-91,185-255,270-285,369-392,426-491,493-616` |
| 平台常量 | `developer/src/plat.h:44-46`；`gx80_state.h:33-37,203-210` |
| 显示 | `developer/src/disp.h:1-28,54-57`；`disp.c:11-347` |
| 菜单模型 | `developer/src/menu.h:3-14`；`menu.c:65-73,138-176,185-277,330-374,431-593,717-833,895-985,1000-1356,1399-1420` |
| 页面内容 | `developer/src/pages.c:82-109,152-277,287-294` |
| 图元/文字 | `developer/src/gfx.c:6-374`；`assets.h:3-35`；`assets.c:9-120` |
| UI 控件 | `developer/src/ui.c:10-37,99-159,233-262,273-359` |
| LUT | `developer/src/lut3d.c:4-162`；`lut3d.h:29-43`；`feat.c:133-168,557-604,691-718,838-847,907-927`；`lutc.c:51-58` |
| 胶片库 | `developer/src/filmdb.c:101`；`looks.c:103`；`looks.h:18`；`can.c:232-239` |
| 文档 | `INSTALLER.md:101-120`；`DEVELOPERS.md:154-171`；`ENGINEERING-NOTES.md:9-10,123,279` |

## 11. 本机证据/对应文档

- `research/map/g95-key-bits.md` — G95 键位
- `research/map/g95-swap-hook-static.md` — G95 swap
- `research/map/g95-lut-two-path-static.md` — G95 live/still
- `research/evidence/lut_signature_gx9_finding_2026-12-12.json` — 签名修复
- `research/docs/STATUS-2026-12-12.md` — 总状态

## 12. 4K 全宽读出（`c24` full width）与 4K 码率失败态（2026-12-19 补记）

> 目的：G95 无裁切 4K（全宽 16:9 24p）的前人机制登记。以下均为读源码所得；
> 地址是 GX80 的，只当线索，G95 对应物必须在本机重新定位。
> GX9（同 IMX269 传感器）的移植状态见 `prior-art-gx9.md` §12。

| NOVA 文件/函数 | 做什么 | G95 对应物 | 相同/不同 | 本机验证方法 |
|---|---|---|---|---|
| `feat.c:404-423` `c24_apply()` | 4 选项（关 / 24.00p 裁切 / 23.98p 全宽 / 24.00p 全宽）；前置检查：未录像、Rec Format=MP4、与 Open Gate / 隐藏画质互斥、全宽需机身 Aspect Ratio=16:9 | 未做；菜单结构可借 | 相同（前置条件同类） | 每条拒绝原因有独立错误码 |
| `expo.c:49-55` `PE24`/`PA` | 把引擎键 0x79 的引擎模式 44 改指原生 24.00p 模式 39（per-mode 结构全部原生，只差速率字段）。只改编码 entry 的速率字段会留下 23.976 的 per-mode 结构 → 挂死（video-fix 4） | postboot2 模式表 `0x04F96E90` + 查表 `0x04D2ABCC`（`g95-video-format-survey.md` C2）；3840×2160 24.00p entry 已在 C1 | 部分同构：G95 有 mode 表，但"引擎键→模式行"未定位 | 读 `0x04D2AC8C` 的上层、找 G95 的键行 |
| `expo.c:59-64` `PT8` + `expo.c:102-115` `build_newrec()` | 时序记录改 24.000：帧时钟 (VD−1)·H + L @66 MHz（3570·770+1100 = 2 750 000）；运行时拼 newrec/newsub（模式 9 29.97 的窗口字段 + 模式 8 23.98 的 12 个速率字段） | 未定位 | 不同/未证 | 找 G95 时序表（VD/H/L） |
| `expo.c:68-84` `PFW`（全宽组，12 站点） | 相机 id 码 0x0b→0x0d（代码行 `0x2809c0`）；读表 row 14 → 新 LVM 35；LVM 35 五字段 = (sensor mode 9, 24, 2398, {3,1})；时序表 row 21 → NEWREC；**per-LVM 传感器驱动 id 表** index 35 原为 0xffff | 读出表 `0x04848E96..0x04849316`（stride 0x120，含 `5280×3044` 10-bit 全宽行，`g95-imx269-readout-survey.md` §2）；v8.8 用过同一个驱动 id **值** `0x40000024` | 同构（五张 per-LVM 表 + 时序行表 + 驱动 id 表）；**G95 已定位（2026-12-19）**：per-LVM 五表 `0x048453C8`/`0x048454E4`/`0x04845572`/`0x04845654`/`0x04845770`（71 槽，与 GX9 分配逐槽一致），时序行表 `0x0484AF38`（33 行 + 哨兵模式 12）；原厂 4K = 模式 11 窗口 4204×2366（约 1.256× 裁切），GX80 模式 9 的对应物 = 模式 4（窗口 4204×2984，仅 29.97/25p）；“规格键 → LVM”的读出行表在 G95 未找到。见 `g95-4k-readout-tables.md` | 扫 0xffff 终结的并行小表、驱动 id 表的消费者 |
| `expo.c:77-80`（注释） | **踩坑**：新 LVM 没有传感器驱动 id → 全宽片 `P1830547` 是花屏；修法：给它同读出的 29.97 LVM 33 的 id `0x40000024`（同读出，只加长 VD） | v8.8 实机"Mode 4 驱动 ID 仅适配 29.97p → 间歇花屏"、v8.7"采集窗口补丁"均已证伪 | 相同故障类别（花屏）：不能靠寄存器覆写，要走 LVM 槽 + 驱动 id + 时序记录 | 仿真断言新槽五字段齐全且与驱动 id 配对 |
| `expo.c:129-137` `first_bad()` / `c24_set()` | **先全组校验再写**：任一站非 stock → 一个字节都不写（返回 `C24E_*`）；还原对称 | 插件安装器已用同法（原字校验） | 相同 | 现有审计/lint |
| `feat.c:424-431`（b18/b20） | **4K >100M 失败态**：b18 实机 125M 录制即停，之后每次录制都停；表全部还原、电源开关重启都无效，只有拔电池；怀疑 w17=3/4（原生 200M FHD entry 保持 w17=2）。per-mode 记录 `mode_rc 0x33c83a` / `mode_r12 0x33dca8` | v6.0 `0x0424C2B6` 旁路同样症状（`incident_2026-12-15_v60_125m_encoder_stall.json`）；G95 entry 的 `+0x4C`/`+0x50` 字段语义未解析 | **相同**（同款失败态）；G95 的 per-mode RC 记录未定位 | 先定位 per-mode RC 记录；不再裸旁路钳位 |

| `opengate.c:1-30`（文件头注释） | **开门 4:3 的完整链条**：规格键换成固件自带的 3328×2496 4:3 24.00p 键；`0x36bc7a` 影片宽高比改 4:3；`0xfa7fa`“采集窗口 16:9 请求 → 4:3 索引”（`movs r0,#2`→`#0`）；传感器行窗口在驱动 case 5（`0x1090f8`）里是 4 个 `movw`（首行/末行/N-1/N）；**采集请求 4128×3096（307 Mpx/s）才干净，整窗 4592×3448（380 Mpx/s）会丢很多帧的下半部** | G95 对应物已定位：宽高比→索引 `0x041B59B8`（项目 `CAP_ASP_SITE 0x041B59E2` 即其中 `movs r0,#2`）、采集请求 `0x041B59F2`（`CAP_WIN_SITE 0x041B5A64` 在内）；传感器驱动里的窗口 `movw` **未定位** | 机制同构（v9.2+ 已按此做出 Open Gate 4:3）；G95 的像素率：全宽 16:9 24p = 362–377 Mpx/s，落在前人“干净 307 / 丢帧 380”之间 | FMEA 必须写像素率预算；见 `g95-4k-readout-tables.md` §8.5–8.6 |

**对 G95 的结论（2026-12-19，当晚修订）**
- 无裁切 4K 在 GX80 是**已出货功能**，但它靠的是 GX80 自己现成的读出（模式 9）。G95 上同一读出的窗口是
  4204 宽（= 5280 的 79.6%），所以 `PE24 → PT8 → PFW` 这套**同构搬过来仍然是 1.256× 裁切**——本项目现行的
  Open Gate 4:3 就对应这个层次。要真无裁切，必须先回答“G95 的读出能不能宽于 4204”，这取决于传感器驱动里
  写窗口的代码（未定位），不能靠前人的表。关键教训不变：新 LVM 槽必须带传感器驱动 id + 自洽时序记录，
  否则花屏（与 G95 v8.8 同类）。
- 10-bit / 4:2:2：`third_party/repos/nova/developer/src` **无任何位深/色度格式处理**
  （搜索词 `10bit|10-bit|bit_depth|chroma_format|High422|profile_idc|422`，
  命中仅为字库/地址噪声）→ no prior art。
  2026-12-19 追加：NOVA 的 `feat.c` 只有隐藏 FHD 质量（FHD 200M ALL-I 等），不含 10-bit；
  同代 GH5S（Yi Peng）/G9 的 10-bit 都是原生 10-bit 档 + 换码/改描述符，见
  `prior-art-gh5s-yipeng.md`、`g95-10bit-hardware-recheck.md` §10–§11。

## 13. 桌面安装向导的可用做法（2026-12-28 补记，界面整理时用到）

- `third_party/repos/nova/installer/README.md`：引擎是 `gx80inst`，支持
  `python3 -m gx80inst wizard`（文本引导）和 `install --dry-run`（演练）。**一屏一步**、
  可演练，是这次 G95 向导“每步只做一件事 + 明确下一步”的来源。
- `third_party/repos/nova/docs/installation-first-time.md`：第一段就写 “You do not choose anything:
  the installer finds out which camera and firmware you have”；开头是免责声明 + 许可，
  然后是“哪些相机可用”的表，最后单独一节 “Troubleshooting/Removing”。**风险与前提写在页面上、
  失败单列**，与 G95 的「安全红线」「官方固件从哪里来」「相机怎么用」三节同构。
- 差异：NOVA installer 不要求用户自备官方固件（项目自己分发签名包），没有 LUT 编辑器和
  “相机黑屏后怎么做救砖卡”的分支；G95 向导必须自己处理这两件事，所以多了 LUT 管理/救砖两页。
- 未借用任何地址、按键、时序或原文；只借“一屏一步 / 先清单 / 失败单列”的组织方式。
- G95 侧落地：`g95-wizard/app.py` 顶部注释的三档规则 + `InfoTip`/`Fold`/`link_btn`；见
  `research/stages/WIZARD_UI_2026-12-28.md`。
