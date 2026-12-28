# 代码地图（从哪读起）

> 给想继续开发的人：先知道“哪块代码负责什么”，再决定改哪里。
> 只想给自己相机装插件的人不用看本页，回到 README 的「下载 / 安装」。

## 0. 三条主线

| 主线 | 目录 | 你会改什么 |
|---|---|---|
| 桌面软件（G95Wizard） | `g95-wizard/` | 界面、文字、LUT 管理、写卡流程、安装器 |
| 相机底座 / 插件 | `g95-tools/` + `firmware/` + `research/` + `artifacts/` | 固件输入、地址文档、插件/底座产物 |
| 研究资料 | `research/map/`、`evidence/`、`stages/` | 地址表、调用图、前人索引、实验记录 |

---

## 1. 桌面软件（最好上手）

纯 Python + customtkinter，不需要相机也能跑。

| 文件 | 职责 | 什么时候看 |
|---|---|---|
| `g95-wizard/app.py` | 主窗口、左侧导航、所有页面、6 步安装、LUT 页、救砖页、驱动帮助 | **改界面/文字/按钮，先看这里** |
| `g95-wizard/core.py` | 资源 SHA 校验、SD 卡检测、底座构建、服务模式检测/解锁、写卡/读回 | 改安装/写卡/相机交互 |
| `g95-wizard/luts.py` | 24 槽模型、推荐 24、LUT 库、`G95LUTS.BIN` / `G95NAMES.BIN` 读写 | 改 LUT 规则/默认清单 |
| `g95-wizard/cube.py` | `.cube` 解析、17³/33³/65³ 重采样 | 导入 LUT 出错时 |
| `g95-wizard/preview.py` / `preview_window.py` | LUT 预览渲染与预览窗口 | 改预览效果/布局 |
| `g95-wizard/base_build.py` | 官方 V1.2 + `patches/` → 底座 `G95__V13.bin` | 改底座补丁/版本字段 |
| `g95-wizard/installer_app.py` / `install_common.py` | Windows 安装器（安装/卸载/路径校验） | 改安装包行为 |
| `g95-wizard/test_offline.py` | 离线门禁（资源、卡流程、默认 24 路径、文案规则） | **改完先跑它** |
| `g95-wizard/reports/test_ui_clean.py` | 界面专项（跳转、折叠、按钮内 ⓘ、气泡位置） | 改 UI 后跑 |
| `g95-wizard/assets/` | 插件、字库、LUT 数据、预览图、第三方许可 | 换内置资源 |
| `g95-wizard/patches/` | `bridge.bin` / `payload.bin` / `postboot1_hook.bin` | 改底座加载逻辑 |

### 桌面软件数据流

```
官方 V1.2 (zip/bin/upd)
        │  base_build.py + patches/
        ▼
   G95__V13.bin  ──写卡──►  SD 卡  ──相机开机──►  底座
                                                   │
.cube / 内置 LUT ──► luts.py ──► G95LUTS.BIN ──────┤
                                  G95NAMES.BIN ────┘
                                                   ▼
                                          G95LDR.BIN + G95FONT.BIN
```

### “我想改 X，看哪里”

| 想改 | 看 |
|---|---|
| 页面文字/按钮/顺序 | `app.py` 的 `_page_*` / `_step_*`，规则在文件顶部注释 |
| 推荐 24 槽的清单 | `luts.py::recommended_slots()`（唯一来源） |
| 导入 `.cube` / 重采样 | `cube.py` + `luts.py::import_cubes` |
| 写卡前检查/读回 | `core.py` + `g95-tools/g95_sdcard.py` |
| 底座补丁/版本字段 | `base_build.py` + `patches/` |
| 安装器/卸载 | `installer_app.py` + `install_common.py` |
| 界面回归测试 | `test_offline.py` + `reports/test_ui_clean.py` |

---

## 2. 相机底座 / 插件

> 先读 `g95-tools/FIRMWARE-ANALYSIS-RULES.md` 和 `PROCESS.md`；地址只用
> `g95_addr.py` 换算，构建必须过 `g95_addr_audit.py`。

