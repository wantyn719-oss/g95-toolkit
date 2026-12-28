# G95 机内菜单可行性评估（2026-12-10）

> 问题：NOVA（GX80/G85）有完整独立菜单 + 胶片架；G95 要做“机内开关/强度/选胶片”，
> 最小能做到什么？完整 NOVA 式 App 要多少代价？
>
> 结论：**先做“最小机内开关/强度”（UI/按键钩子 + RAM flag + LUT stub 检查），
> 不做完整 NOVA App。** 当前 G95 的 loader 窗口只有 128 KB 给插件，
> NOVA 的 App 约 360 KB + 32 KB 栈 + 自己的渲染/屏幕接管；不换 loader/内存/显示
> 架构放不下，风险也不成比例。

---

## 1. NOVA 的菜单是什么（源码事实）

| 项 | NOVA（GX80/G85） | 依据 |
|---|---|---|
| 形态 | **独立 App/任务**，不是改原厂菜单 | `DEVELOPERS.md` §5.1/§5.3；`docs/DESIGN.md` |
| 启动 | 开机挂卡加载 payload，创建自己的任务（priority 150，32 KiB 栈），等 UI 就绪再装运行时钩子 | `src/fw.c` `nova_task()`；`DEVELOPERS.md` §5.1 |
| 菜单 | 自己的渲染器 + 字体/图标 + 96 个胶片架 + 设置页；菜单打开时**接管屏幕**（display ownership） | `src/menu.c`、`src/ui.c`、`src/disp.c`；`docs/DESIGN.md` |
| 输入 | 按键扫描钩子、UI 消息循环钩子、触摸钩子（task 14）、Fn 执行器钩子 | `loader-v3-plan.md` §2.2（GX80 地址） |
| 功能 | 实时 LUT/胶片/强度/输入基准/胶片 WB…… | `src/feat.c`、`src/lutc.c` |

**这些 GX80 地址/结构不能照搬到 G95**：`0x1651DA`（按键扫描）、
`0x966D08`（UI present）、`0xE6842`（图像 push）、`0x182408`（触摸 task 14）、
`0xA355C`（UI 消息循环）、`0x217E3A`（Fn 执行器）都是 GX80 的；
G95 对应地址目前 **TBD**。

---

## 2. G95 的硬约束（本项目实测）

### 2.1 内存/窗口

| 项 | 值 | 依据 |
|---|---|---|
| loader 窗口 | 文件 `0x940000..0x970000` = 物理 `0x847C0000..0x847F0000`（192 KB） | `loader-v3-plan.md` §3.1 |
| 插件加载地址 | `0x847D0000` | `g95_addr.py` `PLUGIN_LOAD_RT` |
| 插件可用窗口 | `0x847D0000..0x847F0000` = **128 KB** | 同上；`POSTBOOT_RT_BASE=0x847F0000` |
| postboot1/UI | `0x847F0000`，0x440000 | `loader-v3-plan.md` §3.1 |
| UI 任务栈 | stack_top `0x06C25FF0`，约 **24–26 KB** | `AGENTS.md` §3.1 |
| 当前选择器插件 | 1,536 B | `archive/experiments/lut_selector/G95LDR.BIN` |

**NOVA App ~360 KB**（`docs/DESIGN.md`：“NOVA.BIN: 264,828 → 360,352 B”），
再加 32 KB 任务栈、字体/图标/胶片架资产；**128 KB 窗口放不下**。
把它放进去会覆盖 postboot1/UI（`0x847F0000`）或需要换 loader/内存布局。
当前 loader 也**不创建任务**：bridge 在 UI 任务上下文里调用插件，插件返回后
尾跳 UI callee；没有自己的任务/栈/事件循环。

### 2.2 输入/显示

- **正常模式按键路径尚未找到**。postboot1 UI 事件循环处理的是
  `0x6D10x` 图像/样式参数事件（handler 处理 4×140 B 样式记录），
  **不是按键**；服务模式 `0x040F9060` 的消息循环也不是正常模式路径
  （`loader-v3-plan.md` §7；`incident_2026-12-10_engine_from_keyloop_hang.json`）。
