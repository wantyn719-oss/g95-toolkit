# G95 正常模式 UI/按键路径（2026-12-10 静态）

> 目标：为最小机内开关/强度找可用的 UI 钩子。只读 G95 固件
> （`05_postboot1.bin`、`03_program.bin`），不照搬 GX80 地址。
>
> 结论（2026-12-10 二次修正）：UI 事件循环和钩子结构找到了，但
> **`0x6D101..0x6D108` 是图像/样式参数更新事件，不是按键回调**。
> 这些 handler 都在处理 4×140 B 的样式记录（复制/超时计数），
> 这条 UI 循环**不是按键路径**；`0x6D106` 不能当 Playback。
> 按键扫描路径仍未找到。

## 1. postboot1 UI 事件循环

UI 任务入口 `0x047F0025`（Thumb 0x47F0024）的主循环：

```
0x47F002C  r0 = 0x79
0x47F002E  r1 = sp + 0x14
0x47F0030  bl 0x41F3850        ; UI 事件 getter
0x47F0034  r1 = [sp + 0x14]    ; 事件指针
0x47F0036  r2 = 0x14
0x47F0038  r5 = r0
0x47F003A  r0 = sp
0x47F003C  blx memcpy          ; 事件 0x14 字节 -> 栈
0x47F0040  cmp r5,#0
0x47F0042  bne 0x47F002C       ; 还有事件就继续取
0x47F0044...                    ; 按 [sp+8] 的事件类型分派
```

- `0x41F3850` 的参数：**r0=0x79 是 UI 事件队列 ID（不是按键码）**；
  r1 指向一个事件指针槽；返回 r0=事件数；事件指针写入 `[r1]`。
- 事件结构 0x14 字节：+0/+4 指针，**+8 事件类型**，+0xC/+0x10 指针/payload。
- 类型码：`0x6D101..0x6D108`（8 类）。
- 分派器 `0x47F9C5C`：`r1 = [event+8] + 0xFFF92EFF`（= −0x6D101），
  结果 0..7；`tbb` 跳到：
  - `0x48032A0` / `0x4803B68` / `0x48033E6` / `0x480396A` /
    `0x4803B5E` / `0x48033DC`。
- 这些 handler 都是 4-unit 循环，**2026-12-10 二次修正：它们处理的是
  4×140 B 的图像/样式参数记录，不是按键状态**：
  - `0x48032A0` / `0x4803B68`：把 payload `+0xC/+0x10/+0x14/+0x18`
    指向的记录复制到 `global + 140*i` 的 4 条样式记录；
  - `0x48033DC`/`0x48033E6`：读 4 条记录的 `u16[+0xC]` 计数，比较/递增；
  - `0x480396A`：同样 4 条 140 B 样式记录，读 `+0x30/+0xC`。
  这些是**参数更新**，不是按键按下/松开。

## 2. 为什么第一次 Playback 触发 loader（重新评估）

postboot1 的 `0x30` hook 替换的是循环里的 `bl 0x41F3850`（事件 getter）。
bridge/payload 在每次循环迭代都会先跑；payload 等 A: 挂载成功后才会
加载插件。所以“第一次 Playback 加载”更可能是**回放模式让卡挂载/UI 循环
开始跑**，不是某个特定事件类型触发的。快门单独不触发，也不能反推
0x6D106 就是 Playback 键。

`0x41F3850` 的 r0=0x79 是队列 ID；**事件码在事件结构 +8**，不是函数参数。

## 3. 最小开关的钩子结构（地址/保存/返回已定）

补丁点：postboot1 `0x847F0034`，原字节 `05 99 14 22`
（`ldr r1,[sp,#0x14]` + `movs r2,#0x14`）。

Trampoline（插件内，Thumb）：

