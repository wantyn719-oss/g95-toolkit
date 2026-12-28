# 控制层入口 A/B 可行性（P1.2）

> 日期：2026-12-11。输入：`g95-control-entry-prior-art.md`、`g95-display-osd-static.md`、
> `g95-key-scan-found.md`、`g95-ui-key-path.md`。
> 只读静态结论；不碰相机、不刷机。

---

## 1. 两条路线

### A. 原厂菜单入口（Luminol 式）

**做法**：借一个现成的原厂菜单项（如“帮助/在线手册”），把它的动作调用点接到我们的 UI；
运行时 hook OSD 字符串查询，把菜单项改名为 `G95`。

**支持证据**：

- Luminol 已证明这个模式可行：`0x0685942A: bl 0x068A35A6` 换成自己的 trampoline，
  `0x073636F2`/`0x073636AC` 改字符串；不改 rootfs/NAND。
- G95 菜单 XML 确实是数据驱动的：`submenu`/`select`/`setsetting`/`title` 都有；
  “帮助”项 `menu_item_id_help` / `func_type="sp_embeded_help"` 存在。

**反对证据（关键）**：

- 在 `03_program`、`05_postboot1`、`06_postboot2`、`09_postboot5` 里
  **找不到** `menu_item_id_help` / `sp_embeded_help` / `title_help`；
  只有 rootfs1 的 XML 本身含这些字符串。
- `09_postboot5` 的 `menu_item_id_*` 是设置项 ID 表（996 条），不是 XML 菜单树；
  它的 `setsetting` 是网络消息，不是菜单动作。
- 之前 program 级 MENU 候选全部失败（`0x842DAF82` 事件 0x44、`0x042D114E`、
  `0x4444978` callers、`0x41C0C30`），与“菜单动作在 Linux/APU 侧”一致。
- 结论：**A 线在已解 RTOS 组件里没有可钩的调用点**。要继续 A，必须进入
  Linux/rootfs/APU 侧逆向，成本/不确定性高；不是当前 128 KB 插件能直接做的。

**判定**：**暂不可行（在现有可达代码范围内）**。保留为后备，等有新的 Linux/APU
静态证据再评估；不再用 program 级 MENU 候选硬撞。

---

### B. 按键/触发 + 自绘菜单（GX9/NOVA 式）

**做法**：用只读 key-scan 钩子检测一个“安全按键/组合键”，打开我们自己的全屏菜单；
显示走 G95 的 present/OSD plane，自己画列表；菜单打开时消费按键，退出时还原。

**支持证据**：

- GX9（同 IMX269 世代）已实机做到：卡载荷、hook EGL swap funnel `0x0480A442`、
  冻结/替换上屏、864×480 自绘菜单、8 键、`MUTEKEY`、值编辑/持久化；
  不写 flash，载荷 196–243 KB。
- G95 的对应物已定位到函数级：
  - UI present 包装 `0x048F1AD0`；`eglSwapBuffers` impl `0x049111AA`；
  - OSD/GFX plane：`SetOsdDisplaySource` PA `0x04048CFA`、
    `SetGfxDisplaySource` PA `0x04048FCC`；
  - visibility `0x041CFD62` / applier `0x041CFB8A`；
  - plane 描述符表 `0x07F9F920`；UI 状态 `0x07E67C84`；
  - 正常 key-scan 只读钩子 `0x83F78EF6`；MENU 位 `0x10`；
  - key 事件 ring writer `0x04332762`。
- 不需要原厂菜单项、不需要 rootfs 重打包、不需要在 key-scan 内改 `ks`。
- 用户接受“按键打开新菜单”；如果 A 不通，B 是唯一有同代实机蓝图的路线。

**风险/未知**：

1. **显示**：G95 surface 是 1024×768、YUV semiplanar，不能直接写 RGBA；
   必须用 OSD/GFX plane（`0x04048CFA`/`0x04048FCC`）或自己的 buffer，
   并在 present funnel 前后冻结/交还。需要静态确认 hook 点的寄存器/LR/缓存安全。