| 文件 | 职责 |
|---|---|
| `g95-tools/g95_addr.py` | 唯一地址模型（program 是 `+0x7FE80000`） |
| `g95-tools/g95_addr_audit.py` / `g95_addr_lint.py` | 镜像地址审计 / builder lint |
| `g95-tools/g95_build_base.py` | 通用底座构建 |
| `g95-tools/g95_postboot1_probe_build.py` | 当前工作底座（hook+bridge+payload） |
| `g95-tools/g95_nova_v13_17_zh_fontfit_build.py` | 当前插件（v13.17）构建入口；依赖 v13.16/v13.x 链 |
| `g95-tools/g95_nova_v13_17_zh_fontfit_verify.py` | 当前插件离线验证 |
| `g95-tools/g95_nova_v10_0_zh_build.py`（及 r2…r12） | v10 系列历史构建（不要原地改，新的另建文件） |
| `g95-tools/g95_nova_v9_8_zh_build.py` / `v13_*` | 历代插件构建，按快照对照 |
| `g95-sdk/build_plugin.py` + `example_plugin.py` | 最小插件 SDK（`G95P` 头、入口、CRC） |
| `research/map/` | 地址/调用图/钩子/专题逆向文档 |
| `research/preflight/` | 上机前预检 JSON（每个 hook 的字、目标、ABI） |
| `research/stages/` | 阶段归档（做到哪、为什么） |

### 先读哪几篇 map 文档

1. `research/docs/FIRMWARE-MAP.md` — 总地址图；
2. `research/map/g95-lut-two-path-static.md` — LUT 的 live/still 两条路径；
3. `research/map/g95-display-osd-static.md` — 显示/OSD/swap；
4. `research/map/g95-key-scan-found.md` — 按键扫描与事件；
5. `research/map/nova-ui-text-map.md` — 机内菜单文案；
6. `research/map/prior-art-*.md` — 前人项目索引（先看每篇 §0 速查表）。

### 插件数据流

```
官方固件 ──解密──► decoded components（不随仓库分发）
                         │
              g95_*_build.py + g95_addr.py
                         ▼
                 G95LDR.BIN (+ G95FONT.BIN)
                         │ 写卡（成对）
                         ▼
            相机开机 → 底座 loader → RAM 执行
                         │
        读 A:\G95LUTS.BIN / A:\G95NAMES.BIN / A:\G95FONT.BIN
                         ▼
                  菜单 / 显影 / 视频参数
```

**注意**：公开仓库不含官方固件和 `decoded/`，要自己准备（见
`docs/DEVELOPERS.md` 的「开始开发前，你需要自备」）。历史快照也不在仓库。

---

## 3. 研究资料怎么用

| 想看什么 | 看哪里 |
|---|---|
| 现在做到哪、还有什么没解决 | `research/docs/STATUS-2026-12-22.md` |
| 阶段计划/出口条件 | `PROJECT-ROADMAP.md` |
| 资源/文档总索引 | `PROJECT-INDEX.md` |
| 前人怎么做的（NOVA/GX9/Luminol/G9/GH5S） | `research/map/prior-art-*.md` |
| 实机/离线证据 | `research/evidence/`、`research/stages/` |
| 每个版本源码+镜像+报告（仅本地） | `archive/snapshots/`（约 2.6GB，不随仓库） |

---

## 4. 推荐阅读顺序

**A. 只改桌面软件**
`app.py`（顶部规则 + `_page_home` / `_step_official`）→ `core.py`（build/写卡）→
`luts.py`（默认 24）→ `test_offline.py` → `reports/test_ui_clean.py`。

**B. 只改 LUT 行为**
`luts.py`（槽位/名字/pack）→ `cube.py`（导入）→ `app.py::_page_luts`（界面）→
`research/map/g95-lut-two-path-static.md`（相机侧路径）。

**C. 改相机插件**
`g95_addr.py` → `research/docs/FIRMWARE-MAP.md` → 对应专题 map → `g95-sdk`（最小插件）→
`g95_nova_v13_17_zh_fontfit_build.py` → `preflight/` → 真机小步验证。

**D. 想理解历史/踩坑**
`research/docs/STATUS-2026-12-22.md` → `research/stages/` → `research/evidence/incident_*.json`（失败复盘）。

---

## 5. 不能违反的约定

- 地址换算只用 `g95-tools/g95_addr.py`；每个镜像必须过 `g95_addr_audit.py` / `g95_addr_lint.py`；
- `G95LDR.BIN` + `G95FONT.BIN` **必须成对**写卡；
- 插件只在 RAM 里工作，不写 flash、不碰 `0x40000000`；
- 官方固件、解密组件、历史快照不随仓库分发；
- 新的构建器要新建文件，不要覆盖已发布的 builder；对应快照保留在作者本地。
