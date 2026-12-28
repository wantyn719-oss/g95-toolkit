# 前人资料 ③：S5 / Luminol 关键节点 → G95 对应索引

> 用途：把 Luminol（Panasonic DC-S5/S5D，MC801，官方 V2.90）当作**资料库 /
> 灵感库**。先看 §0 速查表，再按节点查源码/文档位置，最后看“G95 对应”
> 和“能不能搬”。
>
> Luminol 仓库：`third_party/repos/luminol`（MIT）。读取 checkout：
> `292e96e`（2026-12-12）。目标机是 4 核 Cortex-A7：
> CPU0–CPU2 跑 μITRON RTOS，CPU3 跑 Linux 3.18；G95 的硬件/固件代际不同，
> **所有 S5 地址只当线索，不能照搬**。
>
> 配套文档：`prior-art-g85-nova.md`、`prior-art-gx9.md`。

## 0. 速查表（先看这张）

| 节点 | Luminol / S5 的做法 | G95 对应 | 状态/能否搬 |
|---|---|---|---|
| 一次性底座 | Stage-1 loader `0x070FA000` + Safe-Updater；只改 `[03] program`/`[30] rootfs1` | `68eb2f0a…` 底座（bridge/payload） | 已刷；机制不同 |
| 卡上核心 | `A:\S5_DK.BIN`（`S5DK` 头，CRC，entry） | `G95LDR.BIN`（`G95P` 头） | 实机 PASS |
| 插件 | `MODS\LIST.TXT` + `S5P3` 可重定位插件，最多 24 个 | 单个 128 KB 插件 | 不能整套搬；可借 LIST/CRC/槽位 |
| 插件 ABI | 11 域 Service Registry + `S5CoreApi` | 无；直接调固件函数 | 不能搬；借“所有权/生命周期”思想 |
| 菜单入口 | **劫持原厂“在线使用手册”菜单项** `0x0685942A`，字符串 lookup 改成 “Luminol” | 当前回放+AF/AE 菜单；原厂菜单入口未找到 | **最值得借鉴的路线 A** |
| 菜单绘制 | OpenVG overlay，挂 `eglSwapBuffers 0x064C3CDA`；原生 FDL 矢量字库 | 回放 swap 冻结 + 双缓冲位图 | 借“原生字体/overlay”思路 |
| 按键 | 物理 key packet + poll gate `0x06642F5C`；consume 0/1/2；长按 500 ms | key-scan `0x83F78EF6` + consumer 拷贝 | 借“整包 consume/开关守卫” |
| LUT 监看 | AVIO 9³ 6-bit（`0x7C050800`）；三处 live hook | live LUT `0x8405C506`，729 节点 | 机制可借；格式/地址不同 |
| LUT 直出 | CDU 17³/33³ Direct-YCbCr，photo pass | still `0x8405C99E` b.w，729 节点 | G95 没有 17³/33³ 证据 |
| 视频解锁 | `v_patch`：6 处 hook + 零 hook 数据表补丁 + anchor 守卫 | 未做 | 方法可借；G95 地址待找 |
| 安全 | Safe-Updater、EEPROM 备份、55 条红线、QEMU、连续失败熔断 | 预检/审计/settle/no-op | 借“连续失败熔断/红线表” |
| 内存 | Core 256 KiB + 插件 1,012 KiB + 16 MiB heap + 1 KiB 栈 | 128 KB 插件 | **不能搬** |

---

## 1. 机器与总体架构

- S5/S5D：MC801，V2.90，4 核 Cortex-A7；CPU0–2 μITRON，CPU3 Linux。
- Luminol 分两层：
  - **Stage-1 loader**（`0x070FA000`，8 KiB 区，实占约 1.1 KiB）：
    只在第一次按键/软键时醒来，校验并加载 `A:\S5_DK.BIN`（回退 B:），
    同步四核 I-cache，跳 `s5_devkit_main`。
  - **Stage-2 core**（`A:\S5_DK.BIN`，`0x07100000..0x0713FFFF`，256 KiB，
    payload 约 80 KiB + bss 约 49 KiB）：**不创建自己的常驻任务**，
    寄生在原厂 `uiTSK` 心跳 `0x06475E62` 上；动态 Hook 引擎 + UI +
    插件管理器 + 服务注册表都在这个心跳里跑（`core/core_main.c:454-541`；
    `sdk/src/s5_ui_mgr.c:2351-2404`；`sdk/include/s5_sched_abi.h:19-25,51-52`）。
