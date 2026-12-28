# 开发者说明（仓库结构 / 构建 / 文档索引）

> 普通用户不需要看这一页；下载安装请看 README 的「下载」和「安装」。

> 先看 **[代码地图](CODE-MAP.md)**；逆向方法见 **[REVERSE-ENGINEERING-EXPERIENCE.md](REVERSE-ENGINEERING-EXPERIENCE.md)**。：哪块代码负责什么、想改某个功能该看哪个文件。
> 目录分类（源码/产物/固件/第三方）见 **[PROJECT-STRUCTURE.md](PROJECT-STRUCTURE.md)**。

## 仓库结构

```
g95-wizard/        Windows 桌面工具（G95Wizard）源码、资源、测试、打包脚本
g95-tools/         构建器、验证器、Unicorn 仿真、SD 卡工具、逆向脚本
g95-sdk/           插件 SDK（G95P 头/示例/打包）
fsapi/             program 镜像扫描小工具
docs/              用户文档与开发文档
research/          地图/证据/预检/阶段/报告（不是源码）
artifacts/         插件/底座构建产物（可重建）
release/           当前发布包（安装包/便携版/SD 包）
```

以下目录只在作者本地存在，**不随本仓库分发**：

```
firmware/          官方固件、解密组件、RAM/EEPROM/卡备份（不进 Git）
archive/           历史快照、旧探针、实验中间产物（约 7GB）
third_party/       外部参考项目/下载资料（只读；repos/ 是别人的克隆）
tools/g95-ghidra/  Ghidra/JDK 工具链（本地用，不进 Git）
g95-clean-repo/    GitHub 发布副本（含自己的 .git；父仓库忽略）
```

官方固件请自行从 Panasonic 官网获取；本仓库只保留工具、补丁和文档，不分发固件本体。

## 两条路线，先分清

| 你想做什么 | 该看什么 |
|---|---|
| 只想给自己的 G95 装插件/换 LUT | **不用看本页**；回到 README 的「下载 / 安装」 |
| 想改桌面软件（界面、LUT 管理、写卡流程） | `g95-wizard/`（纯 Python + customtkinter），先跑 `test_offline.py` |
| 想改相机插件（菜单、LUT 注入、视频参数） | `research/map/` 逆向文档 + `g95-tools/` 构建/验证脚本 + `PROCESS.md` |
| 想移植到 G95D / G97 等其他机型 | 先看 `docs/PORTING-OTHER-MODELS.md`（未验证机型不要直接刷） |
| 想复现某个历史版本 | 需要作者本地的 `archive/snapshots/`（约 2.6GB，**不在仓库里**） |

## 开始开发前，你需要自备

公开仓库只放**工具、补丁、文档和研究记录**，以下内容因为版权/体积原因不随仓库分发：

1. **Panasonic 官方 V1.2 固件**（`G95__V12.zip` / `MC381.upd`）：从官网下载；
2. **解密后的固件组件**（`firmware/decoded/`，如 `03_program.bin`）：按 `FIRMWARE-ANALYSIS-RULES.md`
   和 `g95-tools/lumix_upd.py` / `lumix_aes5.py` 的流程自行处理；密钥要自己恢复，
   放到 `g95-tools/g95_key.txt`（仓库不提供，方法见 `docs/REVERSE-ENGINEERING-EXPERIENCE.md`）；
3. **前人项目源码**（只读参考，不随仓库分发）：自行 clone
   [frxncyyy/nova](https://github.com/frxncyyy/nova)、GX9 的两个项目、[LumiMod/Luminol](https://github.com/LumiMod/Luminol)
   等，按 `research/map/prior-art-*.md` 的 `file:line` 索引阅读；
4. **Python 3.14+** 和 `customtkinter` / `Pillow` / `numpy` / `capstone` / `unicorn`（按脚本需要）。

> 历史脚本里的路径按 `C:\g95` 写的；你的项目放在别处时，改成自己的路径或设置对应环境变量。

## 构建与验证

桌面工具：

```bash
cd g95-wizard
python test_offline.py
python app.py --selftest
python build_exe.py
python build_setup.py
```

固件插件（需要本地解密后的 program 镜像，按 `FIRMWARE-ANALYSIS-RULES.md` 准备）：

```bash
python g95-tools/g95_addr.py
python g95-tools/g95_nova_v13_17_zh_fontfit_build.py
python g95-tools/g95_nova_v13_17_zh_fontfit_verify.py
```

写卡必须用 `g95-tools/g95_sdcard.py`，并且 LDR + FONT 成对写。

## 主要文档

- `PROJECT-INDEX.md` — 资源/文档/进度总索引
- `PROJECT-ROADMAP.md` — 阶段与出口条件
- `research/docs/STATUS-2026-12-22.md` — 当前状态/未决问题/证据索引
- `research/map/prior-art-*.md` — 五份前人资料索引（G85/NOVA、GX9、S5/Luminol、G9、GH5S）
- `research/map/nova-ui-text-map.md` — 机内文案全景表

## 开发约定（摘要）

- 地址换算只用 `g95_tools/g95_addr.py`（G95 program 是 `+0x7FE80000`，不是 GX9 的 `+0x80000000`）；
- 每个镜像必须过 `g95_addr_audit.py` / `g95_addr_lint.py`；
- 审计 FAIL 不产出可用镜像；手改镜像不得写卡/刷机；
- 固件 hook 前先读前人源码（`third_party/repos/` 只读参考，不随仓库分发）。
