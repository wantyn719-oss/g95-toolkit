# G95 固件项目：标准化工作流程（2026-12-09 起）

> 背景：早期用“手算地址 + 出错只改一处”的方式，导致三次死机
> （hook 目标 0x84940000、缓存地址 0x844CB110）。从今天起按下面的
> 工程流程做，禁止手工作坊式操作。

## 1. 铁律

1. **地址不许手算**。所有链接/运行时/公共地址转换只能调用
   `g95-tools/g95_addr.py`；该模块自带自测（`python g95_addr.py`）。
2. **每次构建必须有审计**。`g95_postboot1_probe_build.py` 生成镜像后
   自动跑 `g95_addr_audit.py`；FAIL 的镜像不允许写卡、不允许刷。
3. **一次只改一个变量**。每次实机测试只验证一个假设；地址、时机、
   数据布局分开测。
4. **没有明确授权不刷 flash**。刷机前必须有：满电电池、官方救砖包、
   已写卡的救回方案、用户明确同意。
5. **每次实机操作必须存档**。成功写 `*_success.json`，失败写
   `incident_*.json`，并补一个回归检查。
6. **第 0 条：先查前人方案（G85/NOVA、GX9、S5/Luminol）**。任何调查/
   构建/实验前，先在 `frxncyyy/nova`、`hoangphi01/novax9`、
   `angelevil-code/gx9-nova-menu`、`LumiMod/Luminol` 里搜对应功能并读
   实际代码，写 `prior-art:` 记录（前人文件/函数、做什么、G95 对应物、
   相同/不同、本机验证方法）。没有对应物时写清搜索词/文件并标注
   “no prior art”。五份索引：`research/map/prior-art-g85-nova.md`、
   `prior-art-gx9.md`、`prior-art-luminol-s5.md`；第四份（2026-12-19）：
   `research/map/prior-art-g9-ram-unlocker.md`（视频规格键/码率思路，只读参考，
   克隆在 `third_party/repos/g9-ram-unlocker/repo`，不运行其中任何程序）；
   第五份（2026-12-19 深夜）：`research/map/prior-art-gh5s-yipeng.md`
   （GH5S Yi Peng 魔改固件：原生 10-bit 4:2:2 判定/描述符、空闲 postboot3/4
   持久化，只读参考，克隆在 `third_party/repos/yipeng-gh5s/repo`，不运行其中任何程序）。
   GX9 第三项目（2026-12-28）：`qfpr/gx9-nova`（整套 NOVA 移植 + 24 项 GX9
   独占功能 + QEMU 整机模拟器，只读克隆在 `third_party/repos/gx9-nova-qfpr/repo`，
   不运行其中任何程序；记录在 `research/map/prior-art-gx9.md` §13）。
   **没有 `prior-art:` 记录 = G0a FAIL，不得进入 G0。**
6.1 **三库是活文档（2026-12-12 用户要求）**：先查索引的 §0 速查表，
   再按 `file:line` 读源码；新的可复现发现、负结果、状态变化
   （实机 PASS / 离线 PASS / 未做 / 不能搬）必须回写对应文档。
   阶段归档时检查三份索引是否过时；外部机制可借，地址/键值/尺寸/
   时序/任务模型必须在 G95 本机重新验证。
7. **实机前固件对应预检（2026-12-12 用户要求）**。在安排任何相机操作前，
   必须生成 `research/preflight/<plugin>_<date>.json` 并逐条核对：
   - hook 站点原始字节、目标地址、Thumb/ARM 模式、prologue/continuation、
     调用上下文；
   - 被调固件函数的入口字节、ABI、前置条件（EGL 上下文/显示状态/任务）、
     调用时序；
   - **函数地址必须从固件名字表/调用链反查，项目常量不能自证**；
     预检记录 `name -> func` 来源，并断言常量等于表中的地址；
   - 首帧/前 N 帧：仿真断言先放行、后冻结；显示/GPU 未就绪时禁止
     wait/swap；
   - 仿真里用 `bx lr` 直接替代固件函数**不算验证**；
   - 任一条无固件证据 = 不得上机；违反 = 版本作废。
   “测试前代码要跟固件信息对得上，不能犯低级错误。”

## 2. 门禁（G0–G6）

| 门 | 内容 | 工具 |
|---|---|---|
| **G0a** | **前人方案：先读 G85/NOVA、GX9、S5/Luminol 实际源码并写 `prior-art:` 记录** | 三份 `prior-art-*.md` + 记录 |
| G0 | 静态模型：地址空间、函数边界、调用链 | capstone / g95_addr |
| G1 | 构建可复现：SHA、逐字节差异、尾部空窗 | builder report |
| G2 | 地址审计：hook/bridge/payload 每个调用目标 | g95_addr_audit |
| G3 | 仿真：Unicorn 跑 payload 控制流（能做多少做多少） | g95_*_sim |
| **G3.5** | **实机前固件对应预检：hook 原始字/模式/ABI/前置条件/首帧时序** | `research/preflight/*.json` + 逐条核对 |
| G4 | 只读实机：服务模式读回补丁/状态 | g95_native（只读） |
| G5 | 受权刷机：满电、救砖包、单变量 | 用户授权 |
| G6 | 归档 + 复盘 + 回归检查 | incident/success JSON |

**G2 不过，禁止进入 G5。**

### 2.1 `prior-art:` 记录模板（G0a 必填）

每个调查/构建/实验的文档、报告或提交说明里必须有这一段：