- 之后所有功能 hook 都在 RAM 动态安装，**NAND 不再改**。
- 关键源码：`loader/s5_devkit_loader.c:1-10,130-268`；
  `core/core_main.c:46-236,454-541`；
  `docs/reference/memory-map.md` 第一、二节。

**G95 对应**：底座 `68eb2f0a…` 在 postboot1 `0x30` 处 `bl 0x047C0000`，
bridge/payload 读卡上 `G95LDR.BIN`、校验 `G95P`、写 guard、跳插件；
第一次 Playback 加载。G95 也没有独立常驻任务，只有单个插件——
S5 的“寄生原厂 UI 心跳”正好是 G95 可以借的架构，而不是自己开任务。

---

## 2. 加载 / 校验 / 防砖

### 2.1 Stage-1 loader

- 两个触发点（`loader/s5_devkit_loader.c:257-268`）：
  - 软键 `0x064759C6`（`ldr_soft_key_boot`）；
  - 物理按键 gate `0x06642F5C`（`ldr_phys_key_boot`）。
- 打开 `A:\S5_DK.BIN` / `B:\S5_DK.BIN`，读 `S5DK` 头，检查：
  magic、ABI、`load_addr == S5_MOD_LOAD_ADDR`、payload 大小、
  `bss_size`、entry 在 payload 内且为 Thumb（`:130-254`）。
- 分块读入，CRC32 校验；清零 BSS；`ldr_icache_sync_smp()` 做
  `ICIALLUIS/ICIALLU/BPIALLIS/BPIALL + DSB/ISB`。
- `S5BootGuard`（`0x07202000`）：连续失败计数；两次失败进 safe_mode，
  不再加载；成功后清零（`:144-152`）。
- 源码：`loader/s5_devkit_loader.c:130-268`；
  `s5_devkit_abi.h`；`docs/user/install-and-rescue.md`。

**G95 对应**：G95 的 bridge/payload 也有读卡、`G95P` 校验、CRC、
cache 刷新；但**没有连续失败熔断**。可借：在 `A:\G95RUN.TXT` 或
RAM guard 里记 `starting/ready`，上次未 ready 就 skip（NOVA 的
`NOVA.RUN` 也是同一思想）。

### 2.2 Safe-Updater / 刷机安全

- S5 更新包 48 个组件；Safe-Updater v2.1 在 PC 和机内双端校验：
  头字段、48 组件元数据、CRC、分区白名单、Phase C 校准保活、
  23 个硬锁分区、55 条运行时红线。
- 机内硬门禁：`0x068C7274 → B.W 0x070F8000`，实占 5,224 B；
  校验失败 fail-safe 跳回 `0x068C7236`（`safe-updater/docs/SPEC.md:85-98`）。
- 首次刷底座前强制备份 EEPROM 校准；刷写要求电池 ≥80%。
- 严禁 `MC801e.upd`；救砖只用 `MC801.upd`。
- 源码/文档：`safe-updater/docs/SPEC.md` 第一、二节；
  `docs/user/install-and-rescue.md`。

**G95 对应**：G95 已有官方救砖包 `MC381.upd`、服务模式、policy 注入、
地址审计、预检；但没有 S5 这种 48 分区/红线表。可借：
把“不可碰地址/函数”做成显式 redline 表，构建时审计。

---

## 3. 插件框架 / ABI

### 3.1 `S5P3` + `LIST.TXT`

- 只读 `A:\MODS\LIST.TXT`（回退 B:），**不自动扫描目录**；
  未列出的 `.s5p` 永远不加载。
