# G95 固件拓展项目 · 总索引（头部 2026-12-20 更新；正文 §2–§6 仍多为 2026-12-12 快照）

> **当前总存档：`research/docs/STATUS-2026-12-22.md`** —— 当前状态、全部未决问题、
> 下一步、证据索引都在那里。先读它，再读本索引的历史细节。
> **第一次来：先看根目录 `MANUAL.md`（一页说明每个目录是什么）。**
> 当前：flash 底座 `68eb2f0a…`；SD 卡 = **v13.17**（`G95LDR.BIN` `22d0f073…` +
> `G95FONT.BIN` `53d6ffe3…` + 推荐 24 槽）；稳定回退 `firmware/stable-sd/` = v9.9 `59b14919…`。未决：bug2 暂缓；无裁切 4K 静态调查到边界
> （下一步 Unicorn 内存 watch）；10-bit 4:2:2 无有依据方案；功能队列（高帧率
> 1080p 240p、对焦点放大、预览底栏空格）待做。旧存档：`research/docs/STATUS-2026-12-12.md`、
> `research/docs/STATUS-2026-12-19.md`。
> **前人资料库（五份索引）**：`research/map/prior-art-g85-nova.md`、
> `prior-art-gx9.md`、`prior-art-luminol-s5.md`、`prior-art-g9-ram-unlocker.md`
> （G9 RAM 改参数思路，2026-12-19）、`prior-art-gh5s-yipeng.md`（GH5S Yi Peng
> 魔改固件：原生 10-bit 4:2:2 判定/描述符，2026-12-19 深夜）。
> **源码快照（规则 13，项目将来要开源）**：`archive/snapshots/`——
> 任何一版都必须能从仓库文件原样重建；只有 SHA 和日志不算保留。

> 这是项目的“资源/文档/进度”总入口。规则与操作以 `AGENTS.md` 为准；
> 标准化流程以 `g95-tools/PROCESS.md` 为准；铁律以
> `g95-tools/FIRMWARE-ANALYSIS-RULES.md` 为准；
> **执行顺序以 `PROJECT-ROADMAP.md` 为准（当前 P1.3-B4 最小菜单原型）**。
>
> **2026-12-11 控制层存档**：B 线（按键触发自绘菜单）选定；键位实测
> MENU `0x10` / DISP. `0x40` / AF/AE LOCK `0x400`；主触发
> **DISP.+AF/AE LOCK = `0x440`**；证据
> `research/evidence/control_entry_keys_hw_2026-12-11.json`、`research/map/g95-key-bits.md`。
> 卡上当前是 KSN3 探针 `81aec7d6…` + `A:\G95ACT.BIN`；flash `68eb2f0a` 未动。

## 0. 一句话状态

**正常模式 SD 加载器底座已实机刷入**：相机 flash = 工作底座 `68eb2f0a…`
（body `0x0101` / shell `0x0131`，菜单显示 **1.0**）；`08f5dc3c` 的 FS
顺序 bug 已归档。LUT 注入（NOVA port）已在 Acros/Classic Neg 实机成功，
**选择器 v1 实机成功**（`7df4e71a…`；日志 `HDR:4C555430… / ST:A5 /
S:007A / RD:0B84`）。**Playback 切换 LUT 实机成功**（`archive/experiments/lut_toggle/`
`cda6dfca…`）：一次开机内 A(ON)/B(OFF stock)/C(ON)，A、C 饱和度
0.747/0.739，B 0.395；`0x6D101` 开关与 stock 段还原均有效。离线又完成：
flags=7 变体 `a54ae248…`（sim/审计/全链路 PASS）、NOVA Strength/合成移植
（`g95_lut_compose.py`）、G95 WB/Standard 字段地图
（`g95-standard-wb-fields.md`；WB setter 未在 ARM 确认）。**菜单可行性
结论**：先做最小机内开关/强度；完整 NOVA App 不在当前 128 KB 插件窗口内
（`g95-menu-feasibility.md`）。**UI 路径**：getter/事件类型/钩子已定位；
二次拆 handler 确认 `0x6D101..` 是 4×140 B **样式参数事件，不是按键**，
`0x847F0034` 也不是按键钩子（`g95-ui-key-path.md`）。**UI 参数事件诊断插件**
`archive/experiments/ui_event_probe/G95LDR.BIN` `56c6c995…` 已实机（构建/静态审计/
插件 sim/真实 payload 全链路也 PASS）；它记录的是 `0x6D10x`
**图像/样式参数事件，不是按键**，不能用于按键映射。**G85/NOVA 源码核对**：
NOVA 的 film LUT 固定 `flags=7`（源码注释：0x05 只应用 chroma）；
Velvia 50 look = 42 B 基底 rec + LUT idx 122，无额外 WB shift。G95 当前
flags=5，已构建并实机 `archive/experiments/lut_toggle_flags7/G95LDR.BIN` `40cbe42f…`
（审计/sim/全链路 PASS；实机三张为 OFF/ON/OFF，ON↔OFF 的 luma +6.7，
同表 flags=5 只有 -0.3 → 7 号方式确实同时改颜色和明暗；旧 stock 缓冲
被继承，需状态版本化后重测；`research/map/g95-nova-film-recipe.md`、
`research/evidence/toggle7_hw_2026-12-10.json`）。下一步：状态 magic 分版本 +
干净 ON/OFF/ON；再按 `research/map/g95-fuji-look-catalog.md` 逐个做
24 个富士 look。按键映射仍需先找 key scan。

**2026-12-11 更新**：24 合 1 已改为**拍照驱动**：
`archive/experiments/lut_multilook2/G95LDR.BIN` `94304afb…`（78,176 B；live/still
共用 stub + `ML_PATH`；每拍一张换下一个 look；安装器拷贝完整 36 B
跳板）。实机日志证明 `0x6D101` 是样式参数事件、不是按键，回放事件
不可靠，已放弃。静态审计、拍照驱动插件 sim（24 张、回绕）、真实底座
全链路 sim 全 PASS；证据 `research/evidence/lut_multilook2_photodriven_offline_2026-12-11.json`。
下一步：拔电池→开机→回放一次加载→连拍 24 张（中间不要按回放；
实时画面可能缓存第一个 look，以 JPEG 为准）。