```
push {r0, r3, lr}          ; sp = S-12；caller sp = S
ldr  r1, [sp, #0x20]       ; caller [S+0x14] = 事件指针
movs r2, #0x14
cbz  r1, done
ldr  r3, [r1, #8]          ; 事件类型码
; cmp r3, <选定类型>；相等则翻转 RAM flag
done:
pop  {r0, r3, pc}          ; 返回 0x47F0038；r1/r2 留给 postboot1
```

- 返回后 postboot1 继续用 r1=事件指针、r2=0x14 做 memcpy；
  r0（事件数）和 r3 被恢复。
- RAM flag 建议 `0x847C0D98`（选择器槽 0x0D80..0x0D94 之后、guard 之前）；
  LUT stub 读 flag：0=不写表（原厂），1=写表。
- 只翻 flag，不调 FS/UI；不需要屏幕接管/任务/渲染。
- 补丁在 postboot1 RAM（0x847F0000 段），原始字节校验 + 缓存刷新；
  拔电池即恢复原厂。

### 3.1 0x6D106 / 0x6D107：参数事件对，不是按键

postboot1 UI 循环在 `0x47F0044..0x47F007E` 专门比较：

- `0x47F00D8 = 0x6D106`；
- `cmp r1,#1` 对应 `0x6D107`（相邻一对）。

分派器 `0x47F9C5C` 的 tbb 表（`0x47F9C6A`，8 项）给出：

| 类型 | index | handler |
|---|---|---|
| 0x6D101 | 0 | `0x48032A0` |
| 0x6D102 | 1 | `0x4803B68` |
| 0x6D103 | 2 | `0x48033DC` |
| 0x6D104 | 3 | `bx lr`（无动作） |
| 0x6D105 | 4 | `bx lr`（无动作） |
| 0x6D106 | 5 | `0x480396A` |
| 0x6D107 | 6 | `0x4803B5E` |
| 0x6D108 | 7 | 表项 0（无有效 handler） |

**handler 证据（2026-12-10 二次修正）**：

- `0x4803B68`：payload `r6`；循环 `i=0..3`，`r7 = r6 + 4i`，
  `[r7+0xC]` 指向记录；`r4 = global + 140*i`；把 `[r6]`/`[r6+4]`/
  `[r6+8]` 复制到 `[r4]..`，再把 `[r7+0xC]` 的 u16 写到 `[r4+0xC]`。
- `0x48032A0`：同样的 4×140 B 样式记录复制。
- `0x48033DC`/`0x48033E6`：4 条记录的 `u16[+0xC]` 计数器比较/递增。
- `0x480396A`：同样 4 条 140 B 样式记录，读 `+0x30/+0xC`。
- `0x4803B5E`：只做 `uxtb` 后跳转。

所以这些是**图像/样式参数更新**，不是按键按下/松开。`0x6D106` 不能
当 Playback；`0x847F0034` 也不是按键钩子。最小开关需要先找到**按键
扫描路径**（key scan），不是这条 UI 参数循环。

**诊断插件（2026-12-10 离线）**：`archive/experiments/ui_event_probe/G95LDR.BIN`
`56c6c995…` 记录的是 `0x6D10x` **参数事件**，不是按键；不要拿它当
按键映射工具。它仍可用于确认这条参数循环的时序，但对最小开关没有直接
帮助。详见 `g95-ui-event-probe.md`。

### 3.2 key-name 表（2026-12-10 静态线索，不能当按键映射）

`03_program.bin` 的 `0x048F60E8` 起是一张 **113 项、NUL 分隔**的
key/action 名表（`0x048F671E` 之后是浮点表），包含：

- `KEY_WB`（idx 15）、`KEY_SHUTTER_HALF`（37）、`KEY_AF_AE_LOCK`（47）、
  `KEY_SHUTTER_FULL`（49）、`KEY_FILM`（52）、`KEY_ISO`（60）、
  `KEY_Q_MENU`（104）、`KEY_DISPLAY`（106）、`KEY_PLAY`（107）等。

但：