- 每个插件是 `S5P3` 可重定位 ELF 风格载荷：32 B 头、payload、relocs；
  加载时做 `R_ARM_ABS32` 重定位、CRC32、I-cache 同步，
  再调 `s5_plugin_entry() -> on_register(ctx)`；
  `on_config_ready()` / `on_deinit(reason)` 是生命周期钩子
  （`sdk/include/s5_plugin_abi.h:64-105`；
  `sdk/src/s5_plugin_mgr.c:419,611-616,634-708`）。
- 3 段插件 arena 共 1,012 KiB，最多 24 个插件；Best-Fit + 合并；
  卸载/热重载不留下中间洞。
- 每个插件有 4 KiB KV（A/B 双槽）、`on_deinit(reason)` 善后契约；
  Core 在卸载/热重载/关机前统一回调；卸载前等待 UI/回调/调度器静默，
  超时进 `S5_PLG_QUIESCING`，不覆盖仍在用的代码页
  （`s5_plugin_mgr.c:634-708`）。
- 源码：`sdk/src/s5_plugin_mgr.c:1-7,457-479,419,611-708`；
  `docs/guides/plugin-development.md:25-85,250-260`；
  `docs/reference/abi-v3.md` 第 2、3 节。

**G95 对应**：G95 没有多插件管理器；一个 `G95LDR.BIN` 就是全部。
128 KB 也放不下 1 MiB arena。可借：
- `LIST.TXT` 式的显式白名单/顺序（未来 P3 插件管理器）；
- `S5P3` 的“头 + payload + CRC + entry”自校验；
- 每个插件独立状态/清理的契约（G95 可先做单插件版本）。

### 3.2 ABI v3 / Service Registry

- 11 域服务：hook、heap、fs、kv、ui、sched、key、photo、net/bt、
  service、log 等；插件只通过 `const S5CoreApi *api` 调用
  （`core/core_main.c:46-236`；`sdk/src/s5_service.c:144-222`；
  `sdk/include/s5_plugin_abi.h:263-369`）。
- Core 按调用者 PC 做所有权记账：谁注册/分配，谁负责释放；
  卸载时自动回收。
- 资源有上限：UI 64 页/512 项/24 HUD；KV 32 KiB/320 项；
  单函数栈 ≤1 KiB；大缓冲走 `s5_heap`（16 MiB）。
- Core 自己没有独立任务：所有服务在 `uiTSK` 心跳
  `0x06475E62` 里跑；调度器也由这个心跳驱动，单次预算约 4 ms
  （`s5_ui_mgr.c:2351-2404`；`core/core_main.c:531-540`；
  `sdk/include/s5_sched_abi.h:19-25,51-52`）。
- Hook 引擎：128 个站点 / 256 个节点，支持 `hook_bl`（调用点）和
  `hook_inline`（函数入口，检查前 4 B 序言无 PC 相对/IT 块）；
  每个站点有 32 B 跳板，Low/High-VA 两池；安装前查红线
  （`sdk/src/s5_hook.c:1-30,429-511`；`sdk/include/s5_hook.h:24-35`；
  `docs/reference/memory-map.md:23-34`）。
- 源码：`sdk/include/s5_service_abi.h`、`s5_plugin_abi.h`；
  `core/AGENTS.md:1-40`；`docs/reference/abi-v3.md` 第 3 节。

**G95 对应**：G95 插件直接调固件函数（FS/LUT/显示），没有服务层。
可借“所有权/清理”的思想，但在 128 KB 单插件里不需要完整 registry。

---

## 4. 原厂菜单入口 + 自己的面板（最重要的借鉴）

### 4.1 入口：劫持“在线使用手册”

- 原厂路径：**设置（扳手）→ 其他 → 在线使用手册**。
- Luminol 在已刷底座之后，不新增菜单项，也不再改 NAND：
  - hook `0x0685942A`（原厂“在线使用手册”调用点）→ 打开自己的面板；
  - hook 字符串 lookup `0x073636F2` / `0x073636AC`，当
    `str_id == 0x084A`（“在线使用手册”）时返回 UTF-16 `"Luminol"`。