## 1. 目录地图

| 路径 | 内容 |
|---|---|
| `AGENTS.md` | 项目级指令：守则、地址模型、工具、刷机流程、当前状态 |
| `PROJECT-INDEX.md` | 本文件：资源/文档/进度总索引 |
| `G95-固件拓展项目-能力地图.md` | 主文档：阶段 0–28 的完整研究记录 |
| `g95-tools/` | 全部脚本、守则、SDK 构建器、审计工具 |
| `firmware/` | 官方固件、解密组件、RAM/EEPROM/卡备份（不进 Git） |
| `research/` | 地图、证据、预检、阶段归档 |
| `artifacts/` | 插件/底座构建产物 |
| `archive/` | 历史快照、旧探针、实验中间产物 |
| `firmware/decoded/` | 29 个已解密固件组件（program、postboot1–5、rootfs 等） |
| `research/map/` | 地址/调用图/模块地图 + 专题 md |
| `artifacts/base/postboot1_probe/` | **当前工作底座** `G95__V13.bin`（68eb2f0a，已刷入） |
| `archive/experiments/site_probe/` | 8-site 图像路径探针 `G95LDR.BIN`（已成功，诊断用） |
| `firmware/official/` | 官方救砖包 `MC381.upd` |
| `archive/legacy/` | 死机/弃用镜像归档 + 清单 |
| `g95-sdk/` | 插件 SDK（G95P 格式、示例） |
| `g95-installer/` | Windows 安装器（单文件 exe 源码） |
| `archive/analysis_tmp/` | 临时 dump/分析数据（可清理） |

## 2. 当前活动资产（不要动）

| 文件 | SHA-256 | 用途 |
|---|---|---|
| `artifacts/base/postboot1_probe/G95__V13.bin` | `68eb2f0a3ef3f36291ff3c5c685ba0415e7392b5105a9dee336cb8e99cec823c` | 活动底座（UI-first loader；已刷入并读回确认） |
| `archive/experiments/lut_selector/G95LDR.BIN` | `7df4e71a7f1a297e5451f1b5a435bbe738237d7167292151dbcd5d088fdb2191` | 选择器 v1（三项离线检查 PASS；已实机 A5/007A/0B84） |
| `archive/experiments/lut_selector2/G95LDR.BIN` | `50ae7347593195d57287471e6b53a72fbbe79b4e952fc3dc59703cbbded1a879` | 双路径 selector（live BL + still **b.w 分支**；**已实机 live+JPEG 黑白**） |
| `archive/experiments/lut_toggle/G95LDR.BIN` | `cda6dfcaa6f7ef72302bc8d1786a52291a787a7f0a669e52337846454d9da0b1` | Playback 切换 LUT（ON/OFF 还原 stock；实机 A/B/C 成功） |
| `archive/experiments/lut_toggle_flags7/G95LDR.BIN` | `845cbaf9fbb6b484579c8f83b923c05983a1c7847c62f4b122ebf73271c21388` | flags=7 toggle，TOG2 状态版本化（已写卡；干净 ON/OFF/ON 待测） |
| `archive/experiments/lut_multilook2/G95LDR.BIN` | `94304afb56f7a24d25c9968adee558998b2ecfa38322a1cb5381daa405b93fe1` | 24 合 1 **拍照驱动**（共享 stub + ML_PATH；每拍一张自动换 look；完整 36 B 跳板拷贝；UI passthrough；审计+双 sim+全链路 PASS；已写卡待实机） |
| `archive/experiments/lut_multilook2/G95LDR.BIN`（旧） | `12f6e7772a018fe165e2f1f18812de335213308364f63a933a9746cc226d20d5` | 回放事件版（0x6D101 不可靠；历史） |
| `archive/experiments/lut_multilook/G95LDR.BIN` | `e479d4d5781242c01ecc38beb1377bbed6b89c700290455645a5c8bc46f86519` | 旧 24 合 1（flags=7；实机 live 黑白但 JPEG 彩色；历史） |
| `archive/experiments/lut_multilook_flags5/G95LDR.BIN` | `6fb8501bbb81b4ed93ab8717d3e0c72f59aa8e9d74dccb40bb7041c172abbcca` | ⚠ 回放直接写 LUT 段：实机死机；仅事故证据，禁止写卡 |
| `archive/experiments/lut_multilook_flags5_safe/G95LDR.BIN` | `f5b88a683d1acce3f40778e8aa58a7bdeff0ae2891250316d7ffb273f9d5c56a` | 安全版（无重载）：UI 只写指针；已被 reload 版替换 |
| `archive/experiments/lut_multilook_flags5_reload/G95LDR.BIN` | `5add8ca75edb51396b3c80b3a4a276179ea72fea10c1ff069bca689425c63a9e` | 安全切换版（旧状态槽位；已被 reload2 替换） |
| `archive/experiments/lut_multilook_flags5_reload2/G95LDR.BIN` | `884974f251fae1f9122ecc0c1339d372ff12f04925adaa6ce65631d5c2f284df` | 稳定槽位 + 二进制诊断日志 reload 版（MLT6；已被 5 槽版替换） |
| `archive/experiments/lut_multilook_reload3_slots/G95LDR.BIN` | `5df775b3a6d99fe6346d8d919d5f342612bfd1b828cce33537df1338d9575767` | 5 槽版（写死 `0x07556AC4`，实机错基址；已被 runtime 版替换） |
| `archive/experiments/lut_multilook_reload4_runtime/G95LDR.BIN` | `5ae3ad478688c26b3cddadc51287756465e3927912815c4034647242cee7adf1` | 5 槽按运行时 `section+0xC28` 计算；写 5 槽+活动段；已写卡待实机 |
| `archive/experiments/lut_select/G95LUT.BIN` | `6bee52f24e83462c6634ebef96d465ac567f30d549138fd25e2743c4bb2e3969` | 默认 Velvia 50（idx 122；已实机） |
| `archive/experiments/site_probe/G95LDR.BIN` | `32a61bb4e54fa399dcac85b7771131f0e82ec0ac9727a402d70bf4bde86aed16` | 8-site 图像路径探针（已成功，诊断用） |
| `firmware/official/MC381.upd` | `b9a1511d72765dcd7c31f964802a99b8e8e2d86ff6a333762af46b541d8f572c` | 官方 V1.2 救砖包 |