```
prior-art:
  library:      g85-nova / gx9 / luminol-s5（可多选；三库都没有才写 no_prior_art）
  file:         前人源码/文档路径（带行号更好）
  func:         前人函数/地址/机制名
  what:         它做什么（一两句）
  g95_counter:  G95 的对应函数/调用点/数据结构
  same:         哪些逻辑可以照搬（模式，不是地址）
  differ:       哪些不能照搬（地址、核、loader/任务架构、键值、尺寸、时序）
  verify:       本机怎么验证（g95_addr / capstone / sim / 只读实机）
  no_prior_art: 三库都没有对应物：搜索词 + 文件 + "no prior art"
```

**没有这段 = G0a FAIL**；G0a 不过不得做 G0 静态分析、构建或实机测试。

## 3. 变更控制

- 每个镜像都有 SHA-256、payload SHA、检查项、地址审计输出；
- 每个失败都记录：症状、证据、根因、修复、回归检查、预防措施；
- 已死机的镜像保留为反例（`G95__V13_*_bricked.bin`），审计工具必须
  能稳定判 FAIL；
- 构建脚本不得包含魔法常量转换；统一走 `g95_addr.py`。
- **源码快照（2026-12-13 用户要求，见 AGENTS 规则 13）**：项目将来要
  开源，任何一版都必须能从仓库文件原样重建。**只有 SHA 和日志不算保留。**
  1. 每次构建产物过门禁后，立刻建
     `archive/snapshots/<日期>_<sha前8位>_<简述>/`，放：
     产出该镜像的**全部源码原样拷贝**、镜像本身、构建/审计/预检报告、
     日志、`SNAPSHOT.md`（SHA、命令、依赖、缺口、重建步骤）。
  2. **禁止覆盖式开发**：要改就新建 builder 文件，旧脚本和旧快照永不删；
     在 `archive/snapshots/README.md` 标注哪一版是活动版本。
  3. 实机验证过的版本加 `VERIFIED.md`（日期、步骤、日志 SHA、观测量），
     并在 `snapshots/README.md` 的“已实机验证”表登记；其中文件不得再改。
  4. **上机前必须能回答“这个镜像能否用仓库文件原样重建”**，答不上来
     不许上机。
  5. 教训：2026-12-12 实机 PASS 的 `a59342ca…` 因 builder 被覆盖而
     无法重建，只剩日志和照片；2026-12-13 五轮修改叠在同一文件上，
     失败后无法定位是哪一步引入。

## 3.1 当前快照

| 快照 | SHA | 状态 |
|---|---|---|
| `archive/snapshots/2026-12-13_b748ec5b_menu_playback_verified/` | `b748ec5b…` | **实机 PASS**；回放菜单状态机基线（不画界面） |
| `archive/snapshots/2026-12-13_f1b1c80f_menu_text/` | `f1b1c80f…` | **实机 PASS**；三行文字菜单 |
| `archive/snapshots/2026-12-13_92e8ad7a_menu_text_lut/` | `92e8ad7a…` | **实机 PASS**；菜单 + LUT（Velvia/Acros/OFF） |
| `archive/snapshots/2026-12-14_43a7ef68_menu_text_lut_dpad/` | `43a7ef68…` | 实机运行（部分）：上/下可导航；左键弹 Wi-Fi、抢键卡顿 |
| `archive/snapshots/2026-12-14_2f093629_menu_lut_drop/` | `2f093629…` | **实机死机（撤回）**；LR 在 `bl` 前恢复 → 死循环 |
| `archive/snapshots/2026-12-14_9aaa0776_menu_lut_pass/` | `9aaa0776…` | **实机死机（撤回）**；直通探针，同一 LR bug |
| `archive/snapshots/2026-12-14_22d1f37d_menu_lut_drop2/` | `22d1f37d…` | 实机运行：LR 修正不死机；环事件过滤无效 |
| `archive/snapshots/2026-12-14_4f62289d_menu_lut_swallow/` | `4f62289d…` | 实机：分发器 0 条动作，判死 |
| `archive/snapshots/2026-12-14_355088b3_menu_lut_menukey/` | `355088b3…` | 实机：覆盖层盖住原厂菜单；右键漏到回放 |
| `archive/snapshots/2026-12-14_2666b35e_menu_lut_menukey2/` | `2666b35e…` | 离线 PASS / 已写卡；**右键=关闭（当前活动版本）** |
| `archive/snapshots/2026-12-13_c323e9a9_menu_draw_24look/` | `c323e9a9…` | 离线 PASS / 实机失败；仅作对照 |

## 4. 失败复盘模板

```json
{
  "date": "...",
  "image_sha256": "...",
  "symptom": "相机做了什么/没做什么",
  "evidence": "读回值、日志、反汇编",
  "root_cause": "一句话，必须是可复现的机制",
  "fix": "改了什么",
  "regression": "哪个工具/检查能在下次提前拦住",
  "prevention": "流程上怎么避免"
}
```

## 5. 插件日志（后续功能的基础设施）

- 插件在**安全点**写 `A:\G95LOG.TXT`：入口、钩子安装完成、首次应用；
- **图像/音频热路径内禁止调文件系统**；热路径只写内存计数；
- 日志写入失败不能影响相机，失败就静默跳过；
- 每个插件第一行日志包含插件名和版本。

## 6. 当前状态（2026-12-09）

- 正常模式 SD 加载器已实机跑通：`68eb2f0a…`，`A:\G95W.TXT` = `UILOAD`；
- 相机 flash = 工作底座；卡上 `G95LDR.BIN` = 插件；
- 拔卡正常开机已验证；
- 下一步：带日志的 LUT 插件（卡上替换，不刷机）。
