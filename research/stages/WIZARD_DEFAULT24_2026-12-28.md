# 阶段：桌面向导默认 24 槽统一 + RAW 验证 + gx9-nova 对照 — 2026-12-28

> 本轮只改**桌面软件**、发布包里的 **LUT 清单**和说明文档。
> 相机底座固件（`68eb2f0a…`）、插件程序（`22d0f073…`）、字库（`53d6ffe3…`）**都没有改**，
> 助手没有刷机、没有写卡、没有删卡上的东西。
> 总状态仍以 `research/docs/STATUS-2026-12-22.md` §0 为准（本轮小节：2026-12-28）。

## 一、用户的问题（本轮）

1. `qfpr/gx9-nova` 这个 GX9 项目，功能和我们重合吗？有没有能移植的？
2. “硬件颗粒”是什么？“Wi-Fi/蓝牙共存”为什么新增？什么时候会遇到？
3. 用户自己实测：插件开着拍照并自动传到手机，正常 → 是不是不需要那个蓝牙功能？
4. 两件事：
   - 桌面软件默认装进相机的版本/清单不对：默认应该是含 **Kodak 2383、Agfa** 的那一版，
     **不含 Kodak 2393**；相机“关于”里显示的是 13.16 不是 13.17。
   - 手机 App 经 Wi-Fi 遥控拍照，JPG 和 RAW 看起来都带风格，正常吗？
   - 补充：RAW 在 Windows 看图软件里“先蓝一秒、再变彩色”，是不是有问题？
5. 桌面软件是不是修复字体之后的版本？改的是哪个目录？

## 二、结论

| 问题 | 结论 |
|---|---|
| gx9-nova 重合/可移植 | 高度重合（同一上游 NOVA、同系列 SoC）。能借的是**做法**：ETTR、JPEG 95/98%、电池 %、硬件颗粒、原厂菜单贴合、4K >100M 线索、片门全开 30p 线索、QEMU 模拟器。GX9 的地址/RAM 变量在 G95 全部不命中。详见 `research/map/prior-art-gx9.md` §13 |
| Wi-Fi/蓝牙共存 | **G95 不需要**。用户实测：插件开着拍照 + 自动传手机 PASS；手机 App 经 Wi-Fi 遥控拍照 + 发送 PASS |
| 默认 24 槽 | 已统一：首次安装、插件页两个按钮、发布目录手动包，写的都是同一份推荐 24（含 Kodak 2383、Agfa Ultra Color 100、Agfa Vista 200、Fuji 3513，不含 2393） |
| “关于”显示 V13.16 | 正常。v13.17 只换字库，程序文件和 v13.16 是同一个；**用户明确不要改这个数字**，只在说明书里解释 |
| 字体 | 软件包自带、手动包、用户卡上三处字库是同一个文件 `53d6ffe3…`（v13.17，g/p/q/y 下伸钩完整，j 保持小写） |
| JPG/RAW 都带风格 | 正常。风格只进 JPEG 和 RAW 里夹带的预览图；RAW 原始数据是完整彩色（已用用户实拍文件验证） |
| “先蓝一秒再变彩” | 正常。看图软件先显示文件里现成的预览（带风格），再换成自己解码 RAW 的结果（自然色） |
| 改的哪个目录 | 源码 `g95-wizard/`；发布包 `release/G95Wizard_v2_singlecard/`。`G95Wizard_v1`、`G95Wizard_v2_onedir`、`g95-installer` 未动 |

## 三、改了什么

### A. 桌面软件源码（`g95-wizard/`）

