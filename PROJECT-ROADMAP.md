# G95 项目执行路线（强制顺序）

> 制定日期：2026-12-11。
> 本文件是**执行顺序的唯一来源**；`AGENTS.md` 只放指针。
> 任何顺序调整必须：① 改本文件；② 写明理由；③ 用户确认。否则按原顺序执行。

---

## 0. 规矩

1. **不许跳阶段。** 上一阶段的“出口条件”没满足，不准进入下一阶段。
2. **先查前人。** 每个功能/改动先读 `frxncyyy/nova`（G85）、`hoangphi01/novax9` 与 `angelevil-code/gx9-nova-menu`（GX9）、`LumiMod/Luminol`（S5）的实际源码；索引见 `research/map/prior-art-g85-nova.md`、`prior-art-gx9.md`、`prior-art-luminol-s5.md`。写 `prior-art:` 记录；没有记录不做。三库是**活文档**：新发现/负结果/状态变化要回写，阶段归档时检查是否过时。
3. **静态优先。** 地址、调用链、数据结构先用 `g95_addr.py` + capstone/字节扫描证明；静态能回答的不上机。
4. **审计是硬门。** 每个镜像必须过 `g95_addr_audit.py`；FAIL 不写卡、不刷机。
5. **仿真不过不实机。** Unicorn/全链路仿真 PASS 才允许安排实机。
6. **刷机五件套。** 用户明确授权 + 满电 + 官方救砖包 + 已写卡的救回方案 + 单变量；缺一不刷。
7. **失败必须复盘。** 每次实机后写 success/incident JSON；失败必须写根因、修复、回归检查；不写不继续。
8. **一次只验一个变量。** 能一次带回的观测可以合并，但风险不能合并。
9. **不许临时改方向。** 想换路线，先更新本文件并说明理由；用户确认前按原路线。
10. **入口优先于功能。** P1（控制层入口）完成前，禁止做配置文件版、禁止再试 key-scan 抑制、禁止堆功能插件。
11. **新发现即时存档、阶段完成必须归档。** 每个新发现先写证据 JSON/MD
    （方法、范围、数据、SHA），再继续；每个阶段/子阶段完成时，写
    `research/stages/<stage>_<date>.md`，汇总发现、证据、经验/教训、
    回归检查、下一步。没有阶段归档不得进入下一阶段。
12. **实机前固件对应预检（2026-12-12）。** 每次上机前必须交
    `research/preflight/<plugin>_<date>.json`：
    - 每个 hook 站点：原始字节、目标地址、Thumb/ARM 模式、prologue/
      continuation、调用上下文；
    - 每个固件函数调用：入口字节、ABI、前置条件（EGL 上下文/显示状态/
      任务）、调用时序；
    - 首帧/前 N 帧：仿真断言“先放行、后冻结”；禁止显示/GPU 未就绪时
      wait/swap；
    - 仿真里用 `bx lr` 替代固件函数**不算验证**；
    - 任一条没有固件证据 = 不得上机；违反 = 该版本作废。
    用户明确要求：“不能犯那种低级错误，测试前代码要跟固件信息对得上。”

---

## 1. 阶段总览

| 阶段 | 目标 | 状态 |
|---|---|---|
| **P0** | 现状冻结与安全基线 | ✅ 完成 |
| **P1** | 控制层入口：原厂菜单里出现 `G95`，用原厂按键进入 | ⏳ 当前 |
| **P2** | 第一个功能：LUT 开关 + look 选择 | 未开始 |
| **P3** | 插件管理器：`G95_DK.BIN` + `MODS/LIST.TXT` + `.g95p` | 未开始 |
| **P4** | G85 功能移植（按优先级逐项） | 未开始 |
| **P5** | 发布/收尾（中文、备份、安装器、救砖文档） | 未开始 |

---

## 2. P0 — 现状冻结与安全基线（已完成）

