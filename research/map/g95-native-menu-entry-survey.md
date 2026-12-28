# G95 原生菜单入口「同类可钩位置」静态调查（2026-12-12）

> 只读调查；不碰相机、SD 卡、刷机。目的：为路线 A（原厂菜单里加入口，
> Luminol S5 式）在 G95 已解组件里找**同类可钩位置**：菜单字符串 lookup、
> 菜单项选中 → 可钩函数、XML 条目 ID ↔ 固件对应。
>
> 门禁：`python g95-tools/g95_addr.py` → `g95_addr self-test PASS`（2026-12-12）。
> 所有 link→runtime 均由 `g95_addr.py --resolve` 生成，未手算。

## 0. prior-art 记录（铁律 0）

| 项 | Luminol / S5 | G95 本次调查 |
|---|---|---|
| 入口做法 | 不改 XML/不加项：hook 「在线使用手册」调用点 `0x0685942A`，再 hook 字符串 lookup `0x073636F2`/`0x073636AC`，`str_id==0x084A` 时返回 "Luminol" | 找同类：菜单项选中调用点、`str_id → 字符串` lookup |
| 菜单文本来源 | 原厂 UI 自带 str_id 表（数值 ID） | 屏幕菜单文本在 `19_osdover`（UTF-16 池），**无任何已解组件按地址引用它**（见 §3） |
| 菜单动作 | 一个 `bl` + 一个 `str_id` 比较即可劫持 | 菜单是 UI 状态机（mode `0x10C3/0x10C4/0x10ED`），未见逐项分发表 |
| NOVA/GX80 | 不改原厂菜单，自绘 | 与当前路线 B 一致 |

搜索词（NOVA 仓库）：`menu`、`menu_item`、`nativemenu`、`Q.MENU`、`MENUKEY`；
NOVA 没有"原厂菜单项改名/劫持"实现 → 该形态 **no prior art in NOVA**，
只有 Luminol/S5 一份样本。

---

## 1. 结论摘要

1. **没有找到 S5 式的「菜单项选中 → 一个可钩函数」调用点**，也没有找到
   `str_id/index → 字符串指针` 形态的 lookup 函数。G95 的屏幕菜单不是
   数据驱动的"项表 + 动作表"，而是 **UI 状态机 + 文本池**。
2. **屏幕菜单文本集中在 `19_osdover.bin`**（FDL 字体容器 + 8 种语言的
   UTF-16 文本池），其中确有 `Online Manual`（S5 劫持的那一项）的英文标签
   `@0x5071B8`，紧跟 `URL display` / `QR Code display`。但**没有任何已解
   组件以绝对地址引用这些标签**：6 个标签偏移里 5 个 u32 扫描 0 命中，
   1 个（`0x5305BC`）命中的是 program `0x6E5863` 处的浮点数据（巧合，
   不是指针）；只覆盖 `0x01E3xxxx..0x01E7xxxx` 的 `movt` 立即数在
   program/postboot1/postboot2/postboot5 里 0 命中。文本池的索引层
   （或加载基址）**未静态定位**。
3. 找到 3 个**真实存在、可钩**的候选，但都不是"加/改一个菜单项"：
   - **C1** UI 动作分发器 `0x0445A828`（96 个事件 TBB，`0x44`=开菜单）；
   - **C2** 菜单进入函数族 `0x04444978` / `0x044449C8` / `0x04444A06`
     （每个设置一个 UI mode，OSD 可见）；
   - **C3** postboot5 网络 `setsetting` 分派器 `0x053D3930`（按设置类型
     `3/4/0x54/0x55/0x5D..0x62/0x78..0x90/0x92..0xA6/0xA7..0xDA` 分 case）。
4. **判定**：路线 A 在现有可达代码范围内仍**没有可用的入口候选**；
   若要继续 A，必须先解决「osdover 文本池的加载基址/索引」和
   「菜单项动作」两件事，二者都需要新的证据来源（实机只读或 APU/Linux
   侧逆向），不是 128 KB 插件能直接做的。**不建议为 A 线改路线 B 的实现。**

---

## 2. 候选表