## 3. 工具索引（`g95-tools/`）

### 3.1 核心 / 日常

| 工具 | 作用 | 风险 |
|---|---|---|
| `g95_addr.py` | **唯一地址模型**，自测链接/运行时/公共地址 | 只读 |
| `g95_addr_audit.py` | 镜像地址审计（hook/bridge/payload 调用目标） | 只读 |
| `g95_postboot1_probe_build.py` | 构建工作底座；自动跑审计，FAIL 不出镜像 | 离线构建 |
| `g95_ui_loader_plugin_build.py` | 构建测试插件 G95LDR.BIN | 离线构建 |
| `g95_site_probe_build.py` / `g95_site_probe_audit.py` | 构建/审计 8-site 图像路径探针 | 离线构建 |
| `g95_build_base.py` | 底座构建器（guard/拒绝 *e.upd） | 离线构建 |
| `lumix_aes5.py` / `lumix_upd.py` | 固件解密/加密、UPD 容器 | 离线 |
| `g95_native.py` | 服务模式只读 USB 客户端 | 只读 |
| `g95_sdcard.py` | 安全 SD 卡读写（REMOVABLE + SHA 校验） | 写卡 |
| `g95_rescue_card.py` | 只写官方救砖包到卡 | 写卡 |
| `g95_policy_probe.py` | `arm2/disarm2` 注入 policy/版本门 | RAM 写 |
| `g95_loader_v2_build.py` | 服务模式 loader v2（已实机验证） | 离线构建 |
| `g95_lut_probe_build.py` | LUT 探针构建器（待按新流程审计） |
| `g95_lut_select.py` | PC 端胶片选择：NOVA pack + CRC → `G95LUT.BIN` |
| `g95_lut_selector_build.py` / `g95_lut_selector_sim.py` / `g95_lut_selector_audit.py` / `g95_lut_selector_loader_sim.py` | 选择器构建 / Unicorn 7 场景 / 静态 BL+G95P 审计 / 真实 payload 全链路 | 离线构建 |
| `g95_lut_toggle_build.py` / `_audit.py` / `_sim.py` / `_loader_sim.py` | Playback 切换 LUT 构建 / 静态审计 / 插件 Unicorn / 真实 payload 全链路 | 离线构建 |
| `g95_ui_event_probe_build.py` / `_audit.py` / `_sim.py` / `_loader_sim.py` / `g95_ui_event_log.py` | UI **参数事件**诊断插件（非按键）构建 / 静态审计 / Unicorn / 真实 payload 全链路 / 日志解析 | 离线构建/只读 |
| `g95_ui_action_probe_build.py` / `_audit.py` / `_sim.py` / `_loader_sim.py` / `g95_ui_action_log.py` | UI **动作分发器** + 物理状态只读记录（历史；物理状态钩子已停用） | 离线构建/只读 |
| `g95_ui_action_probe2_build.py` / `_audit.py` / `_sim.py` / `_loader_sim.py` | **事件-only** UI 动作记录（`0x842DAF82` 先原函数后记录；16 事件环 `0x847D3000`；`A:\G95ACT.BIN` 144 B） | 离线构建/只读 |
| `g95_ram_snapshot_build.py` / `_audit.py` / `_sim.py` / `g95_ram_diff.py` | RAM 快照诊断插件（按键前后内存对比）构建 / 审计 / Unicorn / 快照 diff | 离线构建/只读 |
| `g95_service.py` | 服务 USB 帧层 | 底层 |
| `g95_usb_probe.py` | 被动枚举（不开设备） | 只读 |

### 3.2 分析/仿真

| 工具 | 作用 |
|---|---|
| `g95_addr_alias_probe.py` | 地址别名/映射探测 |
| `g95_callgraph.py` / `g95_fwmap.py` | 调用图/固件地图 |
| `g95_page_table.py` | 服务模式读页表解析 VA→PA |
| `g95_rootfs1_extract.py` / `lzo1x_py.py` | rootfs1 squashfs/LZO 只读提取（纯 Python LZO1X） |
| `g95_loader_v2_sim.py` / `g95_postboot1_ui_sim.py` | Unicorn 仿真 |
| `g95_mini_emu.py` / `g95_emulator_check.py` | 小型仿真器/检查 |
| `g95_ui_key_path.py` | postboot1 UI 事件循环/钩子点/分派表静态回归（只读） |
| `g95_hunt.py` / `g95_keyscan*.py` / `g95_prefilter.py` | 密钥扫描（已完成使命） |

### 3.3 历史探针（仅作记录，不要盲跑）

`g95_probe2_build.py` … `g95_probe31_build.py`、`g95_probe3_check.py`、
`g95_probe31_check.py`、`g95_mount_probe.py`、`g95_sdinit_probe.py`、
`g95_e003_probe.py`、`g95_ram_*`、`g95_stub_v2.py`、`g95_recover_hook.py` 等。
这些对应 `archive/probes/probe*/` 与事故 JSON；结论以事故记录为准。

### 3.4 SDK / 安装器

| 路径 | 内容 |
|---|---|
| `g95-sdk/build_plugin.py` | G95P v1 插件打包 |
| `g95-sdk/example_plugin.py` | 示例插件 |
| `g95-installer/` | Windows 单文件安装器源码/构建 |

## 4. 文档索引