- `0x841F3850` 是 **UI 事件 getter**：r0=0x79 是 UI 事件队列 ID
  （不是按键码），r1=&事件指针；事件结构 0x14 字节，类型码在 +8
  （`0x6D101..0x6D108`）；postboot1 `0x47F9C5C` 按类型分派到
  `0x48032A0` 等 handler。**这些事件是参数更新，不是按键**
  （`g95-ui-key-path.md` §3.1）。
- `0x847F0034`（原字节 `05 99 14 22`）是**参数事件钩子**，不是按键钩子；
  不能用来做按键 toggle。最小开关必须先找到 **key scan** 路径
  （键矩阵/GPIO/子 MCU 消息/PSM 动作表）。
- 显示：NOVA 的 `disp.c` 屏幕接管（GX80 的 buffer swap 地址）不适用于 G95；
  G95 的 UI/OSD present/display ownership **TBD**。最小开关可以**不画 UI**，
  只让实时取景颜色变化；要弹一个 “LUT ON/OFF” 提示才需要 OSD 钩子。
- 触摸：G95 有触摸屏（在线规格：3.0" 触摸屏；与 GX80 同尺寸级别），但
  G95 的触摸事件路径 **TBD**；GX80 的 task 14 触摸钩子不能照搬。

### 2.3 原厂菜单/rootfs

- G95 的菜单是 XML/PSM 驱动：`/etc/menuxml/MC381_allmenu.xml`（rootfs1，
  squashfs LZO）。改菜单要重打包 rootfs1 + 刷机；rootfs1 坏 → 相机黑屏，
  只能靠官方救砖包（`rootfs-patch-feasibility.md`）。
- 这条路**不是 SD-only**，与“刷一次底座 + 纯 SD 插件”的目标冲突；本评估
  只作为备选，不推荐。

---

## 3. 方案对比

### A. 最小机内开关/强度（前提：先找到 key scan）

**做什么**

1. **找到正常模式 key scan**（键矩阵/GPIO/子 MCU 消息/PSM 动作表）。
   这是当前唯一硬缺口；postboot1 `0x847F0034` 是参数事件钩子，不能用。
2. 在 key scan 路径上装极小钩子，匹配“Playback/选定键”，翻 RAM flag；
   只翻 flag，不调 FS/UI。
3. LUT stub（site1）每次 commit 读这个 flag：
   - `lut_on=0` → 不写 LUT（原厂）；
   - `lut_on=1` + strength → 按 NOVA 的 `lut9_strength` 预混表写 bank3。
4. 可选：后续在 OSD present 钩子上画一个 1 行提示；第一版可以**不画 UI**，
   看实时取景颜色变化即可。

**范围/风险/工作量**

| 项 | 评估 |
|---|---|
| 范围 | key scan 钩子（待定位）+ RAM flag + stub 检查；不碰 UI 参数循环/FS/渲染 |
| 风险 | 🟡 中：key scan 可能在热路径；只翻 flag、不调 FS/UI，可控；不刷 flash，拔电池可回原厂 |
| 工作量（粗略） | 3–5 周（含 key scan 定位、钩子、sim、1–2 次实机）；若键矩阵/子 MCU 比预期深，+1–2 周 |
| 主要未知 | key scan 函数/队列/消息类型；键矩阵/GPIO/子 MCU 协议；按下/释放/重复事件；`0x6D10x` 已确认不是按键 |

### B. 小菜单（2–3 行：开关/胶片/强度）

**做什么**：自己画一个小 overlay（3 行），按键/触摸导航；需要
display ownership/OSD present 钩子、字体/绘制、输入路由；可能还要一个
小任务/事件循环（当前 loader 不创建任务）。

| 项 | 评估 |
|---|---|
| 范围 | 绘制/屏幕接管 + 输入 + 菜单状态 + 资产；比 A 大一个量级 |
| 风险 | 🟠 高：屏幕接管/OSD present 钩子未映射；画错/时序错会花屏/卡 UI；UI 任务栈 24–26 KB，可能不够 |
| 工作量（粗略） | 2–3 个月（含 display/UI RE、实现、sim、多次实机） |
| 主要未知 | G95 的 OSD present/buffer swap、字体/绘制 API、触摸/按键事件路由 |

### C. 完整 NOVA 式 App（胶片架/设置/多语言/HUD…）