运行地址均来自 `g95_addr.py --resolve`（program：+0x7FE80000；
postboot/common：+0x80000000）。

| ID | 位置（link） | runtime | 原始字节 | 证据强度 | 可钩性 / 风险 |
|---|---|---|---|---|---|
| C1 | `0x0445A828` UI 动作分发器 | `0x842DA828`（plugin 侧 `0x842D_xxxx` 同一函数，`0x0445AF82`→`0x842DAF82` 与既有站点一致） | `f8b50246 55480c46 43f68661`；`tbb` @`0x0445A846`=`dfe802f0`，表 @`0x0445A84A`（96 B） | 反汇编 + TBB 表解码（ev `0x44` byte `b3` → `0x0445A9B0`，与 AGENTS 记录一致）；唯一 BL caller `0x0445AF82` | 可钩（已有 `ui_action_probe2` 先原函数后记录的安全先例）。**只到"事件"粒度，没有"菜单项"粒度**；钩它不能新增/改名菜单项 |
| C2a | `0x04444978` 开菜单（r0=tab 0/1/2） | `0x842C4978` | `10b50446 5c20dcf6` | 反汇编：`0x43211a2(0x5C)`、`0x43229aa(1)`、mode `0x10C3` via `0x42DE118`、`str r4,[0x05EC1C74]`、`0x4255990(0,1)`、`0x43E8B64(0xB1, 0x05EBB8FC)`、`0x42BF02A(0x13)`、tail `0x4244734`；BL callers `0x043D3FF4`（r0=1）、`0x0442C55A`（r0=0/2），另有 tail `b` from `0x0445AD6E`（事件链 ev`0x44`→`0x0445A9B0`→`0x0445AD6E`） | 可钩但**语义是"进入整个原厂菜单"**：钩它=替换/接管菜单，不是加一项；改动会影响 UI 状态机与后续按键路由，风险高于 C1 |
| C2b | `0x044449C8` 同类（mode `0x10C4`） | `0x842C49C8` | `10b50446 5c20` | 同上族；`0x442C54A` 调用（r0=0/2） | 同上 |
| C2c | `0x04444A06` 同类（mode `0x10ED`） | `0x842C4A06` | `70b50546 df48` | 反汇编：`0x4255990`、`0x4255C18`、tail `0x445A588` | 同上 |
| C3 | `0x053D3930` postboot5 `Netmw_wlv_setting_request` 处理器 | `0x853D3930`（postboot/common） | `2de9f04f 8fb08246` | 反汇编 + `adr` 自证：`0x053D3958` 的 `adr r0` 指向 `0x053D3CA0`（"Netmw_wlv_setting_request(Type=%d, set_flag=%d)-->"），同函数 `0x053D3990/3994/39FE` 指向 `Busy setsetting for Disconnect` / `Waiting Camset Reply` / `Reject setsetting for Busy`；唯一 BL caller `0x053C5154`，其上游是一长串 `ldr r0,[r4,#4]; bl <handler>; b 0x053C54C6` 的命令 case 链 | 可钩（RTOS 网络任务，非显示/非 key-scan 热路径）；但**只服务手机 App 的 `setsetting`**，没有任何证据表明相机屏幕菜单走它（program 侧没有 BL 到 `0x053D3930`）；异步 Busy/等待语义复杂 |
| C4 | `19_osdover.bin` 文本池（数据） | 不适用 | `T\0e\0r\0m\0s\0...` | 严格 UTF-16LE + NUL 终止匹配：`Online Manual`@`0x5071B8`、`URL display`/`QR Code display` 紧随；`Terms of use`@`0x4FB60E`、`Creative Control`@`0x4F0C14`、`Version Disp.`@`0x4ECF30`、`Self Shot`@`0x4FF0C6`；7 个 `FDL Font` 容器 @`0x0/0x19AC0/0xDCE10/0x123B74/0x12B4EC/0x228FD0/0x2A6110` | **不可钩**（纯数据）。可作为"改名"素材，但前提是找到索引/加载基址；改 NAND 资源不属于 SD 插件路线 |

C1 的事件链（本次重算，与 AGENTS 一致）：