- 拔卡/SD 移除后，字符串 hook 不装，菜单自动恢复原厂文字。
- 源码：`sdk/src/s5_ui_mgr.c:31,46,2320-2329,2759-2780,2861`；
  `sdk/include/s5_ui_abi.h:1-20`；
  `docs/user/plugins.md:8-17`。

**为什么重要**：用户一直说“原厂菜单里加设置”或“按键打开新菜单”都行。
Luminol 证明**路线 A 可以不改 NAND、只劫持一个已有菜单项的调用/字符串**，
然后打开自己的全屏面板。G95 目前没找到原厂菜单项调用点/字符串表；
`rootfs2 /usr/pvc/bin/psm` + `MC381_allmenu.xml` 只是线索。
如果以后找到 G95 的“某个菜单项 → 调用”或“菜单字符串 lookup”，
这比“回放 + AF/AE 开门”更接近用户想要的原厂入口。

### 4.2 面板 UI

- 全屏纯黑 `#000000`，Panasonic 琥珀色高亮；可见区 960×640，
  显存 1024×768（`docs/guides/core-engineering.md:60`）。
- 左侧 L1/L2 纵向条，右侧列表每页 7 行；3 级导航栈；
  L1 事件驱动、L2 50 ms 防抖、L3 100 ms（最快 50 ms）+
  FNV-1a 文本哈希，未变不重绘。
- 绘制：hook `0x064C3CDA`（`eglSwapBuffers`），用 OpenVG 在自己的
  overlay 里画；保存/恢复 13 个 OpenVG 状态 + 4 个矩阵
  （`s5_ui_mgr.c:2752-2757,2870`）。
- 字体：直接调原厂 `05_postboot1` 的 **FDL 矢量字库引擎**
  （入口 `0x072A09B6`，另有 `0x072A09F1/0x072A09BF`；上下文
  `0x0B14BF4C`），不嵌字体；源码注释称 UI 部分可做到约 32 KB
  （`s5_ui_render.c:74-105`）。
- 源码：`sdk/src/s5_ui_render.c:1-105`；
  `sdk/src/s5_ui_mgr.c:1-40`；
  `docs/guides/plugin-development.md:250-260`。

**G95 对应**：G95 现在是“回放 swap 冻结 + 1024×768 双缓冲 + 32 位
位图标签”，标签约 72 KB，24 look 放不下。S5 的启发：
- 如果能找到 G95 的原厂字体/OSD 文本引擎，用矢量字/小字模替代
  32 位位图，可省大量内存；
- overlay 的“保存/恢复 GPU 状态”思路可借，但 G95 的 EGL 函数
  必须逐个用导出表核对（我们已经踩过 `eglWaitGL` 的坑）。

### 4.3 输入 / 吞键

- S5 物理按键是 **packet**：b0/b1/b2 三个 bank（held/trig/rep/rel）+
  touch；`S5_VA_KEY_POLL_GATE 0x06642F5C` 是总 gate，
  后面四个 dispatcher（MAIN/REP/ALT/DIAL）。
- 插件回调返回：
  - `S5_KEY_PASS` 放行；
  - `S5_KEY_CONSUME` 清匹配的边沿位，其余放行；
  - `S5_KEY_CONSUME_ALL` 整包吞掉（四个 dispatcher 都不再看到）。
- 面板打开时，物理 gate 返回 1 跳过原厂 MAIN/REP/ALT；
  **快门 S1/S2 例外放行**，让原厂菜单能退出；
  打开后 200 ms 内吸收 SET/RIGHT 的“弹跳”，避免刚打开就误操作。
