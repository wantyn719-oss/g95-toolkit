# 项目目录说明书（MANUAL）

> 第一次来，先看这里：
> - **只想给自己的相机装插件 / 换 LUT** → 看 [README](README.md) 的「下载 / 安装」；
> - **想改代码 / 继续开发** → 看 [docs/CODE-MAP.md](docs/CODE-MAP.md)；
> - **想弄清每个目录是干什么的** → 就是本页。

> ⚠ **只验证过 DC-G95（MC381）**；G95D、G97 未验证，不能直接刷 G95 底座。详见 [`docs/PORTING-OTHER-MODELS.md`](docs/PORTING-OTHER-MODELS.md)。

## 30 秒看懂顶层

| 目录 / 文件 | 里面是什么 | 谁看 | 会进 GitHub？ |
|---|---|---|---|
| `README.md` | 项目介绍、下载、安装步骤 | 所有人 | 会 |
| `g95-wizard/` | **桌面软件源码**（G95Wizard，Windows 工具） | 普通用户/前端开发 | 会 |
| `g95-tools/` | 构建、验证、仿真、写卡、逆向脚本 | 开发/逆向 | 会 |
| `g95-sdk/` | 插件 SDK（`G95P` 头、示例、打包） | 插件开发 | 会 |
| `fsapi/` | program 镜像扫描小工具 | 逆向 | 会 |
| `docs/` | 文档：用户手册、开发说明、代码地图、驱动帮助 | 所有人 | 会 |
| `research/` | 地址表、调用图、实机证据、预检、阶段归档 | 开发/逆向 | 会 |
| `artifacts/` | **我们编译出来的成品**（插件 `G95LDR.BIN`、底座） | 测试/发布 | 小体积才进；大文件走 Releases |
| `release/` | 当前发布包（安装包、便携版、SD 包） | 发布 | 安装包走 Releases |
| `g95-clean-repo/` | GitHub 发布副本（新结构，内含 `.git`） | 维护者 | 不（父仓库忽略） |
| `tools/g95-ghidra/` | Ghidra/JDK 工具链（本地用） | 维护者 | 不（父仓库忽略） |
| `firmware/` | **相机官方固件、解密后的组件、RAM/EEPROM/卡备份** | 作者本地 | **不会**（版权/隐私） |
| `archive/` | 历史快照、旧探针、旧实验、失败记录 | 作者本地 | **不会**（太大） |
| `third_party/` | 别人的项目克隆、下载的笔记、API dumps | 参考 | **不会**（别人版权） |
| `AGENTS.md` | 项目工作守则/会话规则 | 维护者 | 会（内部规则） |
| `CHANGELOG.md` | 每次改了什么 | 所有人 | 会 |
| `PROJECT-INDEX.md` | 资源/文档/进度总索引 | 维护者 | 会 |
| `PROJECT-ROADMAP.md` | 阶段计划与出口条件 | 维护者 | 会 |
| `LICENSE` / `NOTICE.md` | 许可证 / 第三方说明 | 所有人 | 会 |

## 常用入口

| 我想… | 去哪里 |
|---|---|
| 下载安装包/便携版 | GitHub **Releases**（或 `release/`） |
| 看桌面软件怎么用 | `README.md` + `docs/WINUSB驱动.md` |
| 改桌面软件界面/文字 | `g95-wizard/app.py`，先看 `docs/CODE-MAP.md` |
| 改相机插件/菜单/LUT | `g95-tools/` + `research/map/`，先看 `docs/CODE-MAP.md` |
| 移植到 G95D/G97 等其他机型 | `docs/PORTING-OTHER-MODELS.md` + `docs/REVERSE-ENGINEERING-EXPERIENCE.md` |
| 查某个版本的历史/证据 | `archive/snapshots/`、`research/evidence/`、`research/stages/` |
| 看前人项目怎么做的 | `third_party/repos/` + `research/map/prior-art-*.md` |
| 找官方固件/解密组件 | `firmware/`（只在作者本地，不公开） |

## 为什么有英文目录名

英文名是给开发工具和 GitHub 看的；每个名字的含义就是上表。最容易混的三个：

- **`artifacts/`** = 我们**做出来的东西**（编译结果，可重建）；
- **`archive/`** = **旧东西**（历史快照、失败实验，不参与构建）；
- **`third_party/`** = **别人的东西**（只读参考，不是我们的代码）。

## 找不到东西时

按顺序看：

1. 本页的表格；
2. [`docs/PROJECT-STRUCTURE.md`](docs/PROJECT-STRUCTURE.md)（更细的目录说明 + 迁移记录）；
3. [`docs/CODE-MAP.md`](docs/CODE-MAP.md)（哪个文件负责什么）；
4. [`PROJECT-INDEX.md`](PROJECT-INDEX.md)（全部资源/文档索引）。

> 注意：GitHub 上的公开仓库只包含“会进 GitHub”的那些目录；`firmware/`、`archive/`、`third_party/` 只在本机。