- 表内**没有**指向这些字符串的 4 字节指针；
- 也没有找到匹配的 u16/u32 offset 表；
- 这些名字是**按钮功能/设置项名称**，不是 `0x6D10x` 事件码表。

所以它不能证明 `0x6D106 = Playback`；反而支持“`0x6D10x` 是 PSM/UI
消息编号，不是按键码”的判断。按键映射仍需诊断日志（`g95-ui-event-probe.md`）。

### 3.3 key debug strings（2026-12-10 新线索）

postboot1 里还有一组**独立的 key/UI 调试串**，和 `0x6D10x` 参数事件
不是同一模块：

- `0x0F9178`：`RIGHT KEY PRESSED` / `LEFT KEY PRESSED` / `KEY RELEASED`；
- `0x1757C4`：`RIGHT/LEFT/UP/DOWN KEY PRESSED` / `KEY REPEATED` /
  `KEY RELEASED`；
- `0x17B87C`：`SET KEY PRESSED!`、`GUI_SKT_ANIM_KEYRELEASE!`、
  `GUI_SKT_KEY_SET!`。

这些字符串附近没有直接的 4 字节指针；周围是 `0x07FCxxxx` / `0x0208xxxx`
资源/OSD 值（不是 postboot1 的 `0x0496xxxx` 链接地址）。

2026-12-10 进一步追查结果（**负结果**）：

- `37_focus_selec.bin`（32 MB，独立组件）也含 `RIGHT KEY PRESSED` /
  `KEY RELEASED`（文件 `0x154B900`），周围是代码 + 调试串，像是
  focus/cover-flow 的触摸/按键调试输出，不是全局 key scan。
- 对 `0x0496xxxx`、`0x8496xxxx`、`0x154B900 + {0x02/03/04/05/06/07/08/09/0A/14}000000`
  这些候选地址做 4 字节指针扫描：postboot1/program/focus_selec 都**没有**
  命中。
- 结论：这组 KEY 串是**调试/资源字符串**，不能直接解析出 key scan 表；
  正常模式 key scan 模块仍未定位。下一步需要换方法（例如先确定
  `focus_selec` 的加载基址/资源表，或从 PSM/XML 的按键动作表反查），
  不能把调试串当按键映射。
- rootfs1 已用纯 Python LZO 解出 `/etc/menuxml/MC381_allmenu.xml`
  （206,925 B，SHA `33583d2a…`）；XML 里没有 `<button>`/`<key>`/
  `key="`/`assign`/`KEY_PLAY`，只有菜单 item + `func_type`。菜单 XML
  也不提供物理键映射（详见 `g95-menu-xml.md`）。
- **postboot1 `0x04BCB940` 找到 key-name 指针表**：50 个 32 位值指向
  program 的 key-name 字符串。前 23 项能解析成连贯名字：
  `KEY_SHUTTER_FULL`、`KEY_CREATIVE_CONTROL`、`KEY_FILM`、
  `CAPTURE_SCREEN`、`KEY_KURU_PON`、`DRIVE_DIAL_4K_PHOTO`、
  `KEY_STROBO_POP_UP`、`COLOR_BAR`、`GRIP_JOYSTICK_CENTER`、
  `FRONT_FN_LEVER`、`KEY_OIS`、`DRIVE_DIAL_POST_FOCUS`、
  `NOTIFY_OVERHEAT`、`KEY_RESET`、`RING_DIAL_LEFT`、
  `GRIP_FRONT_DIAL_LEFT`、`GRIP_JOYSTICK_RIGHT`、
  `GRIP_REAR_DIAL_RIGHT`、`FUNCTION_LEVER_RIGHT`、`KEY_Q_MENU`、
  `PICTURE_QUALITY`。
  后面 20+ 项指向浮点/参数表，不能解析成字符串；也没有找到直接引用
  `0x04BCB940` 的代码。**这更像“按钮可分配功能/动作表”，不是按键
  扫描码表**；`KEY_PLAY` 不在前 23 项（Playback 是固定键，不可分配），
  不能拿它的 index 107 当扫描码。key scan 仍未定位。