- 当前 flash：`68eb2f0a…`（底座，已实机验证）。
- 当前卡：no-op 安全插件 `1e84ff29…`（64 B，入口 `bx lr`）。
- 相机：原厂行为，可正常拍照/回放。
- 出口条件：相机正常、卡上没有实验插件、救砖包在电脑上。

---

## 3. P1 — 控制层入口（当前，最高优先）

**目标**：让用户能可靠地打开一个 G95 功能菜单。**两种方案都接受，P1.2 静态评估后二选一**：

- **方案 A：原厂菜单入口**（Luminol 式）：在“设置”下加一个 `G95` 子菜单，用原厂 MENU 键/方向键进入；不抢按键。
- **方案 B：按键弹出独立菜单**（NOVA 式）：用一个安全按键/长按打开我们自己的菜单；不改原厂菜单。

**选择标准**（P1.2 结束时决定，按顺序）：

0. **能不能在 G95 上实现**：只有一条能实现，就用那条，不纠结。
   两条都能实现，就用**实际使用更顺手**的那条：按键次数少、菜单清楚、不误触原厂菜单、不死机、用相机现有方向键/拨盘/SET/返回就能操作。
1. 安全：不钩 key-scan 内部、不改 `ks`、不引发死机。
2. 可实现：动作/渲染路径有静态证据，不是猜。
3. 可维护：以后加功能是否还要反复刷机。
4. 工作量/风险：rootfs 重打包 vs 自绘菜单，哪个更小。

**注意**：技术工作量不是第一标准。两条都能实现时，**好用优先**；A 的“少写菜单代码”不能压过 B 的“按一下就用”。初步先评 A 只是因为它的路径更短，不代表已经选定。

### P1.1 前人方案（prior-art，两条都读）✅ 2026-12-11

产出：`research/map/g95-control-entry-prior-art.md`（Luminol / GX9 / G95 对照）。

- 读 Luminol：`[30] rootfs1` 菜单入口怎么加、动作怎么接到 core、`LIST.TXT`/插件怎么组织。
- 读 NOVA：`tramp.S key_tramp` + `fw.c key_after`（长按/隐藏/短按补发）+ `menu.c`/`disp.c`（自绘菜单）。
- 读 G95：`MC381_allmenu.xml` 的 `submenu`/`select`/`setsetting`/`title` 结构；正常 key-scan 只读钩子 `0x83F78EF6`；显示/OSD 函数族。
- 产出：`prior-art:` 记录，A/B 两栏对照。

### P1.2 双路线可行性（先证明，再投入）✅ 2026-12-11

产出：`research/map/g95-control-entry-feasibility.md`。结论：**A 线在已解 RTOS 组件里没有可钩的菜单动作调用点，暂不可行；B 线有 GX9 同代实机蓝图，选 B。**

**A 线（原厂菜单）**：

- 静态追踪 `cmd_mode="setsetting"` + `cmd_type`/`cmd_value` 从 UI 解析到 RTOS 的完整调用链/IPC。
- 找到可安全挂钩的 RTOS 侧入口（不在 key scan 内）。
- 出口：具体调用链 + 钩子地址；若不可达，写负结果，转 B。
- **2026-12-12 新线索（Luminol S5，不改变当前 B 线）**：Luminol 不在原厂
  菜单里“加子菜单”，而是 hook 已有“在线使用手册”调用点
  `0x0685942A` + 字符串 lookup `0x073636F2/0x073636AC`（str_id `0x084A`），
  把文字改成 “Luminol”，选中后开自己的面板；拔卡自动还原。G95 若也能
  找到“某个原厂菜单项 → 调用”或“菜单字符串 lookup”，A 线可用这种
  “劫持已有项”方式重开，不需要改菜单 XML。当前 G95 侧尚未找到；
  详见 `research/map/prior-art-luminol-s5.md` §4。

**B 线（按键菜单）**：

