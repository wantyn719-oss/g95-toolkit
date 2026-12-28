# GitHub 清空重传记录（2026-12-28）

- 仓库：`wantyn719-oss/g95-toolkit`（**私有**）
- 操作：用新的干净提交**强制覆盖 `main`**；GitHub 上原来的文件/历史不再保留。
- 新仓库内容：**1052 个文件，约 51.5 MB**，顶层只有：
  `g95-wizard/`、`g95-tools/`、`g95-sdk/`、`fsapi/`、`research/`、`artifacts/`、
  `release/`、`docs/`、`README.md`、`MANUAL.md`、`LICENSE`、`NOTICE.md`、`CHANGELOG.md`、
  `PROJECT-INDEX.md`、`PROJECT-ROADMAP.md`、`G95-固件拓展项目-能力地图.md`。
- 明确不包含：`firmware/`、`archive/`、`third_party/`、`g95-fw/`、`external/`、
  `release/.../G95Wizard/`、`G95WizardSetup.exe`、任何 `.upd`/固件 zip/卡备份。
- 旧 `g95-fw/`、`external/` 在远程树中 0 个文件。
- Draft Release `v13.17` 已重建，附件：
  - `G95WizardSetup.exe`（`a2f2ac5a…`，110,552,652 B）
  - `G95Wizard.zip`（40,416,531 B）
  - `SD_UPDATE_v13.17_fontfit.zip`（147,936 B）
- 本地发布副本：`C:/Users/91344/Desktop/g95/g95-clean-repo`（新结构，已 force-push）。
- 验证：
  - `gh api .../git/trees/main?recursive=1` 无旧目录；
  - `MANUAL.md` 已在远程仓库；
  - 桌面软件/插件回归在整理前已全 PASS（见 `docs/MIGRATION-2026-12-28_step2.md`）。

## 公开与发布（2026-12-28）

- 仓库已改为 **Public**：<https://github.com/wantyn719-oss/g95-toolkit>
- Release `v13.17` 已从 Draft **正式发布**：
  <https://github.com/wantyn719-oss/g95-toolkit/releases/tag/v13.17>
- 附件：`G95WizardSetup.exe`（`a2f2ac5a…`）、`G95Wizard.zip`、`SD_UPDATE_v13.17_fontfit.zip`。
- 公开仓库不包含 `firmware/`、`archive/`、`third_party/`、`g95-fw/`、`external/`。
- 普通人下载后仍需自备：松下官方 V1.2 固件 + WinUSB 驱动（Zadig，软件内有下载按钮）。

## 经验文档与密钥处理（2026-12-28）

- 新增 `docs/REVERSE-ENGINEERING-EXPERIENCE.md`：密钥恢复方法（不含密钥值）、找函数、仿真骨架、安全验证、AI 使用边界。
- 从公开仓库删除 `g95-tools/g95_key.txt`（G95 的 16 字节解密密钥）；新增 `g95-tools/README-KEY.md` 说明“自己恢复密钥后放到这里”。
- 本地工作目录仍保留 `g95-tools/g95_key.txt` 用于构建；公开仓库不再包含。