| 文档 | 内容 |
|---|---|
| `AGENTS.md` | 项目守则 + 当前状态 + 操作流程（**先读**） |
| `research/docs/STATUS-2026-12-21.md` | **当前总存档（2026-12-21）**；`STATUS-2026-12-20.md` 为上一份 |
| `research/reports/新手说明-相机原理与破解原理.md` | 大白话：相机怎么工作、管线是什么、破解/NOVA 怎么实现、能做/做不了什么 |
| `research/map/g95-gnd-feasibility.md` | **真·GND 可行性 + 实施方案**（prior-art = no prior art；四问 Q1–Q4；阶段 0–4 步骤；FMEA 预填） |
| `g95-tools/PROCESS.md` | 标准化流程 G0–G6、复盘模板、日志规范 |
| `g95-tools/FIRMWARE-ANALYSIS-RULES.md` | 铁律 + 标准化强制规则 |
| `G95-固件拓展项目-能力地图.md` | 阶段 0–28 完整记录（历史细节） |
| `research/docs/EXTERNAL-PROJECTS.md` | NOVA/Luminol 等外部项目对照 |
| `research/docs/FEATURE-CATALOG.md` | 功能清单 |
| `research/docs/FEATURE-RE-STATUS.md` | 功能逆向状态 |
| `research/docs/FIRMWARE-MAP.md` | 固件结构/组件地图 |
| `research/map/g95-image-engine-lut.md` | LUT 段、729 节点 8 段布局、注入方案 |
| `research/map/still-jpeg-pipeline.md` | 静图/JPEG 管线 |
| `research/map/postboot2-map.md` | postboot2 符号/方法 |
| `research/map/postboot2-mount-candidate.md` | 媒体挂载候选（事件表路线已证伪） |
| `research/map/psm-cgi-settings.md` | 设置编码 |
| `research/map/rootfs-patch-feasibility.md` | 隐藏模式/菜单方案 |
| `research/map/loader-v3-plan.md` | G85 式 loader 计划（历史） |
| `research/map/g95-vs-nova-feasibility.md` | G95 vs NOVA 可行性 |
| `research/map/nova-architecture-reference.md` | **NOVA 全项目阅读**：启动/任务、key-scan 钩子、菜单/显示 ownership、图像推送 LUT、内存/构建、G95 移植清单 |
| `research/map/prior-art-g85-nova.md` | **G85/NOVA 前人资料 ①（索引）**：入口/按键/显示/菜单/LUT/胶片库/任务预算，逐节点 `file:line` → G95 对应/状态 |
| `research/map/prior-art-gx9.md` | **GX9 前人资料 ②（索引）**：novax9 + gx9-nova-menu 的 loader/按键/显示/菜单/LUT 签名/写设置/安全 → G95 对应/状态；**§13 = `qfpr/gx9-nova`**（2026-12-28）：JPEG 95/98%、ETTR、片门全开 30p、原厂菜单贴合、Wi-Fi/蓝牙共存、QEMU 模拟器 → G95 v13.17 功能对照 + 可移植清单；证据 `research/evidence/gx9qfpr_crosscheck_static_2026-12-28/` |
| `research/map/prior-art-luminol-s5.md` | **S5/Luminol 前人资料 ③（索引）**：loader/插件 ABI/原厂菜单劫持/UI/按键/LUT/视频解锁/安全 → G95 对应/能否搬 |
| `research/map/prior-art-g9-ram-unlocker.md` | **G9 RAM Unlocker 前人资料 ④（索引，2026-12-19）**：10-bit 4:2:2 换规格键/码率/V-Log 标志/USB 一帧注入/安全做法 → G95 对应/不能搬 |
| `research/map/prior-art-gh5s-yipeng.md` | **GH5S Yi Peng 前人资料 ⑤（索引，2026-12-19 深夜）**：同代 Venus 机型的原生 10-bit 4:2:2 判定（`[RecQ_entry+0x14]==2`）、selector `0x200E..0x2015` + RCP/GAIA blob、8b/10b 切换（仅切原生 10-bit 码）、空闲 postboot3/4 持久化 → G95 对应/不能搬 |
| `research/map/g95-10bit-hardware-recheck.md` | **10-bit 4:2:2 二次调查（2026-12-19，“彻查”）**：G95 规格表 52 行 `+0x14==2`（GH5S 同字段语义）、判定谓词 `0x0427EAB2` 0 调用者（死代码）、postboot2 色深/色度字段（StcParam +0x88..+0x9C、+0x208/+0x20C 比较、420/422/444 枚举、VCL/GAIA）、跨机型项目对照；结论：无有依据的可构建方案。**§20（2026-12-20 换模型复核）**：HDMI 更正为 4:2:2 **8-bit**（外录不是 10-bit）；新发现 program 里有编码器寄存器驱动（基址 `0x7C342000`，G9 同源同布局 `0x7C30A000`；78 项寄存器顺序表、命令包装表 G95 28 项含 10 项空操作 / G9 17 项 0 空操作、参数函数位域对照）；位域含义与 G9 的 10-bit 数值未追到 → 结论不变；工具 `g95_10bit_recheck_probe.py` / `g95_func_disasm.py` / `g95_codec_driver_diff.py` / `g95_codec_fn_diff.py` |
| `research/map/g95-10bit-quality-table-survey.md` | **G95 录像规格总表（207 行）解码 + 10-bit 4:2:2 可行性**：三个格式族、读取模块 `0x0427E5F0..` 的逐函数调用者、录像层引擎编号搜索；离线结论“不是换编号能出的功能” |
| `research/map/g95-4k-readout-tables.md` | **G95 传感器读出五表 + 时序行表**：原厂 4K 读 4204×2366（≈1.256× 裁切）；无裁切 4K 的决定性问题与下一步 |
| `research/map/g95-native-menu-entry-survey.md` | **路线 A 静态调查（2026-12-12 证伪）**：扫全部 30 个已解组件，无 S5 式「菜单项→可钩函数」调用点、无 `str_id→字符串` lookup；菜单文本在 `19_osdover` 但无组件按绝对地址引用；维持路线 B |
| `research/map/g95-video-format-survey.md` | **G95 视频格式表调查（2026-12-12）**：编码器表 program `0x04502E10…`（步长 0x74，含菜单未暴露的 3328×2496/3504×2336/2880×2880/4096×2160 72M）、模式表 postboot2 `0x04F96E90`（56×0x14）、29:59 截断 `0x04C35A88`；qid→引擎 key 补丁点未找到 |
| `research/map/g95-image-push-static.md` | **G95 LUT 图像层**：`0x041DBB78` 是 live/still 共同 commit；section +0x14E4/0xB78、flags 0x05/0x07、mode 7；图像 bank group0=`0x073F15A8`（纠正旧基址） |
| `research/map/g95-display-osd-static.md` | **G95 显示/OSD**：PA `0x03E80000+off` 数据地址族；AVIO SetOsd `0x04048CFA`/SetGfx `0x04048FCC`、visibility `0x041CFD62`/`0x041CFB8A`、UI swap `0x048F1AD0`/`0x049111AA`；1024×768 YUV surface |
| `research/map/g95-key-scan-found.md` | **G95 真实按键扫描**：`0x04270C02`，RTOS `0xE001/0xE002`；按键事件 `0x000EC001`（`0x0426FA7A` → `0x042D114E`）；companion `0x448/0x44E` |
| `research/map/g95-ui-action-probe.md` | **UI 动作分发器**：唯一调用点 `0x0445AF82: bl 0x445A828`，`r0`=event id、`r1`=arg；事件 `0x44` 打开菜单；v1 记录插件（事件 + 0x54B 状态）与 `A:\G95ACT.BIN` 格式 |
| `research/map/g95-ui-action-probe2.md` | **事件-only v2**：按 NOVA 顺序先调原函数再记录；去掉物理状态钩子；16 事件环 `0x847D3000`；首次加载写 144 B 标记 |
| `research/map/g95-standard-wb-fields.md` | G95 候选增益/Standard 字段（8×u16；WB 未证实，setter 不在 ARM） |
| `research/map/g95-nova-film-recipe.md` | G85/NOVA film LUT 实际做法：flags=7、base rec + LUT、Velvia 50 idx 122/WB 0；与 G95 差距 |
| `research/map/g95-fuji-look-catalog.md` | NOVA 24 个富士 look 的 LUT 索引/变体/颗粒；PC 选表与验证顺序 |
| `research/map/g95-menu-feasibility.md` | 最小机内开关/强度 vs 完整 NOVA App 的范围/风险/工作量 |
| `research/map/g95-ui-key-path.md` | 正常模式 UI 事件循环/getter、事件类型 `0x6D101..`（4×140 B 样式参数事件，**非按键**）、`0x847F0034` 参数事件钩子；key scan 未找到 |
| `research/map/g95-ui-event-probe.md` | UI **参数事件**诊断插件（非按键）：0x847F0034 钩子 + RAM 环 + `A:\G95EVT.BIN`；离线全 PASS |
| `research/map/g95-menu-xml.md` | rootfs1 菜单 XML 提取（纯 Python LZO）；确认无 `<button>/<key>/assign`，不是按键表 |
| `research/map/g95-key-scan-static.md` | key scan 静态定位报告：已排除项/任务表/剩余候选；无确认候选 |
| `research/map/g95-ram-snapshot-probe.md` | RAM 快照诊断插件：按键前后内存对比；离线审计/sim PASS |