**做什么**：移植 NOVA 的独立任务、渲染器、字体/图标、96 胶片架、
display ownership、按键/触摸/Fn 钩子、设置/autosave、safe start。

| 项 | 评估 |
|---|---|
| 范围 | 整个 NOVA 菜单/资产/任务架构；不是“加一个页面” |
| 风险 | 🔴 很高：360 KB App 放不进 128 KB 插件窗口；需要换 loader/内存布局/任务/显示架构；UI/显示/任务路径未映射；有卡死/黑屏风险 |
| 工作量（粗略） | 6 个月+，且需要先做新的 loader/内存/显示可行性项目；不建议在当前底座上直接做 |
| 主要未知 | 任务创建/栈、display ownership、触摸、G95 UI/OSD 架构；GX80 地址不可用 |

### D. 原厂菜单/rootfs 补丁

**做什么**：改 `MC381_allmenu.xml`/rootfs1，加 LUT/强度菜单项；重打包
squashfs + 刷 rootfs。

| 项 | 评估 |
|---|---|
| 范围 | rootfs1 squashfs 重打包 + XML/OSD 文案 + 刷机 |
| 风险 | 🔴 高：rootfs1 坏 → 相机不启动/黑屏，只能官方救砖；违背 SD-only 目标 |
| 工作量（粗略） | 2–4 周 + 刷机风险；不推荐 |
| 主要未知 | squashfs 写入器、OSD 文案、菜单项与 SD 插件的通信 |

---

## 4. 推荐路线

1. **先做 flags 7 vs 5 的单变量实机**（同一张 Velvia 50 表）——这是“效果不一致”
   的根因候选；等用户同意再做，不在菜单阶段混变量。
2. **A：最小机内开关/强度**——先静态找正常模式 **key scan**（键矩阵/GPIO/
   子 MCU 消息/PSM 动作表）；postboot1 `0x847F0034` 是参数事件钩子，不能用。
   找到 key scan 后再装钩子 + RAM flag + LUT stub；不画 UI、不建任务、
   不接管屏幕。
3. 如果 A 的体验不够，再评估 **B：小菜单**；需要先补 G95 的 display/OSD/输入 RE。
4. **C 完整 NOVA App 不在当前架构内**：除非另立“新 loader/内存/显示”项目。
5. **D rootfs 菜单**只作为刷机备选，不作为 SD-only 主线。

**一句话**：G95 的 LUT/强度离线链路已通，但“机内按键开关”还缺 **key scan**；
完整 App 的瓶颈仍是 128 KB 插件窗口和未映射的 display/UI/输入路径，不是代码量。

---

## 5. 明确未确认（不猜）

- **正常模式 key scan 尚未找到**（键矩阵/GPIO/子 MCU 消息/PSM 动作表）；
  `0x6D101..0x6D108` 已确认是 4×140 B 样式参数事件，不是按键；
  `0x847F0034` 是参数事件钩子，不是按键钩子（见 `g95-ui-key-path.md`）；
- G95 的 Fn 执行器、触摸事件路径；
- G95 的 OSD present/display ownership（屏幕接管）；
- 从 UI 任务上下文创建新任务/栈的可行性与内存；
- style 表 RAM `0x06318FE4` 初始化/Standard 矩阵精确数据（见
  `g95-standard-wb-fields.md`）。

这些都需要 G95 自己的静态/只读证据；GX80 的地址只当结构线索。

---

## 6. 依据

- NOVA：`third_party/repos/nova/developer/DEVELOPERS.md` §5.1/§5.3/§5.5；
  `docs/DESIGN.md`；`src/fw.c`；`src/menu.c`；`src/disp.c`。
- G95：`AGENTS.md` §3.1；`research/map/loader-v3-plan.md` §2.2/§3.1/§4；
  `rootfs-patch-feasibility.md`；`g95-image-engine-lut.md`；
  `g95-standard-wb-fields.md`；`g95-ui-key-path.md`；`still-jpeg-pipeline.md`；
  `incident_2026-12-10_engine_from_keyloop_hang.json`。
- 在线规格（只用于硬件事实）：Camera Decision G95 vs G85（20.3MP/Venus Engine
  vs 16.0MP；G95 触摸屏）；Wikipedia G85（16.0MP）。