- 关键实现：裸汇编 wrapper 在 `0x06642F5C` 取 `[sp+0x48]`
  （`s5_ui_mgr.c:2623-2630`），解码 `0x58B` 包（`:2457-2511`）；
  返回 1 → `0x06642F60 cbnz` 跳过原厂分发（`:2590`）；
  四路防穿透 inline `0x0663EB5A/E87E/FE34/E3A6`（`:2633-2700`）；
  200 ms 开门屏蔽（`:2546-2557`）。
- 退出：`Q.MENU` / `PLAY` / `BACK` 保存并关闭；半按快门直接退出回取景
  （`docs/user/plugins.md:8-17`）。
- 源码：`sdk/include/s5_key_abi.h:1-120`；
  `sdk/src/s5_ui_mgr.c:2326,2457-2511,2536-2600,2623-2700`。

**G95 对应**：G95 的 key-scan 是事件驱动，不能改 `ks`；
我们用 key consumer `0x8415114E` 的拷贝清 `0x2F`，只在菜单已画出时生效。
S5 的“整包 consume + 快门放行 + 打开守卫”值得借：
- G95 菜单打开时也应放行快门/半按，避免用户被困；
- 打开后的第一下 SET/方向要吸收，防“开门键弹跳”；
- 但 G95 的 consumer 是否覆盖所有原厂读取路径还没实机证明。

---

## 5. LUT / 照片管线

### 5.1 两套 LUT，不是一套

- **Live View**：AVIO 硬件只支持 **9³（729 节点）× 6-bit RGB**
  的 8-octant 布局，MMIO 基址 `0x7C050800`；`lut17` 的三处 live hook：
  - `0x066AE702`（HLG 门控）；
  - `0x066AE7C4`（V-Log 门控）；
  - `0x066AE7DC`（唯一 `lv_lut_apply` 调用点）。
  严禁 `hook_inline(0x066A07F4)`；抑制位 `0x08AA45B5` 非 0 时
  要延迟推送，不能把 `0x08A9D471` 卡在 1
  （`sdk/include/common/s5_lv_lut.h:33-35,44`；
  `docs/guides/photo-pipeline.md:77-84`）。
- **Still JPEG**：CDU 管线用 **17³ / 33³ Direct-YCbCr** 8-bit；
  Core 统一持有 CDU `0x0677A6E6/0x06890D38` + DAG
  `0x065406CA/0x065406A4`（`sdk/src/s5_photo.c:3-12`；
  `sdk/include/common/s5_photo_cdu.h:37-41`）；插件只注册
  `photo_register` 的 process 回调（`sdk/include/s5_photo_abi.h:106-114`），
  `lut17` 在回调里改 Y/Cb/Cr；EXIF `0x0131` 走 `0x078B25EA`
  （`s5_photo.c:19-20,223-232`）。
- 回放/自动回顾：必须避免对已经烘焙的 JPEG 再叠一层 LUT；
  `s5_lv_lut_on_apply()` 在 `disp_mode == 2` 时恢复原厂 Slot 1，
  直出烘焙时把回放参数压成 `(0,0,0)`。
- **半按快门变色**：S5 上半按 S1 会把 live view 从 60 fps 切到
  240 fps DFD 读出，送进 AVIO 的原始画面本身变了；不是 LUT 寄存器
  能修的，所以最终颜色以 JPEG 为准
  （`docs/guides/photo-pipeline.md:89-93`）。
- 源码/文档：`plugins/lut17.c:1-20,5617-5642`；
  `docs/guides/photo-pipeline.md:77-95,186-230`；
  `sdk/include/common/s5_lv_lut.h`。

**G95 对应**：G95 的 live/still 共用一个 729 节点 commit
`0x041DBB78`（运行时 `0x8405BB78`）；flags 5/7；签名 `+0xB70`。
S5 的“live 与 still 是两套不同精度/不同管线”提醒我们：
- 不要假设 live 的效果等于 JPEG；
- 回放路径必须避免二次上色（GX9 的 `0x0403F7B6` 也是同一教训）；
- 半按快门改变读出/画面是硬件行为，不能靠第二张 LUT 修。

### 5.2 LUT 文件 / 强度 / 风格