```
0x0445A828  push...; tbb [pc,r2]        ; r0 = event id (0..0x5F)
0x0445A846  tbb  df e8 02 f0            ; table @0x0445A84A
ev 0x44 -> byte 0xb3 -> 0x0445A9B0: dd e1        (b 0x0445AD6E)
0x0445AD6E: bde8f840 0020 e9f700be      ; pop; movs r0,#0; b.w 0x04444978
```

C3 的设置类型 switch（`ldr r0,[r4,#4]` 后比较 `[sl+0x38]`）：
`0x03`、`0x04`、`0x54`、`0x55`、`0x5D..0x62`、`0x78..0x90`、`0x91`、
`0x92..0xA5`（`tbh`）、`0xA6`、`0xA7..0xDA`。这**是**"设置项 → 动作"
分派器，但按网络命令类型分派，不按菜单项 ID 分派。

---

## 3. 方法与扫描范围（可复现）

### 3.1 字符串（字节优先）

- 范围：`firmware/decoded/` 全部 30 个文件（`00_loader1` … `37_focus_selec`）。
- 模式：ASCII（含 `b'X\x00'` 混排）与 **UTF-16LE 严格 NUL 终止**
  （`s.encode('utf-16le') + b'\x00\x00'`），避免前缀误命中
  （例：`Help` 会命中芬兰语 `Helposti`；严格匹配后 `Help` 在 osdover 为 0，
  英文 "Online Manual" 才是真命中）。
- 结果：`title_` / `menu_item_id` / `allmenu` / `menuxml` 只出现在
  `09_postboot5.bin`（`menu_item_id` 996 次）与 `32_rootfs1.bin`
  （`allmenu`/`menuxml` 各 1 次）；菜单标题文字只在 `19_osdover.bin`。

### 3.2 代码

- Thumb 与 ARM 双模式 capstone；线性 sweep + `skipdata=True` 收集
  `bl/blx` 目标（`bl` 立即数解析）；
- TBB 解码按 `PC = tbb 地址 + 4`（本次用 ev`0x44`→`0x0445A9B0`
  与 AGENTS 记录交叉验证通过）；
- `movw`（T3）与 `movt`（T1）立即数解码：扫 `0x01E00000..0x02400000`
  （osdover 假设窗口）与 `movt imm16 ∈ {0x01E3..0x01E7}`。

### 3.3 交叉引用（数据侧）

- 把标签的文件偏移当 **u32 LE** 在
  `03_program / 05_postboot1 / 06_postboot2 / 09_postboot5 /
  19_osdover / 20_osddata` 里搜（`0x4ECF30`、`0x4FB60E`、`0x4F0C14`、
  `0x4FF0C6`、`0x5071B8`、`0x5305BC`）→ 5 个 0 命中；
  `0x5305BC` 只在 program `0x6E5863` 命中 1 次，上下文是浮点表
  （`0x5A3F...`/`0x...3F` 序列），不是指针；
- `20_osddata` 里再试 `(block, offset)` / `(offset, block)` u16 对 → 0 命中；
- `19_osdover` 内搜自引用 u32（标签偏移）→ 0 命中（文本池无自索引表）。

### 3.4 postboot5 基址自证（重要）

`09_postboot5.bin` 的 link 基址取 `0x053B0000`（`postboot2-map.md` 表）。
本次独立验证：

- 指针自洽率：落在 `0x04000000..0x09000000` 的 dword 中，
  2171/4272（50.8%）回落到 `0x053B0000..0x05570000`；用 LOAD 头 `a4`
  (`0x05435F60`) 只有 48/4272 → 基址成立；
- `adr` 自证：`0x053D3958` 的 `adr r0,#0x344` 精确指向
  `0x053D3CA0` 的 `Netmw_wlv_setting_request` 字符串。

### 3.5 复现片段

```bash
python g95-tools/g95_addr.py
python g95-tools/g95_addr.py --resolve 0x0445A828 0x04444978 0x053D3930
# strings/xref 扫描见本文件 §3.1–§3.3 描述的模式（当时用内联脚本，未落盘）
```

---