## 4. 仍未确认（不猜）

1. **按键扫描路径/函数**：尚未找到。`0x6D10x` 已确认是样式参数事件，
   不是按键；`0x847F0034` 不是按键钩子。
2. key-name 表 `0x048F60E8`（113 项；后面是浮点表）如何被消费
   （索引/指针/PSM）未知；`KEY_PLAY` 在 idx 107，但这只是名字表索引，
   不是扫描码。
3. 正常模式下物理键的扫描任务/队列/消息类型未知。

**已排除（2026-12-10）**：

- `0x6D10x` UI 参数循环（4×140 B 样式记录，不是按键）；
- postboot1 / focus_selec 的 KEY 调试串（无直接代码引用，像资源/调试池）；
- rootfs1 菜单 XML（`MC381_allmenu.xml`）与 PSM XML（无 `<button>/<key>`/
  `assign`/`KEY_PLAY`）；
- postboot1 `0x04BCB940` 的 key-name 指针表（前 23 项是按钮可分配功能名，
  后 20+ 项是浮点表，像按钮分配表，不是扫描码）。

**剩余候选**：program 里的输入/key 模块固定 key code 枚举；
`focus_selec` 的加载基址/资源表；子 MCU/I2C key 协议。没有服务手册或
实机只读 key queue 前，不能确认。

**服务手册搜索（2026-12-10 在线）**：只找到一份付费的
**Panasonic DSC1905010CE**（G90/G91/G95，2019，62 页；含 block diagram、
wiring connection、schematic、P.C.B. layout；$9.99，Zeus Manuals）。
ManualsLib 只有 owner's manual（345 页，无 service/key scan）；
Elektrotanya 无结果；没有免费 PDF。未购买、未使用。

**任务描述符探查（2026-12-10）**：`0x040E33D0` 附近有一组入口
（`0x03FAC2B5`/`0x03F7AF4F`/`0x0421528F`/`0x042152C5`/`0x042266E5`/
`0x04226707`/`0x03F6E191`/`0x03F6E305`），但除 UI 任务
`0x047F0025`（stack `0x06C25FF0`）外，这些地址不在 program 的 Thumb
代码范围或反汇编为数据，不能确认是 key scan 任务。该表可能是混合
描述符/中断表，不能据此猜按键。

**在找到 key scan 前，不实现按键触发**。当前的 `ui_event_probe` 只能
记录 `0x6D10x` 参数事件，不能当按键映射工具。不把候选写成已证事实，也不
外推到其他机型/固件。

## 5. 依据

- `05_postboot1.bin`：`0x47F0024` UI 事件循环、`0x47F9C5C` 分派、
  `0x48032A0` 等 handler、`0x47F00D8=0x6D106`、`0x47F00DC=0xFFF92EFF`。
- `03_program.bin`：`0x41F3850` getter（r0=0x79，r1=&事件指针）。
- `AGENTS.md` §3.1：UI 任务 descriptor `0x040E341C`、entry `0x047F0025`、
  stack_top `0x06C25FF0`。
- 外部 GX80 的 key scan `0x1651DA` 等**不适用**，仅作结构线索。
- `g95-ui-event-probe.md`：诊断插件 `0x847F0034` 钩子 + RAM 环 +
  `A:\G95EVT.BIN`（记录 `0x6D10x` 参数事件，**不是按键**）。
- handler 复现：`0x4803B68` 把 payload `+0xC..+0x18` 的记录复制到
  `global + 140*i`；`0x48032A0` 同；`0x48033DC/0x48033E6` 处理
  4 条 `u16[+0xC]` 计数；`0x480396A` 处理 4 条 140 B 样式记录。

**复现**：`python g95-tools/g95_ui_key_path.py`（只读；PASS 才表示 loop/
getter/hook 字节/分派表与本文一致）。