## 5. 关键存档

| 文件 | 内容 |
|---|---|
| `research/docs/STATUS-2026-12-22.md` | **当前总存档（2026-12-22/23）**：全部状态/未决问题/证据索引 |
| `research/docs/ARCHIVE-2026-12-23_v13.17.md` | **2026-12-23 收尾存档**：v13.17 四文件 SHA、实机证据、卡备份、回退、下一步 |
| `research/stages/WIZARD_UI_2026-12-28.md` | **2026-12-28 晚阶段归档**：桌面向导界面与文字整理（八页重排、ⓘ/折叠/说明专区规则、文字量 10715→4521、修好跳转/按钮截断/问答重复、回归与截图索引、教训） |
| `research/stages/WIZARD_DEFAULT24_2026-12-28.md` | **2026-12-28 阶段归档**：桌面向导默认 24 槽统一、关于页 V13.16 说明、RAW 实拍验证、Wi-Fi/蓝牙共存排除、gx9-nova 对照、卡上现状、教训、下一步 |
| `research/evidence/incident_2026-12-28_wizard_two_default_lut_lists.json` | 桌面软件两个“默认 24 槽”不一致的事故记录（根因/修复/回归/预防） |
| `research/evidence/raw_look_verification_2026-12-28.json` | **RAW 不受风格影响（用户实拍验证）**：内嵌预览带风格、CFA 原始数据完整彩色 |
| `research/evidence/wifi_bt_plugin_coexist_user_2026-12-28.json` | 用户实测：插件开着拍照 + 自动传手机、手机 App 经 Wi-Fi 遥控拍照均 PASS → G95 不需要 Wi-Fi/蓝牙共存守卫 |
| `research/evidence/gx9qfpr_crosscheck_static_2026-12-28/` | gx9-nova 本机只读静态核对（脚本 + 输出；GX9 RAM 常量/Open Gate 模式 0 命中） |
| `research/evidence/card_write_2026-12-28_wizard_first_install.json` | 用户卡上现状（只读）：v13.17 程序+字库 + 推荐 24（第 24 槽 False colour）；卡根留 `G95__V13.bin` |
| `firmware/dumps/card_backups/card_backup_2026-12-28_wizard_first_install/` | 卡上 8 个插件/数据文件备份 + `MANIFEST.sha256` |
| `research/docs/STATUS-2026-12-20.md` | 2026-12-20 状态存档（历史） |
| `research/docs/STATUS-2026-12-19.md` | 2026-12-19 状态存档（历史） |
| `research/stages/P2_v10_0_r11_r12_2026-12-20.md` | v10.0 r11/r12 阶段归档（FS_READ 低缓冲修复、字库最后字形、预览统一、实机 PASS） |
| `research/stages/FILMLUTS_2026-12-23.md` | Film-Luts 24 固定样例（中间版，已被通用名字版取代） |
| `research/stages/NAMES_2026-12-23.md` | **通用名字版阶段**：24 槽任意混搭、每槽改名、G95NAMES.BIN（后续 v13.16/v13.17 已实机） |
| `research/stages/V13_17_2026-12-23.md` | **v13.17 阶段归档**：逐 LUT 独立说明 + 完整下伸部字体 + Agfa 小写；用户实机 PASS |
| `research/evidence/v13_17_fontfit_hw_2026-12-23.json` | **v13.17 实机证据**：卡上四文件 SHA、写卡记录、用户“没问题了”、离线证据索引 |
| `archive/snapshots/2026-12-23_fd77493e_nova_v13_14_zh_filmluts/` | Film-Luts 固定样例快照（含 24 个源 `.cube`、WYSIWYG、验证日志；已被通用版取代） |
| `archive/snapshots/2026-12-23_2e663929_nova_v13_15_zh_names/` | 通用名字版插件快照（LDR/FONT/glyph map/验证日志/WYSIWYG） |
| `archive/snapshots/2026-12-23_a01cec39_g95_wizard_general_names/` | 桌面向导快照（通用名字版切换 + 槽位改名 + 资源页 + 高 DPI 修复） |
| `archive/snapshots/2026-12-23_22d0f073_nova_v13_16_zh_desc/` | **v13.16 插件快照**：通用名字 + 3 行说明 + g/p/y/j 下伸部修复 |
| `archive/snapshots/2026-12-23_53d6ffe3_nova_v13_17_fontfit/` | **v13.17 插件快照**：完整 g/p/q/y 下伸钩 + 小写 j + `Agfa Vista 200` |
| `archive/snapshots/2026-12-23_52e534f7_g95_wizard_fontfit/` | 桌面向导快照（v13.17 字体 + 逐 LUT 说明；已被 `ef053523` 取代） |
| `archive/snapshots/2026-12-28_e2d54f7f_g95_wizard_default24/` | **当前桌面向导（默认 24 槽全软件统一）**：首次安装、插件页两个按钮、发布目录手动包写的都是同一份推荐 24 槽（含 Kodak 2383、Agfa，不含 2393）；卡上有自己的 24 槽时通用版原样保留；补“关于显示 V13.16 属正常”说明；便携 `e2d54f7f…` / 安装包 `8aec6dea…`；发布包 `release/G95Wizard_v2_singlecard/`（手动包 `SD_UPDATE_v13.17_fontfit/` = 默认清单，旧包在 `archive/`）；事故 `incident_2026-12-28_wizard_two_default_lut_lists.json` |
| `archive/snapshots/2026-12-28_af58ba67_g95_wizard_dispfix/` | 桌面向导快照（DISP 预览入口修正：先长按 MENU 打开插件菜单，在菜单界面按 DISP 才进预览；已被 `e2d54f7f` 取代） |
| `archive/snapshots/2026-12-28_ca6646b4_g95_wizard_campage/` | 桌面向导快照（相机页重排；DISP 误写为实时取景；已被 `af58ba67` 取代） |
| `archive/snapshots/2026-12-28_a50dac57_g95_wizard_lutbtn/` | 桌面向导快照（LUT 按钮移到右上角；相机页未重排；已被 `ca6646b4` 取代） |
| `archive/snapshots/2026-12-28_d00260a6_g95_wizard_cleanupfix/` | 桌面向导快照（插件写入后自动删除底座固件；已被 `a50dac57` 取代） |
| `archive/snapshots/2026-12-28_37b647e2_g95_wizard_step6fix/` | 桌面向导快照（第6步读卡说明；未自动清理底座固件；已被 `d00260a6` 取代） |
| `archive/snapshots/2026-12-28_8c859fdc_g95_wizard_btnorder/` | 桌面向导快照（第4步按钮顺序修正；第6步读卡说明未加；已被 `37b647e2` 取代） |
| `archive/snapshots/2026-12-28_a0b3044f_g95_wizard_cardinsert_fix/` | 桌面向导快照（插卡提示+勾选；按钮顺序未调整；已被 `8c859fdc` 取代） |
| `archive/snapshots/2026-12-27_d4532b3a_g95_wizard_singlecard_final/` | 桌面向导快照（单卡流程/按钮/文案全量梳理；已被 `a0b3044f` 取代） |
| `archive/snapshots/2026-12-27_e74848eb_g95_wizard_singlecard_fix/` | 桌面向导快照（同一轮较早构建；已被 `d4532b3a` 取代） |
| `archive/snapshots/2026-12-27_0027c7fe_g95_wizard_homebuttons/` | 桌面向导快照（首页三主按钮统一；已被 `e74848eb` 取代） |
| `archive/snapshots/2026-12-27_a82e0fa6_g95_wizard_steps/` | 桌面向导快照（全软件步骤条；已被 `0027c7fe` 取代） |
| `archive/snapshots/2026-12-27_ae8e9c64_g95_wizard_twopaths/` | 桌面向导快照（救砖/恢复原厂两条路径；已被 `a82e0fa6` 取代） |
| `archive/snapshots/2026-12-27_ba62c9c0_g95_wizard_scope/` | 桌面向导快照（自动查找范围 + 安装器占用修复；已被 `ae8e9c64` 取代） |
| `archive/snapshots/2026-12-27_0ec0a4eb_g95_wizard_singlecard/` | 桌面向导快照（单卡救砖转换；已被 `ba62c9c0` 取代） |
| `archive/snapshots/2026-12-27_c52798e4_g95_wizard_final/` | 桌面向导快照（推荐24统一 + 说明书/速查卡；已被 `0ec0a4eb` 取代） |
| `archive/snapshots/2026-12-27_1b289e3e_g95_wizard_safety/` | 桌面向导快照（安全加固三项；已被 `c52798e4` 取代） |
| `archive/snapshots/2026-12-27_f66cebec_g95_wizard_restorefix/` | 桌面向导快照（恢复备份 + 取消改名；已被 `1b289e3e` 取代） |
| `archive/snapshots/2026-12-27_2c31bb46_g95_wizard_ui2/` | 桌面向导快照（删重复按钮 + DISP 预览说明；已被 `f66cebec` 取代） |
| `archive/snapshots/2026-12-27_7ad882cb_g95_wizard_zipfix/` | 桌面向导快照（官方固件 ZIP 直选；已被 `2c31bb46` 取代） |
| `archive/snapshots/2026-12-26_69278d4e_g95_wizard_onedir_rescuefix/` | 桌面向导快照（救砖安全修复；已被 `7ad882cb` 取代） |
| `archive/snapshots/2026-12-26_4f1cd7bb_g95_wizard_onedir/` | 桌面向导快照（文件夹版首版；已被 `69278d4e` 取代） |
| `archive/snapshots/2026-12-25_8de5656f_g95_wizard_manualreset/` | 桌面向导快照（恢复推荐默认24、首次手动载入内置库；已被 `4f1cd7bb` 取代） |
| `archive/snapshots/2026-12-25_b7328de6_g95_wizard_recommendfix/` | 桌面向导快照（推荐按钮修复；已被 `8de5656f` 取代） |
| `archive/snapshots/2026-12-25_528d3d35_g95_wizard_installfix/` | 桌面向导快照（安装目录/用户数据分离；已被 `b7328de6` 取代） |
| `archive/snapshots/2026-12-25_fa8cb910_g95_wizard_clear/` | 桌面向导快照（动态选中填充/清空草稿；已被 `528d3d35` 取代） |
| `archive/snapshots/2026-12-25_6939e379_g95_wizard_draft/` | 桌面向导快照（右侧空草稿 + 相机说明页 + 新手按钮；已被 `fa8cb910` 取代） |
| `archive/snapshots/2026-12-24_cda97b71_g95_wizard_beginner/` | 桌面向导快照（相机说明页 + 新手按钮 + 写卡弹窗；已被 `6939e379` 取代） |
| `archive/snapshots/2026-12-24_ef053523_g95_wizard_ux2/` | 桌面向导快照（宽度/写卡弹窗/按钮改名；已被 `cda97b71` 取代） |
| `archive/snapshots/2026-12-24_75aa402c_g95_wizard_glyphsafe/` | 桌面向导快照（字库安全写入/398 条检查；已被 `ef053523` 取代） |
| `archive/snapshots/2026-12-24_f76ab7ae_g95_wizard_finalfix/` | 桌面向导快照（高度/空分类/推荐 24 替换；已被 `ef053523` 取代） |
| `archive/snapshots/2026-12-24_894b1f08_g95_wizard_filterclean/` | 桌面向导快照（默认全部 + 删除多余筛选 + 当前24槽提示；已被 `ef053523` 取代） |
| `archive/snapshots/2026-12-24_a2f335a4_g95_wizard_recommended24/` | 桌面向导快照（实时预览 + 横向条 + 推荐 24；已被 `75aa402c` 取代） |
| `archive/snapshots/2026-12-24_164b2e8f_g95_wizard_lut_strip/` | 桌面向导快照（实时预览 + 横向 LUT 卡片条；已被 `f76ab7ae` 取代） |
| `archive/snapshots/2026-12-24_16fd0be8_g95_wizard_lut_picker/` | 桌面向导快照（底部 LUT 下拉框；已被 `894b1f08` 取代） |
| `archive/snapshots/2026-12-24_82b62ff3_g95_wizard_realtime_preview/` | 桌面向导快照（实时 LUT 预览 + ←/→ 整表切换；已被 `a2f335a4` 取代） |
| `archive/snapshots/2026-12-24_0257a7b1_g95_wizard_slotcol/` | 桌面向导快照（左右当前 24 槽 + 多选 + 重建/替换 + 内置 350 条；已被 `a2f335a4` 取代） |
| `archive/snapshots/2026-12-23_562611fd_v1316_per_lut_desc/` | **逐 LUT 独立说明 sidecar**：G95NAMES v2 `562611fd…` + 24 槽 pack `326dffb4…` |
| `archive/snapshots/2026-12-23_6347efa9_g95_wizard_per_lut_desc3/` | 桌面向导快照（逐 LUT 说明 + 确定性 pack；已被 `52e534f7` 取代） |
| `archive/snapshots/README.md` | 源码快照总清单 + 已实机验证表（r12 已登记） |
| `research/evidence/normal_mode_loader_success.json` | 正常模式加载器历史成功（68eb2f0a + UILOAD） |
| `research/evidence/base_install_success_2026-12-10.json` | **底座 08f5dc3c 实机刷入（版本 1.0）**；全新 exFAT 卡解决回放键无提示 |
| `research/evidence/incident_2026-12-10_engine_from_keyloop_hang.json` | RAM 引擎从按键消息循环调用死锁，拔电池恢复 |
| `research/evidence/incident_2026-12-10_keystone_bl_relax.json` | 选择器 sim 的 Keystone 绝对 BL 偏移；修复 + 回归 |
| `research/evidence/incident_2026-12-10_log_label_drh.json` | 日志 `DRH:` 标签字节序错误；修复 + 标签断言 |
| `archive/experiments/lut_selector/lut_selector_sim_2026-12-10.json` | 选择器七场景 sim + 静态审计 + 全链路成功证据 |
| `research/evidence/lut_flags7_strength_offline_2026-12-10.json` | flags=7 变体 + Strength 模型 + G95 WB/Standard 字段离线证据 |
| `research/evidence/ui_key_path_2026-12-10.json` | UI 事件 getter/类型/分派器静态证据；0x6D106 未证实为 Playback |
| `research/evidence/ui_event_probe_offline_2026-12-10.json` | UI 事件诊断插件 SHA/布局/三项 sim 全 PASS；已实机 |
| `research/evidence/ui_event_probe_hw_2026-12-10.json` | 事件插件实机：0x6D101 与 Playback 相关；非按键 |
| `research/evidence/ram_snapshot_hw_2026-12-10.json` | RAM 快照实机：G95RAM0..3、DISP/AF 前后差异；0x6D101 触发选择 |
| `research/evidence/ram_snapshot_offline_2026-12-10.json` | RAM 快照插件 SHA/区域/审计+sim PASS；简单版已实机 |
| `research/evidence/toggle_hw_2026-12-10.json` | Playback toggle 实机 A(ON)/B(OFF)/C(ON)：饱和度/colorfulness + 日志 |
| `research/evidence/selector2_hw_2026-12-10.json` | 双路径 selector 实机成功：live+JPEG 都黑白；still 尾跳必须用 b.w 分支 |
| `research/evidence/lut_multilook2_offline_2026-12-11.json` | 双路径 24 合 1 离线证据：SHA/钩子/循环/审计+双 sim+真实底座全链路 |
| `research/evidence/lut_multilook2_photodriven_offline_2026-12-11.json` | 拍照驱动 24 合 1 离线证据：0x6D101 不可靠、每拍一张换 look、24 张顺序、审计+双 sim |
| `research/evidence/lut_selector_success_2026-12-10.json` | 选择器 v1 实机成功：日志 HDR/ST:A5/S:007A/RD:0B84、SHA |
| `research/evidence/incident_2026-12-09_postboot1_freeze.json` | 三次失败、根因、审计、栈证明 |
| `archive/legacy/ARCHIVE-MANIFEST.md` | 死机/弃用镜像清单与 SHA |
| `research/evidence/loader_v2_hw_success.json` | 服务模式 loader v2 成功 |
| `research/evidence/probe31_success.json` | FS 写成功 |
| `research/evidence/session_2026-12-09_postboot1.json` | 本次会话存档 |
| `research/evidence/incident_2026-12-08_rxprobe_freeze.json` | rxprobe 事故 |