| 文件 | 改动 |
|---|---|
| `luts.py` | `default_pack()` 的 docstring 写明只是内置表库、不是软件默认；`recommended_slots()` 改为缓存包装 + `_build_recommended_slots()`（清单内容不变） |
| `app.py` | `do_plugin_general`：卡上有可读的 `G95LUTS.BIN` 就原样沿用，没有才写推荐 24 |
| `app.py` | `do_plugin_write(with_lut=True)`：用 `recommended_slots()` 现场生成 pack + 名字表再写卡 |
| `app.py` | 插件页文案：高级选项说明、按钮改名「写插件 + 字体 + 推荐 24 槽」、推荐卡写明 24 槽用卡上现有的 |
| `app.py` | 「相机怎么用」+1 条、「帮助 / 常见问题」+2 条（关于显示 V13.16 属正常；默认 24 槽是哪些） |
| `test_offline.py` | 新增 `check_default_write_paths()`（静态断言三个写默认的入口都走 `recommended_slots()`） |
| `reports/test_default24_paths.py` | 新增：真实 GUI 方法 + 模拟可移动卡，4 个场景 |
| `reports/make_sd_pack_default24.py` | 新增：从 `recommended_slots()` 生成发布目录手动包，带 `--check-only` 校验；只允许写仓库内目录 |
| `reports/shot_plugin_default24.py`、`reports/shot_faq_default24.py` | 新增：1000×700 截图脚本 |
| `tools/make_snapshot_default24.ps1` | 新增：快照脚本（已存在则拒绝覆盖） |
| `README.md` | 加“默认 24 槽只有一个来源”规则 |

### B. 发布包（`release/G95Wizard_v2_singlecard/`）

- `G95WizardSetup.exe`：`8aec6deacfc337ad8ba7bde3ad02fd9775dd6f65a304bf36362945bbff2e2ca4`（110,542,365 B）
- `G95Wizard\G95Wizard.exe`：`e2d54f7f8a029a9152bef2256eefa32cce4a24fc08ac9535e7e009fd7c3928ea`（9,043,658 B）
- `SD_UPDATE_v13.17_fontfit/`：重新生成为 **v13.17 字库 + 推荐 24 槽**
  （LDR `22d0f073…`、FONT `53d6ffe3…`、LUTS `8bf2726d…`、NAMES `c64144c7…`），
  与软件写进卡里的文件逐字节一致
- `archive/`（新增）：旧的 `SD_UPDATE_v13.16_desc/` 和含 2393 的
  `SD_UPDATE_v13.17_fontfit_mixed24_2026-12-23/` 移到这里留档，内容未改
- `发布说明.md`、`README-工具箱.md`、`docs/相机插件使用说明.md`、`SHA256SUMS` 已同步

### C. 文档 / 索引 / 快照

- 快照：`archive/snapshots/2026-12-28_e2d54f7f_g95_wizard_default24/`（源码 + 产物 + 测试 + 截图 + 发布文档 + `SNAPSHOT.md`）
- `archive/snapshots/README.md`、`PROJECT-INDEX.md`、`research/docs/STATUS-2026-12-22.md`、`CHANGELOG.md`、`AGENTS.md` 头部指针
- 前人资料库（活文档）：`research/map/prior-art-gx9.md` §13（新增）、`prior-art-g85-nova.md` §0 + §5.7（新增）

## 四、发现的问题

### 1. 软件里有两个“默认 24 槽”（已修）

- 第 6 步写推荐 24；「插件更新」页两个按钮却退回 `luts.default_pack()`
  （`assets/G95LUTS.BIN`，24 个富士内置表，`1d38b183…`）。
- 事故记录：`research/evidence/incident_2026-12-28_wizard_two_default_lut_lists.json`
  （根因、修复、回归检查、预防）。

### 2. 用户卡上的状态（只读查看，未改动）

- 记录：`research/evidence/card_write_2026-12-28_wizard_first_install.json`；
  备份：`firmware/dumps/card_backups/card_backup_2026-12-28_wizard_first_install/`
- 程序 + 字库 = v13.17；24 槽 = 推荐 24，**第 24 槽是 False colour**（默认是 Agfa Vista 200，
  用户 01:50 在 LUT 管理临时换的）→ 相机菜单里找不到 Agfa Vista 200 不是版本问题。
- 卡根仍留着 `G95__V13.bin`（底座固件 `68eb2f0a…`，00:19 写底座卡时留下；
  用户当时用的还是 2026-12-27 的发布包，没有“写插件后自动删除”）→ 相机按回放会先提示“是否更新固件”。
- 新默认包与卡上的包逐槽比较：24 槽里 23 槽的表字节 + flags 完全相同，只有第 24 槽不同。

### 3. “关于”显示 `NOVA V13.16`（不是缺陷）

- 字样写死在 `g95-tools/g95_nova_v13_16_zh_desc_build.py:206-207`（`V1311_STRINGS["about_v"]`），
  v13.17 的构建器没有覆盖它。用户明确不要改数字。