- 找一个“按了不会触发原厂阻塞菜单”的键/长按/组合（DISP、Fn1、AF/AE LOCK 等），只用只读 key-scan 钩子检测，不改 `ks`。
- 证明能画出一个最小菜单（文本/列表）并读到按键：复用相机 OSD/显示函数，或最小 framebuffer 方案。
- 出口：具体按键 + 绘制路径 + 钩子地址；若画不出来，写负结果，转 A。

**P1.2 总出口**：A/B 对比表 + 选定一条 + 用户确认。未选定前不进入 P1.3。

### P1.3 最小入口（主路线 B）

**P1.2 结论**：A 线暂不可行（菜单动作不在已解 RTOS 组件）；B 线有 GX9 同代实机蓝图，选 B。
详见 `research/map/g95-control-entry-feasibility.md`。

**B 线步骤（按顺序）：**

1. **静态确认显示 hook 点** ✅ 2026-12-11：`0x848F1AD0` 是 4 字节 `push.w`，
   必须用 **`b.w`**（函数入口，`bl` 会覆盖调用者 LR）；trampoline 保存 LR、
   重放 prologue 后跳回 `0x848F1AD4`。产出 `research/map/g95-display-hook-static.md`。
   下一步确认 OSD/GFX plane（`0x84048CFA`/`0x84048FCC`）的 out/layer/format/buffer。
2. **静态确认按键消费点** ✅ 2026-12-11：只读 key-scan `0x83F78EF6` 检测；
   按键链 `0x042D114E → 0x042D11C8 → ring 0x04332762`；ring writer 有 106 个
   调用点，不能全局钩；候选是 **只钩按键调用点 `0x042D11C8`**（UI 上下文、不碰 `ks`）。
   产出 `research/map/g95-key-consume-static.md`。未证明它覆盖原厂菜单/方向键穿透；
   需 Unicorn + 只读实机探针。
3. **键位映射** ✅ 2026-12-11：KSN3 只读探针实测
   **MENU=`0x10`、DISP.=`0x40`、AF/AE LOCK=`0x400`**（word0/word1）。
   证据 `research/evidence/keyscan_disp_bit_hw_2026-12-11.json`、
   `research/evidence/keyscan_afae_bit_hw_2026-12-11.json`、`research/map/g95-key-bits.md`。
   **触发键尚未最终定**：DISP 会切显示、AF/AE 会锁曝光，不能接受。
4. **B3b 无副作用触发键** ✅ 2026-12-12：
   - 删除/垃圾桶键 **实测否决**：拍摄模式下打开 Photo Style/色调
     （Std / V-Log L）界面；KSN5 日志 `8be11821…`。
   - **Playback 已选**：`ks` word3 = `0x20`（KSN5 日志 `5f18f610…`）；
     原厂只切到回放，不改拍摄设置。
   - 触发手势：**短按 Playback = 正常回放；按住 0.6–1 秒 = 打开我们的菜单**。
     第一次 Playback 用于加载插件；加载后等按键松开再 arm 长按检测。
   - DISP/AF-AE 不作为日常触发。
4. **最小菜单**：一屏文本列表（`LUT ON/OFF`、`Look 1..24`），复用相机 OSD 字体；
   先画静态画面，验证“能显示、能翻页、能退出”，不接 LUT。
5. **离线/仿真 → SD 插件实机**：审计 PASS 后作为 `G95LDR.BIN` 插件上机；
   一次只验“按键 → 菜单出现 → 退出”，不接 LUT、不改 flash。
6. **通过后再接 LUT 执行层**（P2）。

**A 线（后备，暂不投入）**：需要 Linux/rootfs/APU 侧逆向，找到菜单动作调用点后再评估；
不再用 program 级 MENU 候选硬撞。

### P1.4 授权实机验证入口

- 用户明确授权后才刷/上机；A 线刷底座 v2，B 线可先用现有底座 + SD 插件。
- 验证：按键/菜单入口可见、可进出、不死机、原厂功能正常。
- 出口：入口实机可用，写 success JSON；P1 总出口。