## 4. 负结果（查过、没找到；写明范围，不写"不存在"）

1. **`menu_item_id_help` / `sp_embeded_help` / `title_help`**：
   在 `03_program`（`strings.json` 共 4,899 条：4,793 ASCII +
   106 UTF-16，已全枚举）、
   `05_postboot1`、`06_postboot2`、`09_postboot5` 的 ASCII 与 UTF-16
   两种编码下均 0 命中；只有 rootfs1 `MC381_allmenu.xml` 本身有。
   → 与 `g95-control-entry-prior-art.md` 旧结论一致，本次用严格编码扫描复核。
2. **程序侧没有菜单标签文字**：`Online Manual`、`Terms of use`、
   `Creative Control`、`Version Disp.`、`Q.MENU`（作为标签）在
   `03_program`/`05_postboot1` 均 0 命中；program 里唯一的 `KEY_Q_MENU`
   （`0x048F66BC`）是按键名字符串表项，不是菜单标签。
   `05_postboot1` 的 `Setup`（`0x175748`）是启动日志 `Setup OK!`。
3. **osdover 标签无绝对引用**：见 §3.3，u32 与 `(block,offset)` 全部 0 命中；
   `movt 0x01E3..0x01E7` 在 program/postboot1/postboot2/postboot5 0 命中。
   **限定条件**：`0x01E40000` 这个加载地址只在
   `g95-display-osd-static.md §5` 出现，仓库里**没有一手来源**；
   若真实基址不同，这项"无引用"结论需要按新窗口重扫。
4. **没有 `str_id` 形态的 lookup API**：program 字符串里没有
   `str_id/lookup/get_str/resource` 类符号；在 OSD/FDL 模块内检查了
   `0x0419B4F8`（`OSD_DATA data addr mismatch.` @`0x0419B6A0`、
   `FDL Font` @`0x0419B6C0`，`adr` 站点 `0x0419B506`/`0x0419B508`）与
   其 helper `0x0419B4AE`（size 上限 `0x20000`），以及 postboot1 的
   FDL 字库引擎（magic `.FDL/.fdl/.BDF/.bdf/.DIF/.dif/.TTF/.ttf/.OTF/
   .otf/.TTC/.ttc`、`FDL Font`、`DCW ICON`、`STARTFONT`、`SIZE `），
   均为"字体容器解析"形态，**未见按 ID 返回文本指针**的候选。
5. **postboot5 `menu_item_id_*` 无处理表**：996 次出现（893 个唯一值）
   全部位于内联 XML 模板串（例 `<item id="menu_item_id_liveviewsize_vga"
   enable="%s" />`）；按 u32 指针搜这些字符串偏移 → 0 命中，
   说明它们是"生成 XML 用的模板文本"，不是 (id → handler) 表。
6. **UI 分发器没有逐项表**：TBB 只有 96 个事件（`0x00..0x5F`），
   其中 `0x44`（开菜单）与若干相邻事件落到 `b` 桩；
   未发现"菜单项索引 → handler"的表或 `cmp #item_count` 循环。
   → 菜单内容是**代码定义**（每个 mode 一段函数），不是可 patch 的数据表。
7. **`0x6D10x` 不是按键/菜单项事件**（沿用既有实测：样式参数事件，
   `0x847F0034` handler 处理 4×140 B 样式记录）；本次未重复上机。

---

## 5. XML ↔ 固件对应（问题 3 的答案）

| 集合 | 数量 | 说明 |
|---|---|---|
| rootfs1 `MC381_allmenu.xml` 唯一 `menu_item_id_*` | 384 | 含 `menu_item_id_help` / `title_help` / `sp_embeded_help` |
| `09_postboot5.bin` 唯一 `menu_item_id_*` | 893 | 相机/App 菜单项 ID 的**超集**（含 6K/4K Photo、AF 模式等 XML 没有的项） |
| 交集 | 370 | 即 XML 的 96.4% |
| **仅 XML 有**（14） | `appset`、`appset_scnguide`、`connection_settings`、`drivemode_drvmod_off`、**`help`**、`jump_rec`、`liveview_settings`、`netname`、`playview_settings`、`scnguid_disp_smpl`、`self_shot`、`tch_ae`、`tch_shtr`、`tou` | 恰好是**手机 App 不需要**的项（连接/实时取景/触控/帮助/条款） |
| 仅 postboot5 有 | 523 | 相机侧扩展项 |