2. **按键消费**：菜单打开时要吞键，避免原厂动作穿透。候选是 hook ring writer
   `0x04332762` 或 UI 侧消费点；**绝不能**在 key-scan 内改 `ks`（会半按死机）。
   需要一个“只读检测 + UI 层消费”的方案，并用 Unicorn 验证。
3. **触发键**：MENU 会打开原厂菜单（除非能在 UI 层消费）；优先评估
   DISP+AF/AE LOCK 组合或长按 DISP/Fn1，要求原厂无阻塞动作。先用只读钩子确认
   `ks` 位，不写 `ks`。
4. **128 KB 窗口**：GX9 载荷 196–243 KB；G95 当前插件窗口 128 KB。
   最小菜单（一屏文本列表、复用相机 OSD 字体、不嵌字库）有机会压进 128 KB；
   若不够，再评估更大插件窗口/底座 v2。先做最小原型，不提前扩窗口。
5. **UI 绘制能力**：G95 是否有可用的 OSD 文本/矩形绘制 API，需要静态确认；
   如果没有，最小方案是往 OSD plane 写一个简单位图/色块列表，字体用相机 OSD。

**判定**：**当前唯一有同代实机 blueprint 的路线；建议作为 P1 主路线。**

---

## 2. A/B 对比

| 维度 | A：原厂菜单入口 | B：按键 + 自绘菜单 |
|---|---|---|
| 入口可靠性 | 高（原厂菜单项） | 中高（只读 key-scan 检测；需选安全键） |
| 动作可达性 | **低**：G95 菜单动作不在已解 RTOS 组件 | 高：自己的代码，自己处理 |
| 显示工作量 | 低（原厂菜单渲染） | 高（自绘/OSD plane） |
| 按键工作量 | 低（原厂按键） | 中（读键 + 吞键，不能碰 key-scan 内部） |
| rootfs 风险 | 若加 XML 项需重打包；借现成项则不需要 | 不需要 |
| 后续加功能 | 受 XML/菜单结构限制 | 自由（自己的菜单） |
| 同代实机证据 | 无（S5 架构不同） | **有**（GX9 已实机） |
| 当前判定 | 暂不可行（缺动作调用点） | **可行，需最小原型验证** |

---

## 3. 结论与下一步

**结论**：按“哪条能在 G95 上实现就用哪条”的规则，A 线在已解 RTOS 代码里没有
可钩的菜单动作调用点，暂不可行；B 线有 GX9 同代实机蓝图，且 G95 的显示/按键地址
已定位到函数级。**P1 主路线选 B。**

**B 的最小原型（P1.3-B）**，按顺序：

1. **静态确认显示 hook 点**
   - 读 `0x048F1AD0` / `0x049111AA` 的真实指令/序言，确认可安全替换（LR/寄存器/缓存）。
   - 确认 OSD/GFX plane 的调用方式：`0x04048CFA`/`0x04048FCC` 的描述符布局、
     buffer 地址/stride/format；先用只读静态，不写相机。
2. **静态确认按键消费点**
   - 只读 key-scan 钩子 `0x83F78EF6` 检测触发键；
   - 找 UI/发布层的消费点（候选 `0x04332762`），设计“菜单打开时吞键、关闭时还原”；
   - 用 Unicorn 模拟 MENU/半按/组合键，断言不碰 `ks` 内部。
3. **选触发键**
   - 先读 `ks` 位，找原厂无阻塞动作的组合（DISP+AF/AE LOCK 优先）；
   - 不做原厂菜单抑制；如果组合仍触发原厂动作，换键/长按。
4. **最小菜单**
   - 一屏文本列表（`LUT ON/OFF`、`Look 1..24`），复用相机 OSD 字体；
   - 先画静态画面，验证“能显示、能翻页、能退出”，不接 LUT。
5. **离线/仿真 → SD 插件实机**
   - Unicorn/静态审计 PASS 后，作为 `G95LDR.BIN` 插件上机；
   - 一次只验“按键 → 菜单出现 → 退出”，不接 LUT、不改 flash。
6. **通过后再接 LUT 执行层**（P2）。

**P1.2 出口**：本报告 + 用户确认 B 路线。确认后进入 P1.3-B 第 1 步（静态显示 hook）。