- `lut17` 支持 `.S5L`（原生）、`.VLT`（12-bit）、`.CUB/.CUBE`
  （9/17/33/65³ 浮点）；流式解析，切换时一次 rebake；
  堆内保留原表，强度调整只做内存混合。
- 每个 LUT 可标注适用的 Photo Style；`匹配当前格调` 只列匹配项；
  不匹配时直出原图并在 HUD 提示。
- 持久化缓存 `A:\LUT\CACHE\*.S5L`；用源文件大小 + 头/尾 4 KiB CRC32
  判断是否失效（`plugins/lut17.c:120-125,1843-1875,1881-1920`）。
- 源码/文档：`docs/guides/photo-pipeline.md:186-198`；
  `plugins/lut17.c:1-20`；`tools/bake_s5l.py:4-17`。

**G95 对应**：24 look 表已嵌入，但标签/分页未做；强度/风格匹配未接。
S5 的“按风格筛选 + 缓存 + 强度内存混合”是 P4 的参考。

---

## 6. 视频规格解锁（`v_patch`）

- 结构：**6 处 4 B hook + 零 hook 数据表补丁**。
  - 数据补丁 A：`0x067E6DD8` 的 13 个对齐 u32（`0x03FA→0x03FC`），
    解锁 6× 4K/C4K/4K-A 400M ALL-I、3× FHD 200M ALL-I 等；
    不 hook `0x067E6DA4`。
  - 数据补丁 B：`struct_74C[+0x654]` 的 VBV2 refill（只动 0x1056/0x1057）；
    录制中锁定，200M/OFF/热卸载/`dram_sleep` 原子恢复。
  - 6 个 hook：录制时限 `0x06826102`、QID 校验 `0x0646287E`、
    菜单追加 `0x06693104`、HEVC profile/rc12 表、码率上报。
- 安装前跑 **多 anchor 守卫**：11 个 `03_program` 签名 +
  13 个格式表项 + 4 个 VBV2 anchor；任一不符就拒绝，不写任何字节
  （`plugins/v_patch.c:12-52,154-195`）。
- 录制中锁定：`0x0B3939D8 != 0` 时禁止改 VBV2；
  时限解锁还要把 `0x08CC2048` 从 `0x707` 改为 `0x57E3F`
  （`v_patch.c:31,61,938-1254`）。
- 所有 hook 在热卸载/`dram_sleep` 逐字节还原；hook 内零 libc/heap/SD I/O，
  栈 ≤256 B。
- 源码：`plugins/v_patch.c:1-100,938-1254,1598-1620`；
  `docs/design/vpatch-pitfalls.md`。

**G95 对应**：G95 的视频规格/时长还在路线图（P4/P5）。S5 的方法可借：
- **优先数据表补丁，少 hook**；
- 每个站点先做 anchor/原字节守卫；
- 录制中锁定、卸载/关机恢复；
- hook 内不做 SD/FS/大拷贝。
但 G95 的格式表/码控地址必须重新逆向，不能照搬 `0x067E6DD8`。

**10-bit 4:2:2 线索（2026-12-19 回写）**：S5 的 10-bit 是**原生**的（10-bit 4:2:2 ALL-I 档
ID `0x0090..0x00B8`，`desc[+0x24]==1` 判 10-bit，`v_patch.c:454`），`v_patch` 只是在原生
10-bit 档上改码率/追加档位；它没有“从 8-bit 造 10-bit”的做法。G95 侧新证据（207 行表
`+0x14==2` 52 行、判定谓词死代码、postboot2 色深/色度字段）和同代 GH5S 对照见
`g95-10bit-hardware-recheck.md` §10–§13、`prior-art-gh5s-yipeng.md`。

---

## 7. 安全 / 恢复 / 测试

- Safe-Updater v2.1：PC + 机内双端校验；48 组件；23 个硬锁分区；
  55 条运行时红线；EEPROM/校准保活；通道 4 盲刷直通
  （`safe-updater/docs/SPEC.md` 第一、二节）。
