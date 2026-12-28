# 项目结构（2026-12-28 第二步整理后）

> 给第一次来的人：先看根目录的 **[MANUAL.md](../MANUAL.md)**（一页说明每个目录是什么）。

> 目标：我们自己的源码、构建产物、固件输入、第三方素材、研究资料、历史归档互不混。
> 第一步整理了顶层；第二步把 `g95-fw/` 和 `third_party/repos/` 拆开。

## 现在

```
g95/
├─ README.md / LICENSE / NOTICE.md / AGENTS.md
├─ CHANGELOG.md / PROJECT-INDEX.md / PROJECT-ROADMAP.md
├─ docs/                 ← 我们的文档（用户/开发/逆向/迁移记录）
├─ g95-wizard/           ← 桌面软件源码（Windows 工具）
├─ g95-tools/            ← 构建/验证/仿真/SD 卡/逆向脚本
├─ g95-sdk/              ← 插件 SDK
├─ fsapi/                ← program 镜像扫描小工具
├─ research/             ← 研究资料（不是源码）
│  ├─ map/               ← 地址/调用图/专题逆向文档
│  ├─ evidence/          ← 实机/离线证据 JSON/log
│  ├─ preflight/         ← 上机前预检
│  ├─ stages/            ← 阶段归档
│  ├─ docs/              ← STATUS/FEATURE/FIRMWARE-MAP 等
│  └─ reports/           ← 旧报告
├─ artifacts/            ← 我们构建出来的产物（可重建）
│  ├─ plugins/           ← G95LDR/G95FONT 各版本（含 v13.17 当前版）
│  ├─ base/              ← 底座镜像（postboot1_probe）
│  └─ misc/
├─ release/              ← 当前发布包（安装包/便携版/SD 包）
├─ firmware/             ← 固件输入（不进 Git）
│  ├─ stable-sd/         ← v9.9 等稳定 SD 回退
│  ├─ official/          ← 官方 MC381.upd / G95__V12
│  ├─ decoded/           ← 解密后的组件（03_program.bin 等）
│  ├─ extracted/         ← 官方固件解包内容
│  └─ dumps/             ← RAM/EEPROM/卡备份/日志
├─ archive/              ← 历史/实验（不进 Git）
│  ├─ snapshots/         ← 历史快照（约 2.6GB）
│  ├─ probes/            ← 旧探针
│  ├─ experiments/       ← 旧菜单/LUT/GND/UI 实验
│  ├─ legacy/            ← 旧 archive
│  └─ old-builds/        ← 旧大构建
└─ third_party/          ← 别人的东西（只读，不进 Git）
   ├─ repos/             ← 前人项目克隆（nova/GX9/Luminol/...）
   ├─ notes/             ← 下载的笔记/README
   └─ api-dumps/         ← GitHub API JSON（可删）
```

项目外（不占项目空间）：

- `C:/Users/<user>/Tools/g95-ghidra/`：Ghidra/JDK 工具链；
- `C:/Users/<user>/Desktop/g95-toolkit-public/`：GitHub 发布副本。

## 分类规则

| 东西 | 放哪 | 能否进 Git |
|---|---|---|
| 我们写的代码、脚本、模板 | `g95-wizard/`、`g95-tools/`、`g95-sdk/`、`fsapi/` | 可以 |
| 我们编译出来的插件/底座 | `artifacts/` | 小体积可放 Releases；大文件不进仓库 |
| 安装包/便携版/SD 包 | `release/` | 安装包走 Releases |
| 官方固件、解密组件、RAM/EEPROM/卡备份 | `firmware/` | **绝不** |
| 别人的项目/下载资料 | `third_party/` | **不**（只读参考） |
| 地址/证据/预检/阶段/报告 | `research/` | 可以 |
| 历史快照/失败实验/旧探针 | `archive/` | **不**（太大，本地/移动硬盘） |

## 迁移记录

- 第一步（顶层素材）：`docs/MIGRATION-2026-12-28_step1.md`
- 第二步（g95-fw / external 拆分）：
  - `docs/MIGRATION-2026-12-28_step2.md`
  - 旧→新映射：`docs/MIGRATION-2026-12-28_step2_map.json`
  - 实际移动清单：`docs/MIGRATION-2026-12-28_step2_moved.json`
  - 改过路径的文件：`docs/MIGRATION-2026-12-28_step2_rewritten.json`