**P1 禁止事项**：不钩 key-scan 内部、不改 `ks`、不做配置文件版、不做 LUT 表/24 look、不做视频功能。

---

## 4. P2 — 第一个功能：LUT 开关 + look 选择

**前提**：P1 入口实机可用。

1. **P2.1 菜单条目设计**：在我们自己的菜单里加 `LUT 开/关` 和 `Look 1–24`（B 线；不再改原厂 XML）。
2. **P2.2 动作接线**：把菜单动作接到已验证的 LUT 执行层（live `0x41DC506` BL + still `0x41DC99E` b.w；24 张内嵌表）。
3. **P2.3 构建/审计/仿真**：B 线只换 SD 插件，不需要新的底座镜像。
4. **P2.4 实机验证**：切换 ON/OFF、选 look，确认实时画面和保存 JPEG 都变。
5. **出口条件**：机内菜单能选 look，live + JPEG 都生效，无死机/卡错误。

---

## 5. P3 — 插件管理器（Luminol 架构）

**前提**：P2 的 LUT 功能实机可用。

1. **P3.1 插件格式**：`G95_DK.BIN` + `MODS/LIST.TXT` + `.g95p`；白名单、顺序、`#` 停用。
2. **P3.2 常驻 core**：加载/卸载、hook 链、KV 持久化、失败回滚、连续 2 次异常重启进入安全模式（回原厂）。
3. **P3.3 菜单入口改造**：`G95` 入口打开 core 的插件列表/功能页，而不是写死的条目。
4. **P3.4 审计/仿真/救砖 + 授权刷机**。
5. **出口条件**：加功能只换 SD 插件，不再刷机；拔卡回原厂。

---

## 6. P4 — G85 功能移植（按优先级）

**前提**：P3 插件管理器可用。

1. **P4.1 胶片 look 库**：24 个富士 look（表已具备），接入菜单。
2. **P4.2 调色参数**：LUT Strength、base rec、WB shift、grain。
3. **P4.3 视频**：只做 G95 硬件可能支持的（MOV 4K 100Mbps、隐藏 Cinelike D/V 等）；**10-bit / 6K / Open Gate 不做**（硬件上限）。
4. **P4.4 其他 G85 功能**：按 `FEATURE-CATALOG.md` / `g95-vs-nova-feasibility.md` 逐项评估。
5. **每个功能固定流程**：prior-art → 静态模型 → 构建/审计/仿真 → 单变量实机 → 归档 JSON。

---

## 7. P5 — 发布/收尾

- 中文菜单、设置备份、日志、安装器、救砖文档、回归测试。
- 出口条件：可重复安装/卸载；拔卡 100% 回原厂行为；发布包 SHA 固定。

---

## 8. 当前定位

- **P1.1 完成**：`research/map/g95-control-entry-prior-art.md`。
- **P1.2 完成**：`research/map/g95-control-entry-feasibility.md`；结论 A 暂不可行、**B 为主路线**。
- **P1.3-B4a 完成（2026-12-12，实机 PASS）**：回放模式菜单状态机
  `archive/experiments/menu_playback/G95LDR.BIN` SHA `b748ec5b…`；
  日志 `A:\G95MENU.BIN` SHA `fc2bf72c…`：`open=1, close=1, sel=2, steps=2`。
  - 放弃“Playback 长按/吞键”和“拨盘选择”：
    - ring 点 `0x841511C8` 是有效负结果（`key_drop_ring_negative_2026-12-12.json`）；
    - 拨盘不在 key-scan 快照里；`0x04270FCC` 的 `strh` 是字面量池误码，
      实机 `dial_pos=dial_neg=0`（`dial_ks_offset_negative_2026-12-12.json`）。
  - **交互**：回放模式 = 菜单环境；第一下 **AF/AE** 打开，之后每下循环
    `sel 0→1→2→0`；**Playback 退出回放**即关闭；不吞键、不改拍摄设置。
  - 证据：`research/evidence/menu_playback_cycling_hw_2026-12-12.json`；
    阶段归档：`research/stages/P1_3_B4a_2026-12-12.md`。