- `S5BootGuard`：连续两次失败进 safe_mode
  （`loader/s5_devkit_loader.c:144-152`；`s5_devkit_abi.h:52-53`）。
- 卸载 quiescing：等待 UI 渲染/回调/调度器静默，超时进
  `S5_PLG_QUIESCING`，不覆盖仍在用的代码页
  （`s5_plugin_mgr.c:634-708`）。
- QEMU `pvc03v` 全链路 + L2 20 套 + L3；构建有 5 道静态门禁
  （8.3、SoftFP、栈 ≤1 KiB、reloc 白名单等；
  `tools/build_devkit.py:797-825`；`docs/guides/testing-and-qemu.md:69`）。
- 恢复：拔卡回原厂；官方 V2.90 刷回；通道 4。
- 源码/文档：`safe-updater/docs/SPEC.md`；`docs/guides/testing-and-qemu.md`；
  `qemu/README.md`；`docs/user/install-and-rescue.md`。

**G95 对应**：G95 已有官方救砖包、服务模式、地址审计、预检、
60 帧 settle、no-op 卡。可借：
- 连续失败熔断（`NOVA.RUN` / `G95RUN`）；
- 红线表 + 构建时审计；
- 更系统的 QEMU/仿真（G95 目前是 Unicorn 局部仿真）。

---

## 8. 哪些能搬、哪些不能搬

### 8.1 值得借（按优先级）

1. **原厂菜单项劫持**：如果找到 G95 的菜单项调用/字符串 lookup，
   可把“回放+AF/AE”换成真正的原厂入口；这是用户最想要的方向。
2. **寄生原厂 UI 心跳，不创建任务**：Luminol 的 Core 跑在
   `uiTSK` 心跳 `0x06475E62` 上，G95 也没有独立任务；这比“自己开任务”
   更符合 G95 的 128 KB/事件驱动环境。
3. **原生字体/小字模**：G95 的 32 位位图标签占 72 KB，24 look 放不下；
   找 G95 的原厂 OSD/FDL 字体或 8 位字模，能省大量内存。
4. **整包 consume + 快门放行 + 打开守卫**：比只清方向键更完整，
   避免菜单打开后原厂仍响应/用户被困。
5. **LIST.TXT/CRC/槽位**：P3 插件管理器可借显式白名单、
   自校验、每插件状态/清理。
6. **连续失败熔断**：成本低，能防止“坏插件反复死机”。
7. **视频解锁的“数据补丁优先 + anchor 守卫 + 卸载恢复”**。
8. **1 KiB 栈/大缓冲走堆的纪律**：G95 插件 128 KB，更要省栈/省 .bss。

### 8.2 功能灵感清单（只当方向，不代表 G95 能实现）

| Luminol 插件 | 做什么 | 对 G95 的启发 |
|---|---|---|
| `lut17` | 17³/33³ SOOC LUT、live 9³、强度、EXIF、风格匹配 | 24 look 库、强度、EXIF 标注；G95 目前只有 729 节点 |
| `v_patch` | 视频规格/时长/码率解锁 | P4/P5 的视频规格路线；数据补丁优先 |
| `wfm` | 硬件波形图/矢量示波器 | 显示 overlay 的另一个用途；G95 需先证明读得到画面 |
| `cinhud` | 录制红框/温度 HUD | 轻量 HUD；G95 可在回放/实时上画 |
| `dualiso` | 双原生 ISO 手动锁定 | 取决于 G95 是否有双增益传感器；先查固件 |
| `menu_bg` | 原厂菜单壁纸 | 低优先级；需要菜单渲染层 |
| `cn_lang` | 纯内存语言解锁 | G95 的中文/菜单语言可能在 rootfs/APU，风险高 |
| `lumixlab`/`netssh` | 官方 App 兼容/无线调试 | G95 有 Wi-Fi，但协议/固件代际不同 |
| `flash` | 闪光 TTL/连拍优化 | 取决于 G95 闪光控制是否在 ARM |
| `sfx` | 提示音静音/自定义 | 低风险，但需要音频表 |
| `shutoff` | 关机快门帘保护 | 低风险，取决于快门控制 |
| `burst` | 电子快门连拍解锁/测速 | 取决于 G95 快门/连拍表 |
| `hdrgm` | Ultra HDR 增益图 | G95 可能没有对应编码管线 |
| `sd_fix` | SD 驱动加速/诊断 | 风险高，不建议先做 |