### 4. RAW 与风格（已验证）

- `research/evidence/raw_look_verification_2026-12-28.json`；
  脚本 `research/evidence/raw_look_verification_2026-12-28/rw2_look_check.py`
- 用户照片（False colour 风格，手机 App 遥控拍摄）：RW2 `d2cfd7b8…`、JPG `3eefd1de…`（不入库）。
- 内嵌预览 JPEG 1920×1440，平均 RGB (27.2, 102.7, 141.5) ≈ 相机 JPG (27.0, 102.7, 141.2) → 预览带风格。
- CFA 均值（减黑电平 145）R 132.3 / G 284.0 / B 127.7；79,134 个 16×16 块的 R−B 标准差 51.5 DN，
  偏红 > +20 DN 的 20,136 块、偏蓝 < −20 DN 的 18,127 块 → 原始数据完整彩色。
- 用户看到的“先蓝一秒再变彩”= 看图软件先显示现成预览、再换成自己解码 RAW 的结果。

### 5. Wi-Fi/蓝牙共存守卫：G95 不需要

- `research/evidence/wifi_bt_plugin_coexist_user_2026-12-28.json`（用户口头实测；已回写 RAW 实测结论）。

### 6. gx9-nova 对照

- `research/map/prior-art-gx9.md` §13；本机静态核对
  `research/evidence/gx9qfpr_crosscheck_static_2026-12-28/`（4 个只读脚本 + `outputs.txt`）。
- 负结果：GX9 的 RAM 常量在 G95 program 0 命中；GX9 Open Gate 字节模式 0 命中。

### 7. 助手本轮的沟通失误（已当场更正，记作教训）

- 说“看 Agfa Vista 200 在不在可以确认是不是 v13.17”——只对手动包成立，对软件写的清单不成立。
- 说“默认推荐 24 里没有 Agfa Vista 200”——错，它在第 24 槽（没核对清单就下结论）。
- 把用户的相机照片说成“手机截图”——用词错误。
- 把“默认版本不对”理解成“要改关于页的数字”，并开始准备重建——理解错需求。
- 第一次解释 RAW 时没讲清“看图软件分两步显示”，用户连续两次没看懂/以为不正常。

## 五、prior-art 记录

```
prior-art:
  library:      gx9（项目 C = qfpr/gx9-nova）、g85-nova
  file:         third_party/repos/gx9-nova-qfpr/repo（HEAD 2eef9440…，只读，不运行）
                src/stub/wifi_guard.c:1-40（Wi-Fi/蓝牙共存）
                research/map/prior-art-gx9.md §13（全部节点与行号）
                third_party/repos/nova/README.md:75、third_party/repos/nova/docs/features.md:46
  func:         gx9-nova：wifi_guard（进 Wi-Fi/蓝牙前卸原补丁、退出后重装）；
                硬件颗粒 g9grain；JPEG 95/98%；ETTR 直方图；片门全开 30p；QEMU 模拟器
                NOVA：风格/颗粒 “JPEG only; RAW files are never touched”
  what:         gx9-nova 把整套 NOVA 移到 GX9 并加 24 项独占功能；
                NOVA 的风格处理只进 JPEG，RAW 不动
  g95_counter:  G95 插件 look 套在显影提交路径（live 0x8405C506 / still 0x8405C99E → 0x8405BB78）
  same:         机制与做法（颗粒只影响 JPEG、ETTR 读直方图、模拟器思路）
  differ:       所有 GX9 地址、RAM 变量、键值、尺寸（两机布局不同；静态核对 0 命中）；
                G95 插件窗口已满（131,024 / 131,072 B），不能整块搬代码
  verify:       g95_addr.py 门禁 + 只读静态扫描（evidence/gx9qfpr_crosscheck_static_2026-12-28）；
                RAW 结论用用户实拍 RW2 在本机解码验证（raw_look_verification_2026-12-28）；
                Wi-Fi/蓝牙共存用用户实机测试排除（wifi_bt_plugin_coexist_user_2026-12-28）
  no_prior_art: 桌面软件“两个默认清单”属于本项目自己的缺陷，三库无对应物
                （搜索词 default_pack / recommended_slots / G95LUTS.BIN）
```

## 六、证据索引