- **P1.3-B4b 完成（2026-12-12，实机 PASS）**：回放里 AF/AE 打开菜单，
  屏幕出现深色方框+白边+三行色块，选中行白色；再按 AF/AE 高亮移动；
  Playback 关闭。插件 `archive/experiments/menu_draw/G95LDR.BIN` SHA `9d39fec5…`。
  屏幕记录：`S=0x07F9F760`、`1024×768`、`stride=4096`、`32 bpp`、
  `bufA=0x19D5C800`、`bufB=0x19A5C800`。G95 funnel `0x848DE41E` 与
  GX9 `0x0480A442` 同签名；冻结 swap + 双缓冲绘制成立。
  证据 `research/evidence/menu_draw_hw_2026-12-12.json`、
  `research/stages/P1_3_B4b_2026-12-12.md`。
- **P2 第一版完成（2026-12-12，实机 PASS）**：菜单文字
  `LUT OFF`/`VELVIA 50`/`ACROS`，AF/AE 高亮移动；Velvia live+JPEG
  生效（R/G 1.319→1.542）。插件 `archive/experiments/menu_draw/G95LDR.BIN`
  SHA `a59342ca…`；日志 `76075164…`：`lutinst=1`、表指针 Velvia。
  证据 `research/evidence/menu_text_lut_hw_2026-12-12.json`、
  `research/stages/P2_2026-12-12.md`。
- **2026-12-14 路线修正（用户确认）**：
  - 放弃“按 MENU 打开原厂菜单垫背、覆盖层盖住盲操”的临时方案（`355088b3` / `2666b35e`），
    原因：原厂菜单在底层仍同步接收方向键/SET，无法按 SET、右键漏键、退出残留，
    架构上不可能演进为可用的 G85/NOVA 式设置菜单。
  - 改为复刻 **GX9 `MUTEKEY=2` / NOVA `key_after` 上游选择性位过滤架构**：
    在 key task (`0x04270C02`) 内构建/对比/发布（`0x0426FCE4` → `0x0426FAB8` → `0x0426FA7A`）
    的上游节点做极简、零拷贝、关中断的导航键位清零（先调原函数、不碰快门/电源/拨盘、
    不写日志环、补 `wait_release`），使原厂回放/UI 层完全收不到导航键，
    同时保持菜单内上下左右/SET/返回全部干净可用。
  - 理由：12-11 半按死机根因是 key-scan 内前置 `0x54` 字节拷贝与写环缓冲，并非上游位过滤本身不可行；
    下游 ARM 消费点（`0x042D11C8` / `0x842DAF82`）已被实机证伪，上游选择性过滤是唯一正途。
  - 影响门禁：必须完整静态反汇编 `0x04270C02` 整条链 + `g95_addr_lint` + `g95_addr_audit` +
    Unicorn 仿真 + 固件对应 preflight 全 PASS 后方可上机；继续遵守规则 13（新建脚本+快照）。
- **下一步**：静态反汇编 `0x04270C02` 定位 G95 版 `MUTEKEY=2` 精确钩点 →
  构建/审计/仿真/预检“干净吞键 + d-pad/SET 菜单 + LUT”→ 单变量实机验证 →
  再扩展 24 look 滚动与 NOVA 式多页设置菜单、Strength/WB/grain/持久化、P3 插件管理器。
- **不做**：配置文件版、key-scan 抑制、LUT 24 表、视频功能。
- A 线（原厂菜单）保留为后备，需 Linux/APU 侧新证据才重启。

---

## 9. 变更控制

- 任何阶段/顺序调整：先改本文件，写“为什么改、影响哪些门禁”，再让用户确认。
- 用户确认前，按原顺序执行；不得用“先试试看”绕过。