## 6. 进度时间线（简）

| 日期 | 里程碑 |
|---|---|
| 2026-12-04 | 服务模式通、WinUSB、RAM dump、密钥恢复、29 组件解密 |
| 2026-12-05 | 官方 V1.2、policy 注入、通道 4 验证 |
| 2026-12-06 | loader v2 服务模式加载、FS 读、地址模型修正 |
| 2026-12-07 | FS 写（probe31）、规则文档 |
| 2026-12-08 | 多次 mount 尝试失败；rxprobe 事故 |
| 2026-12-09 | **正常模式 SD 加载器成功（UILOAD）**；地址审计门禁；LUT 729 节点 8 段结构 |
| 2026-12-10 | 底座 08f5dc3c 刷入 → FS 顺序 bug → 回退 **68eb2f0a**（读回确认）；LUT NOVA port v5/v6/v7 实机（Acros 黑白 live+JPEG）；v8 Velvia sim PASS；选择器 v1 插件 sim/静态审计/真实 payload 全链路 sim PASS；**选择器 v1 实机成功（Velvia 50，log A5/007A/0B84）**；flags=7 变体 `a54ae248` + Strength/compose + G95 WB/Standard 字段地图；菜单可行性：最小开关/强度，完整 App 不在 128 KB 窗口；正常模式 UI 事件路径/getter、`0x6D10x` 样式参数事件（非按键）、`0x847F0034` 参数事件钩子（`g95-ui-key-path.md`）；UI **参数事件**诊断插件 `56c6c995…`（非按键）构建/静态审计/插件 sim/真实 payload 全链路 PASS；UI handler 二次拆解确认 0x6D10x 是 4×140 B 样式参数事件；rootfs1 LZO/菜单 XML 解出（206,925 B，无按键表）；按键 key scan 仍未找到 |
| 2026-12-11 | **24 合 1 改为拍照驱动**：`lut_multilook2` `94304afb…`；live/still 共用 stub + `ML_PATH`；still 锁存 `ML_STILL`、应用后自动前进；每拍一张换下一个 look，24→1；实机日志证明 `0x6D101` 是样式参数事件、不是按键；跳板曾被截断（20 B→34 B），安装器改为拷 36 B；静态审计 + 拍照驱动插件 sim（24 张、回绕）+ 真实底座全链路 sim 全 PASS；已写卡待实机 |
| 2026-12-28 | **项目结构整理**：`g95-fw/` 拆成 `firmware/`/`artifacts/`/`research/`/`archive/`，`third_party/repos/` → `third_party/repos/`；388 个条目移动、746 个文件路径更新；插件重建 SHA 不变；记录 `docs/MIGRATION-2026-12-28_step2.md` |
| 2026-12-28 | **桌面向导驱动帮助**（便携 `1fb3e892…` / 安装包 `a2f2ac5a…`）：「驱动帮助」窗口直接打开 `https://zadig.akeo.ie/` + 复制地址；README/离线文档补步骤；快照 `2026-12-28_1fb3e892_g95_wizard_driverhelp/` |
| 2026-12-28 深夜 | **桌面向导 ⓘ 移进按钮**（便携 `c3ac1427…` / 安装包 `11e42a5e…`）：提示图标画在按钮内部右侧、底色跟随按钮、按钮自动留位；气泡限制在窗口内；`test_ui_clean` 新增 23 个图标位置检查；快照 `2026-12-28_c3ac1427_g95_wizard_inline_tips/` |
| 2026-12-28 夜 | **桌面向导补插件风格说明**（便携 `6e7970c7…` / 安装包 `951419d2…`）：相机怎么用页常显「插件开着时颜色由插件决定」+ 关胶片开关回原厂；帮助页 Mono D1 问答；说明书同步；快照 `2026-12-28_6e7970c7_g95_wizard_style_note/` |
| 2026-12-28 晚 | **桌面向导界面与文字整理**（便携 `92ca7281…` / 安装包 `9edf023d…`）：关键提示常显、按钮补充说明进 ⓘ、成段说明集中到「帮助 / 说明」页并从别页跳转；八个页面全部重排；首屏文字量约 10715 → 4521 字；修好「›跳转不动」、LUT 页底部按钮截断、V13.16 问答重复；快照 `2026-12-28_92ca7281_g95_wizard_ui_clean/`，阶段 `research/stages/WIZARD_UI_2026-12-28.md` |
| 2026-12-28 | **桌面向导默认 24 槽全软件统一**（便携 `e2d54f7f…` / 安装包 `8aec6dea…`；事故 `incident_2026-12-28_wizard_two_default_lut_lists.json`）；**RAW 实拍验证不受风格影响**；Wi-Fi/蓝牙共存守卫经用户实测排除；gx9-nova 对照入库（`prior-art-gx9.md` §13）；详见 `research/stages/WIZARD_DEFAULT24_2026-12-28.md` |
| 下一步 | ① 用户验收新版向导界面（`release/G95Wizard_v2_singlecard/`）；② 用「插件更新 → 高级选项 → 写插件 + 字体 + 推荐 24 槽」后确认：按回放不再提示更新、第 24 槽回到 Agfa Vista 200 |

## 7. 规则与门禁（摘要）

- 地址只许用 `g95_addr.py`；先跑自测。
- 构建必须过 `g95_addr_audit.py`；FAIL 不写卡/不刷。
- 实机 G0–G4 先过；G5 刷机需明确授权 + 满电 + 救砖包 + 单变量。
- 每次失败写 incident JSON + 回归检查。
- 先查 NOVA/Luminol 经验，外部常量只当线索。
- 违反 = 结论/镜像作废。

## 8. 当前不要碰

- 根目录严禁 `MC381e.upd`（会永久抹 `eep_adj`）。
- 刷写中不能断电。
- 未经明确授权不刷 flash。
- `0x40000000` 绝对不碰。