| 文件 | 内容 |
|---|---|
| `archive/snapshots/2026-12-28_e2d54f7f_g95_wizard_default24/SNAPSHOT.md` | 本版快照、验证表、重建步骤、已知缺口 |
| `research/evidence/incident_2026-12-28_wizard_two_default_lut_lists.json` | 两个默认清单的事故记录 |
| `research/evidence/card_write_2026-12-28_wizard_first_install.json` | 用户卡上状态（只读） |
| `firmware/dumps/card_backups/card_backup_2026-12-28_wizard_first_install/` | 卡上 8 个插件/数据文件备份 + `MANIFEST.sha256` |
| `research/evidence/raw_look_verification_2026-12-28.json` | RAW 不受风格影响的实测数据 |
| `research/evidence/raw_look_verification_2026-12-28/` | 验证脚本 + 输出 |
| `research/evidence/wifi_bt_plugin_coexist_user_2026-12-28.json` | Wi-Fi/蓝牙共存用户实测 |
| `research/evidence/gx9qfpr_crosscheck_static_2026-12-28/` | gx9-nova 本机静态核对脚本与输出 |
| `research/map/prior-art-gx9.md` §13 | gx9-nova 节点索引、功能对照、可移植清单 |
| `research/map/prior-art-g85-nova.md` §0、§5.7 | 风格与 RAW |
| `release/G95Wizard_v2_singlecard/发布说明.md` | 面向用户的更新说明 |

## 七、验证 / 门禁

| 门 | 内容 | 结果 |
|---|---|---|
| 强制门禁 | `python g95-tools/g95_addr.py` | PASS |
| G0a | prior-art 记录（上节） | PASS |
| G1 可复现 | 快照含全部源码/资产/产物；`make_sd_pack_default24.py` 两次生成逐字节相同 | PASS |
| G3 行为 | `test_offline.py`（含 `check_default_write_paths`）、`reports/test_default24_paths.py` 4/4、`reports/test_singlecard_rescue.py`、`app.py --selftest` | 全 PASS |
| 打包版 | `G95Wizard.exe --selftest`、`G95WizardSetup.exe --selftest` | PASS |
| 视觉 | 1000×700 插件页（高级展开）、相机页 FAQ、帮助页 FAQ 截图目检 | PASS |
| 发布包一致性 | 发布目录手动包 `--check-only`；发布目录与 `dist` 逐字节相同；`SHA256SUMS` 校验 | PASS |
| G4/G5 实机 | 助手未做任何实机操作；用户的首次安装由用户本人用桌面向导完成（见卡上记录） | — |
| G6 归档 | 本文件 + incident + evidence + 快照 + 索引 | 本轮 |

## 八、经验 / 教训

1. **“默认”类概念只能有一个来源**。改“默认 24 槽”时要把所有入口一起找出来
   （`default_pack` / `recommended_slots` / `G95LUTS.BIN`），不能只改用户碰到的那一个；
   新入口必须登记进 `check_default_write_paths`。
2. **发布目录的手动包要由脚本从同一来源生成**，不手工拼；带 `--check-only`。
3. **说某个东西“在不在清单里”之前先跑代码核对**；本轮两次说错都被用户当场指出。
4. **解释现象要按用户会看到的顺序讲**（第一秒看到什么、之后看到什么），
   否则用户会用“要么一直 A 要么一直 B”的逻辑来反驳。
5. **用户的实拍文件只存数值和哈希**，照片不入库；看完的临时副本要删掉。
6. 用户说“版本不对”时，先确认指的是**装进去的默认内容**还是**显示的字样**，再动手。

## 九、下一步（等用户）

1. 用户用新版 `G95WizardSetup.exe` 覆盖安装（旧版不会自动更新）。
2. 「插件更新 → 高级选项 → 写插件 + 字体 + 推荐 24 槽」→ 拔电池 10 秒 → 开机。
   预期：① 按回放不再提示更新固件（卡根 `G95__V13.bin` 被自动删除）；
   ② 第 24 槽回到 `Agfa Vista 200`，小写 g 弯钩完整；③ 24 槽 = 推荐 24。
3. 用户确认后，在 `archive/snapshots/README.md` 把本快照状态改为“用户确认”。
4. gx9-nova 的可移植候选（`prior-art-gx9.md` §13.5）均**未立项**，需要用户点头再开。