推论（证据强度：字节统计强，语义为推断）：

- postboot5 的 ID 集合是**网络/App 菜单**的 ID 超集；XML 是 App 菜单树。
- XML 独有的 14 项（含 `help`）**只存在于相机屏幕菜单**，其动作不在
  postboot5；而它们的**标签文字**只在 `19_osdover`（`Online Manual`
  @`0x5071B8`、`Terms of use` @`0x4FB60E`）。
- 因此"S5 式劫持 Help 项"在 G95 上需要的两半（标签、动作）分别在
  `osdover` 与**尚未定位的屏幕菜单代码**里，无法从 postboot5/XML 一侧拿到。

---

## 6. 与路线 B（回放 + AF/AE）的对比

| 维度 | 路线 B（现状） | C1 分发器 | C2 菜单进入族 | C3 postboot5 | C4 osdover 改名 |
|---|---|---|---|---|---|
| 是否"原厂菜单里多一项" | 否 | 否 | 否（是"替换整个菜单"） | 否（只影响 App） | 只有"改名"的一半 |
| 入口顺手程度 | 回放一次 + AF/AE | 同 B（事件层） | 与原厂 MENU 等效，但会顶掉原厂菜单 | 不适用 | 不适用 |
| 实机风险 | 已 PASS | 已被 `probe2` 证明可安全只读 | 高（改 UI 状态机/按键路由） | 中（网络任务异步） | 不适用（需改 NAND 资源） |
| 128 KB 插件可行性 | 是 | 是 | 是（但语义不对） | 是（但功能不对） | 否 |
| 是否更接近用户想要的"设置里加一项" | 部分（回放菜单） | 否 | **接近但会取代原厂菜单** | 否 | 是（若索引可解） |

结论：

1. **没有任何候选比"回放 + AF/AE"更顺手**。C2 虽然"像原厂菜单入口"，
   但它是"进入原厂菜单"的函数，钩它 = 我们把原厂菜单整个换掉，
   既失去原厂菜单，也要自己实现全部导航，收益为负。
2. C1 只是事件层，粒度不足以"选中某一项"。
3. C3 只服务手机 App，屏幕菜单不走它（program 无 `bl 0x053D3930`；
   唯一 caller 在 postboot5 的网络命令 case 链里）。
4. C4 是唯一真正的"原厂标签"资产，但缺索引/加载基址；即便解决，
   仍缺"动作"那一半，所以短期内不改变路线选择。

**建议**：维持路线 B；A 线的下一步只能是"新证据"级别的静态/只读工作
（证明 osdover 加载基址与文本索引；或找到屏幕菜单的项分派），
不要再用 program 级钩子硬撞。

---

## 7. 假设与遗留

- 假设 1：`09_postboot5` link 基址 `0x053B0000`（`postboot2-map.md`），
  本次用指针自洽率与 `adr` 自证复核（§3.4）。
- 假设 2：postboot5 运行地址按 `postboot_common_to_runtime`（+`0x80000000`），
  与 `g95_addr.py` 一致。
- 遗留 1：`19_osdover` 的加载基址与文本索引未定位（仓库内 `0x01E40000`
  无一手来源）。要闭环，需要：实机只读 dump 该区段 + 在 program 里按
  候选基址重扫 `movw/movt/adr`。
- 遗留 2：未证明屏幕菜单的"选中"路径（是否也产生 `0x6D10x` 之外的
  事件、是否有 `SET` 专用事件）。本轮没有新的上机数据，未做。
- 遗留 3：`psm.bin`（rootfs2，SHA `d8084b9c…`）未在本轮深挖；它读
  `MC381_allmenu.xml`、有 `PsmCmd_Setsetting`，仍是 A 线在 Linux 侧
  的唯一具体线索，但属于另一个工程（需 rootfs/APU 侧逆向）。
