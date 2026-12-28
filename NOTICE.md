# 第三方组件与来源说明 / Third-party notices

本仓库的**自有代码**按 `LICENSE`（MIT + Commons Clause）发布。仓库里还包含/使用了以下第三方内容：

## 随仓库分发的数据

| 内容 | 位置 | 来源 | 许可 |
|---|---|---|---|
| `NOVALUTS.BIN`（326 条 LUT） | `g95-wizard/assets/NOVALUTS.BIN` | [frxncyyy/nova](https://github.com/frxncyyy/nova)（G85/GX80 NOVA 项目） | MIT + Commons Clause（不可售卖），全文见 `g95-wizard/assets/NOVA_LICENSE.txt` |
| Film-Luts `.cube` 与打包表 | `g95-wizard/assets/film_luts/`、`g95-wizard/assets/G95LUTS_FILMLUTS.BIN` | [YahiaAngelo/Film-Luts](https://github.com/YahiaAngelo/Film-Luts) | MIT，全文见 `g95-wizard/assets/FILM_LUTS_LICENSE.txt` |
| 预览用照片 | `g95-wizard/assets/preview/` | StockSnap.io | CC0 |
| 插件二进制（`G95LDR.BIN` / `G95FONT.BIN`） | `artifacts/plugins/nova_v13_11_zh/`、`artifacts/plugins/nova_v13_17_zh_fontfit/` | 本项目构建；LUT 数据来源同上 | 同本仓库 LICENSE |

内置 LUT 的来源说明也写在 `g95-wizard/assets/BUILTIN_LUTS_NOTICE.md`。

## 构建/运行依赖（不随源码仓库分发，打包版内含）

- customtkinter（MIT）、Pillow（HPND）、numpy（BSD-3-Clause）、PyInstaller（GPL-2.0 with exception）、rawpy / LibRaw（LGPL-2.1 / CDDL-1.0）、ttk（Python/Tk）。
- 打包版 `G95Wizard.exe` / `G95WizardSetup.exe` 内含上述依赖的二进制；相应许可证随 PyInstaller 打包目录保留。

## 明确不随仓库分发

- Panasonic 官方固件 `MC381.upd` / `G95__V12.zip`、解密后的固件组件、EEPROM 校准备份；
- `third_party/repos/` 下的第三方参考项目（各自版权，仅本地只读克隆）；
- 作者的 SD 卡备份、实机日志和照片。

官方固件请自行从 Panasonic 官网下载；本工具只校验官方 SHA-256，不分发固件本体。

## 商标与免责

“Panasonic”“Lumix”是 Panasonic Holdings Corporation 的商标。本项目与 Panasonic 无关，
未被其认可或支持；仅用于自己拥有的相机的 interoperability 研究与个人使用。刷机有风险，
后果自负。