用法：当用户提出“S5 有这个功能，G95 能不能做”时，先在这张表找到
Luminol 的做法，再回到 §1–§7 查它依赖的 hook/表/内存，最后用 G95
的地址模型重新验证。

### 8.3 不能搬

- 1,012 KiB 插件 arena、256 KiB core、16 MiB heap、24 插件；
- 4 核 A7 / CPU3 Linux / 网络栈；
- FDL 字体地址、OpenVG 常量、S5 的 LUT 格式/地址；
- `0x070FA000` loader、`0x07100000` core、S5 的 48 分区/红线表；
- `v_patch` 的所有地址/表项。

---

## 9. 源码/文档索引

| 主题 | 文件 |
|---|---|
| 总览/构建/红线 | `AGENTS.md:1-80`；`README.md:1-120` |
| 内存版图 | `docs/reference/memory-map.md` 第一、二、三、四节；`sdk/include/s5_memmap.h` |
| 加载器 | `loader/s5_devkit_loader.c:1-10,130-268`；`s5_devkit_abi.h` |
| 核心/任务/服务 | `core/core_main.c:46-236,454-541`；`core/AGENTS.md:1-40` |
| Hook 引擎 | `sdk/src/s5_hook.c:1-30,429-511,631-727` |
| 插件管理 | `sdk/src/s5_plugin_mgr.c:1-7,419,457-479,611-708,746-877` |
| ABI v3 | `docs/reference/abi-v3.md`；`sdk/include/s5_service_abi.h`、`s5_plugin_abi.h` |
| 原生菜单入口 | `sdk/src/s5_ui_mgr.c:31,46,2320-2329,2457-2511,2546-2600,2623-2700,2752-2780,2861-2870` |
| 菜单/UI | `sdk/include/s5_ui_abi.h:1-130`；`sdk/src/s5_ui_render.c:1-105`；`docs/guides/plugin-development.md:250-260` |
| 按键 | `sdk/include/s5_key_abi.h:1-120`；`sdk/src/s5_key.c` |
| LUT/照片 | `plugins/lut17.c:1-20,5617-5642`；`docs/guides/photo-pipeline.md:77-95,186-230` |
| 视频解锁 | `plugins/v_patch.c:1-100,1598-1620`；`docs/design/vpatch-pitfalls.md` |
| 安全/救砖 | `safe-updater/docs/SPEC.md`；`docs/user/install-and-rescue.md` |
| 测试/QEMU | `docs/guides/testing-and-qemu.md`；`qemu/README.md` |

## 10. 本机证据/对应文档

- `research/map/prior-art-g85-nova.md` — G85/NOVA 索引
- `research/map/prior-art-gx9.md` — GX9 索引
- `research/map/g95-swap-hook-static.md` — G95 显示
- `research/map/g95-key-bits.md` — G95 键位
- `research/map/g95-lut-two-path-static.md` — G95 LUT
- `research/evidence/lut_signature_gx9_finding_2026-12-12.json` — 签名修复
- `research/docs/STATUS-2026-12-12.md` — 总状态

## 11. 一句话结论

S5/Luminol 最值得 G95 借的不是“更大的插件/更快的 CPU”，而是四件事：
**原厂菜单项劫持（路线 A）**、**寄生原厂 UI 心跳（不自建任务）**、
**原生字体/overlay 省内存**、**数据补丁优先 + anchor 守卫 + 卸载恢复**。
这四件事都不依赖 S5 的硬件规模，只依赖找到 G95 对应的站点。
