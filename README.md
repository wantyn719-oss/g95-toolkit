# G95 Toolkit（G95 工具箱）— Panasonic Lumix DC-G95 固件拓展

> 给 Lumix DC-G95（MC381，官方 V1.2）加一套 **SD 卡插件式** 的增强功能：
> 刷一次底座后，日常只换卡上的插件文件；拔卡即回原厂，不碰 flash。
>
> 当前稳定基线：**v13.17**（`G95LDR.BIN` `22d0f073…` + `G95FONT.BIN` `53d6ffe3…`）
> 桌面工具：`G95Wizard` 2026-12-28 版（便携 `1fb3e892…` / 安装包 `a2f2ac5a…`）
>
> 早期内部代号 “G95 NOVA”；与 [frxncyyy/nova](https://github.com/frxncyyy/nova) 是**两个独立项目**，
> 本项目只参考其公开架构与文档，不包含对方代码。

> ⚠ **机型限制**：目前我手头只有 **Panasonic DC-G95（MC381，官方 V1.2）**，所以不能完全保证 G95D、G97 也能使用该插件；**不要把 G95 的底座/安装包直接刷到其他机型**。
> 其他机型的差异、风险和移植步骤见 [`docs/PORTING-OTHER-MODELS.md`](docs/PORTING-OTHER-MODELS.md)。

## 下载

- **普通用户（Windows）**：到本仓库的 **Releases** 下载 `G95WizardSetup.exe`（安装版）或
  `G95Wizard.zip`（便携版，解压即用）。
- **只想看源码**：`python g95-wizard/app.py`（需要 Python 3.14+ 与 `customtkinter` 等依赖）。
- **官方固件不随包提供**：请自行从 Panasonic 官网下载 `G95__V12.zip`（= `MC381.upd`），
  软件只校验官方 SHA-256。

[目录说明书](MANUAL.md) · [English summary](#english-summary) · [功能](#功能) · [安装](#安装) · [构建与验证](#构建与验证) · [安全红线](#安全红线)

---

## 这是什么

G95 的官方固件由多个组件组成（program、postboot1–5、rootfs 等）。本项目：

1. 用服务模式 + 官方 V1.2 固件，写入一个**改过的底座**（只改启动/加载路径，保留原厂功能）；
2. 底座在开机后从 SD 卡拉取 `G95LDR.BIN` 插件到 RAM 执行；
3. 插件在 RAM 里挂钩子、改参数、画菜单 —— **不写 flash、不改相机设置、拔卡即回原厂**。

> 底座 flash：`68eb2f0a…`（2026-12-10 起未再改动）。
> 官方救砖包：`firmware/official/MC381.upd`（`b9a1511d…`）。

---

## 功能

### 胶片模拟 / LUT
- 内置 24 款胶片风格（Velvia、Classic Neg、Acros、Eterna、Fuji 3513 等）；
- 单层/双层 3D LUT 叠加，强度可调；
- 每款 LUT 独立记忆反差/高光/阴影/饱和微调；
- 7 套 8 通道分色预设（含「金橙翠绿」「浓暖日落」）；
- 12 槽预设库，一键保存/召回；
- 取景与 JPEG 同时生效（live + still 双路径）。

### 视频
- FHD 50M / 100M / 200M ALL-Intra（原厂隐藏档）；
- 4K 24p 无裁切 1.12X / Open Gate 3:2 / 4:3 / Cinema 4K；
- 解除 29:59 录制时长；
- Synchro Scan 微调快门防频闪。

### 拍摄辅助 / 工具
- Live ND（多重曝光 64 张，模拟长曝光）；
- 构图参考线、90% 安全框、录制红框、夜间红屏；
- M 档曝光补偿、最低快门、ISO 上下限；
- 快门次数/开机次数、关于本机；
- 中文菜单 + 自定义呼出键。

---

## 安装

### 前置
- Panasonic DC-G95（MC381），官方 V1.2；
- 一张 **全新 exFAT 格式化** 的 SD 卡（旧卡反复写容易掉盘）；
- 满电电池；
- 官方救砖包在电脑上（自行从官网下载的 `MC381.upd` / `G95__V12.zip`；本仓库不分发）。

### 一次性：USB 驱动（WinUSB）

相机进服务模式后，Windows 需要 **WinUSB** 驱动才能被工具识别。用免费工具 Zadig 装一次：

1. 下载 Zadig：**https://zadig.akeo.ie/**（第三方工具，本仓库不捆绑）；
2. 相机进服务模式并插 USB（单张 + 按住 `DISP + AF/AE LOCK` 开机到画面出现，USB 选「PC」）；
3. 打开 Zadig → `Options` → `List All Devices` → 选 `DC-G95 (04DA:2370)`；
4. 右边驱动选 **WinUSB** → 点 `Install Driver`（或 `Replace Driver`）；
5. 装好后设备管理器里不再有黄色感叹号；以后不用再装。

> 桌面软件右下角的「驱动帮助」里也有这个地址，并带「打开 Zadig 下载页」按钮。
> 这一步只影响电脑识别相机，不会修改相机。

详见 `docs/WINUSB驱动.md`。

### 首次：刷底座（只做一次）
1. SD 卡根放 `G95__V13.bin`（**不要**同时放 `G95LDR.BIN`）；用桌面工具的“首次安装”会自动生成；
2. 相机：单张 + 按住 `DISP + AF/AE LOCK` 开机 → USB 连电脑；
3. `python g95-tools/g95_policy_probe.py arm2`；
4. 拔 USB → 按回放 → 出现 `1.2 → 1.3` 提示 → 确认 → 等进度条；
5. 正常开机，版本显示 1.0（body 字段 `0x0101`）即成功。

### 日常：换插件
1. 卡根放 **成对** 的 `G95LDR.BIN` + `G95FONT.BIN`（本仓库 `artifacts/plugins/nova_v13_17_zh_fontfit/`，
   或 Releases 里的 SD 包）；
2. 插卡开机 → 长按 `MENU` 打开 NOVA 菜单（或按一次回放加载）；
3. 换版本/换卡后建议拔电池 10 秒再开机。

### 桌面工具（推荐给非技术用户）

**Releases** 里的 `G95WizardSetup.exe`（Windows 安装包，推荐）或 `G95Wizard.zip`（便携版，免 Python）：

- 首次安装向导：官方 V1.2 → 本地生成底座 → 底座卡 → 服务模式 → 刷入 → 验证 → 插件 + 字体 + LUT；
- 24 槽 LUT 管理：导入 `.cube`、替换、备份/恢复、写卡 CRC 读回；
- 救砖卡制作（官方 `MC381.upd` + 通道 4 说明）。

源码在 `g95-wizard/`；本地打包：`python g95-wizard/build_exe.py` / `build_setup.py`。

安装包会创建开始菜单/桌面快捷方式，并出现在 Windows「应用和功能」里，可正常卸载。

详见 `g95-wizard/README.md`。底座由用户自己的官方固件在本地生成，不随包分发松下固件。

### 救回官方
- 卡根放 `MC381.upd` → 关机 → 按回放 → 确认 → 等进度条；
- 备用：拨盘自拍计时 + 按住 `DISP + AF/AE LOCK` 开机（通道 4）。

---

## 构建与验证

所有构建都是离线、可复现的；每个产物有独立快照（源码 + 镜像 + 报告 + 测试输出）。

```bash
# 强制门禁（每次会话先跑）
python g95-tools/g95_addr.py

# 构建 + 验证当前版本（v13.17 字库/插件）
python g95-tools/g95_nova_v13_17_zh_fontfit_build.py
python g95-tools/g95_nova_v13_17_zh_fontfit_verify.py

# 写卡（必须成对，--keep 保留其他文件）
python g95-tools/g95_sdcard.py write --src artifacts/plugins/nova_v13_17_zh_fontfit/G95LDR.BIN  --name G95LDR.BIN  --confirm --keep
python g95-tools/g95_sdcard.py write --src artifacts/plugins/nova_v13_17_zh_fontfit/G95FONT.BIN --name G95FONT.BIN --confirm --keep
```

- 地址换算只许用 `g95-tools/g95_addr.py`（G95 program 是 `+0x7FE80000`，不是 GX9 的 `+0x80000000`）；
- 每个镜像必须过 `g95_addr_audit.py` / `g95_addr_lint.py`；
- 构建器审计 FAIL 不产出可用镜像；手改镜像不得写卡/刷机。

详见 `PROCESS.md`（G0–G6 门禁）与 `FIRMWARE-ANALYSIS-RULES.md`。

---

## 安全红线

- **永久禁用** `[0x06393CD0] |= 0x40`（会霓虹绿/暗屏/卡死）；
- FS 读/写缓冲必须 `< 0x10000000`（`LOWBUF = 0x0639A140`）；
- `G95LDR.BIN` + `G95FONT.BIN` **必须成对**；
- 不刷 flash、不碰 `0x40000000`、卡根**严禁** `MC381e.upd`；
- 刷写中不能断电；每次刷机前满电 + 救砖包 + 单变量。

---

## 给开发者 / 源码

普通用户不需要看这部分。先看 [`docs/CODE-MAP.md`](docs/CODE-MAP.md)；逆向经验见 [`docs/REVERSE-ENGINEERING-EXPERIENCE.md`](docs/REVERSE-ENGINEERING-EXPERIENCE.md)，带命令的操作手册见 [`docs/PORTING-WORKBOOK.md`](docs/PORTING-WORKBOOK.md)（哪块代码负责什么、
想改某个功能看哪个文件），再看 [`docs/DEVELOPERS.md`](docs/DEVELOPERS.md)（构建/验证入口）
和 [`docs/PROJECT-STRUCTURE.md`](docs/PROJECT-STRUCTURE.md)（源码/产物/固件/第三方怎么分）。

---

## English summary

**G95 Toolkit** is a clean-room, SD-card based firmware extension for the Panasonic
Lumix DC-G95 (MC381, stock V1.2). A one-time modified boot base loads a
`G95LDR.BIN` plugin from the SD card into RAM; the plugin hooks UI/display/image
paths to add film LUTs, video quality unlocks, composition guides, Live ND, etc.
Nothing is written to flash at runtime; removing the card restores stock behavior.

- Stable baseline: **v13.17** (`G95LDR.BIN` `22d0f073…` + `G95FONT.BIN` `53d6ffe3…`)
- Desktop wizard: **2026-12-28** build (`1fb3e892…` / setup `a2f2ac5a…`)
- Base flash: `68eb2f0a…`
- Rescue: official `MC381.upd` (not bundled)
- Reproducible snapshots are kept locally (about 2.6 GB) and are not part of this repository.

---

## 法律与免责

- 本项目与 Panasonic 无关；仅用于**自己拥有的相机**的研究与个人使用。
- 自有代码按 **MIT + Commons Clause** 发布（见 `LICENSE`）；内置 LUT/照片等第三方内容见 `NOTICE.md`。
- 仓库**不包含** Panasonic 官方固件/解密组件/救砖包；这些文件需自行从官方渠道获取。
- **发布时不要把官方 V1.2 固件上传到 GitHub（仓库/Release/LFS 都不要）**：它是松下版权文件，公开分发可能侵权、被 DMCA 下架，账号也可能受影响。GitHub 只放安装包、源码、补丁和说明；官方固件让用户从松下官网下载，工具只校验 SHA。
- 刷机有变砖风险；请先准备官方救砖包与满电电池。作者不对任何损坏负责。
- 第三方参考项目（NOVA、GX9、Luminol、G9、GH5S 等）版权归其作者；本项目只读参考其机制，不复制其代码/数据。
