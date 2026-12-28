# G95 真实按键扫描定位（2026-12-11）

> 只读静态结论，已用 `03_program.bin` 原始字节复核。
> 地址为 program link（`0x04000000 + offset`）；运行时用
> `g95_addr.program_link_to_runtime()`。
> 本文推翻 `g95-key-scan-static.md` 的“没有确认候选”结论。

## 1. 结论

**正常模式按键扫描是 ARM 代码，不是整体交给子 MCU。**
入口 `0x04270C02`，由 RTOS 消息循环 `0x040F9010` 的 `0xE002`
分支调用（`0xE001` 分支 `0x040F8EEE` 内部再调 mode 0）；按键变化时由
`0x0426FA7A` 发出 **`0x000EC001`** 消息（不是 `0x6D101`）。

**重要限定（2026-12-11 继续拆解）**：`0x04270C02` 是**物理输入/
状态扫描**（拨杆、转盘、开关、电源/卡检测），不是 19 个按键的矩阵。
另有一条 19 项 **keycode→action** 表 `0x045D9010`（stride 8，
`{u8 keycode,3 pad,u32 action}`），由 `0x04270CFA` 消费；该表在文件
镜像里全零、运行时填充，主按键 keycode 的 producer 尚未确认。
MENU/SET/DISP/Fn 到底在 `0xEC001` 状态里，还是在 `0xE003/0xE004`
键码路径里，必须继续拆清楚，不能假设。

## 1.1 19 项 keycode 表与 keycode 发送者

- 表：`0x045D9010`，19 项 × 8 B；`0x04270CFA` 按字节比较，
  特判 `0x2C`/`0xFF`；命中后把 action 写到 `0x05ECC1B8`，
  再尾调 `0x042711B0`。
- 表在 `03_program.bin` 文件里全零；只有 reader `0x04270FBC`
  的 xref，未找到静态 writer/初始化表。
- 已找到的 keycode 发送者 `0x0411DD8C`：写 3 B 缓冲
  `0x05ECAD84 = [0, keycode, 2]`，然后向 queue `0xC6` 发
  `0xE003` 消息（`msg_send 0x04373AF8`）。它的 caller
  `0x0411DDD4` 是 repeat/hold 路径，keycode 只取 `0x04`/`0x0F`，
  更像快门/拨杆重复，不是完整 19 键矩阵。
- 因此：**19 键矩阵/主按键 producer 仍未定位**；可能在
  `0x7F09xxxx` 输入寄存器、companion `0x448/0x44E` 的未命名位、
  或未解密的组件/子 MCU 协议里。

## 2. RTOS 消息循环与 ID（修正旧表的 off-by-one）

`0x040F9010` 循环：`msg_recv(size=8, queue=0x06236250)`，读 `[r4+8]`
消息 ID，分派：

| ID | 调用点 | 指令 | 行为 |
|---|---|---|---|
| `0xE001` | `0x040F9058` | `ff f7 49 ff` = `bl 0x040F8EEE` | 内部再调 key scan **mode 0** |
| `0xE002` | `0x040F905E` | `01 20 77 f1 cf fd` = `movs r0,#1; bl 0x04270C02` | key scan **mode 1** |
| `0xE003` | `0x040F9066` | 子分派 payload[1] | `0x76/0xA9/0xAA/0xAB/0xAF/0xEF` |
| `0xE004` | `0x040F903E` | `bl 0x04270CFA` | |

旧 `FIRMWARE-MAP.md` 把 `0xE000→0x040F8EEE`、`0xE001→0x04270C02`
等表整体低了一位；正确如上。**`0x040F9060` 在 `0xE002` 分支**，
不是 `0xE001`。

## 3. Key scan `0x04270C02`

- 入口字节 `2d e9 f8 43 e8 4c 5f ea`（`push {r3-r9,lr}` 等）。
- 状态块：literal `0x05ECC1B8` − `0x80` = **`0x05ECC138`**。
- `r8 = r0`（mode 0/1）；`[r4+0x28]++==0` 或 `[r4+0x40]!=0` 时走 full
  path，否则 fast path。
- Full path：`0x042705B8` 刷新 companion 状态 + ADC；`memcpy
  0x0625839C ← 0x06258348, 0x54`；`0x0426FCE4` 构建新 key state。
- Fast path：读 `0x7F084000+0x40 bit4`、`0x7F084000+0x20 bit3`；
  经 `0x042703AC`/`0x0427041E` 去抖；同样进 `0x0426FCE4`。
- 收尾：`0x0426FAB8` 比较新旧状态；`0x0426FA7A` 有变化就发事件。

输入来源：

| 来源 | 地址/位 | 说明 |
|---|---|---|
| companion 状态 dword | `0x05EC79CC` | 由 `0x043B8D50` 从串行寄存器 `0x448/0x44A/0x44C/0x44E` 打包 |
| key scan 用 | `0x05EC79CC` bits 2,4,5,6 | = reg `0x448` |
| key scan 用 | `0x05EC79CC+2` bits 0,2,3,4,5,6 | = reg `0x44E` |
| GPIO | `0x7F084000+0x40 bit4`、`+0x20 bit3` | 数字开关输入 |
| 其他数字输入 | `0x7F094000+0x40 bit4`、`0x7F092200 bit7` | |
| ADC | `0x062584A4+0x1E/0x20/0x22`，7 样本 @`0x062584BC` | 模拟拨杆/转盘 |
| 机械/卡检测 | `0x7F095000+8 bit0` | 10 次循环 |

去抖阈值来自 `0x03F19000+0x170/+0x1D4`、`0x03EF9000+0x9E`。

## 4. 按键事件 `0x000EC001`

`0x0426FA7A` 构建 16 B 消息，`0x0426FA98` 的 literal
`0x0426FD6C = 0x000EC001`；`msg_send` 到 **task 8**，payload 指针指向
0x54 B key state，消息 code `0xC6`。

消费链：

```
0x0425BA40  dispatcher
  case 0xEC001 -> 0x0425BB4C: ldr r0,[r4,#0xC]; bl 0x042D114E
0x042D114E  copy 0x54 B, state decoders, GUI state
  -> 0x04332762  shared-event ring writer
       ring base pointer [0x05EC79B0]; u16 index 0x03EA80A2;
       entry {type,p1,p2,p3} 16 B; wrap 0x1000 (256 entries)
```

`0x04332762` 的 ring 消费者未在 program/postboot 静态找到（很可能在
GUI/APU 侧）；这是剩余开放项，不影响“按键事件在此产生”的结论。

## 5. 子 MCU / 串行传输（部分成立）

- 外设块 `0x7F085000`；通道描述表 `0x05ECBF60`；传输函数
  `0x041C7558`（每通道 +4 控制/+8 数据/+0xC 状态）。
- 读寄存器：`0x042A4F1A`（reg|1，channel 2，3 字节）；
  写：`0x042A4FAC`（reg&~1）。
- `0x043B8D50` 读 4 个寄存器 `0x448/0x44A/0x44C/0x44E`，
  打包进 `0x05EC79CC`（byte0..3）。
- 结论：**部分开关状态由 companion 采样**，但去抖、状态合并、
  事件生成、分发都在 ARM；不是“整个 key scan 在子 MCU”。

## 6. 对菜单/插件的意义

可选钩子（按推荐顺序）：

1. **`0x0426FA7A`（physical state post）**：拿到 0x54 B 物理输入状态
   （拨杆/转盘/开关）；每次状态变化来一次。**不要假设它一定是
   MENU/SET**，先用位定义验证。
2. **`0x040F9040` / `0x04270CFA`（keycode→action）**：如果 MENU/SET/
   DISP/Fn 走 19 项 keycode 表，这里才是按键路径；可先静态/只读抓
   `r0`（keycode）和表项。注意 payload 指针/内联值的 anomaly。
3. `0x042D114E`（consumer）：拿 decoded state / GUI 状态。
4. `0x04270C02`（physical scan entry）：每次扫描都来，可用于长按/
   短按计时；但 mode 0/1 和 full/fast path 要分清。
5. `0x042705B8`（full path）/`0x042703AC`（fast debounce）：
   只用于诊断输入源。

当前的菜单链路是：

```
物理输入 (0x0426FA7A / 0xEC001) 或 keycode (0x040F9040 / 0xE003)
  -> 插件 RAM 状态（菜单开/关、选中项）
  -> 菜单渲染（AVIO OSD/GFX plane，见 g95-display-osd-static.md）
  -> 选择 LUT（写当前表指针/flags）
  -> 0x041DBB78 每帧/每张应用（见 g95-image-push-static.md）
```

**还缺的最后一块**：MENU/SET/DISP/Fn 的位/keycode 到底在哪条路径。
在拿到位定义前不写菜单。下一步静态：
- 追 `0x0411DD8C`/`0x0411DDB8`/`0x0411DDCA` 与 `0x05ECAD84`
  的 producer；
- 找 `0x045D9010` 19 项表的初始化/writer；
- 拆 `0x7F091000/0x7F092200/0x7F093040/0x7F094000/0x7F095000`
  和 companion `0x448/0x44E` 的位；
- 若静态无法命名，再做一次**只读** RAM/事件抓取（不是插件修复测试）。

## 8. 相机自己的菜单事件路径（2026-12-11 postboot1 静态）

**postboot1 的 `0x79` 队列只有 `0x6D101..0x6D107` 样式参数事件，
没有按键路径**。相机菜单的开关在 program 的 UI 动作层：

| 动作 | 路径 |
|---|---|
| 打开菜单 | 事件 ID `0x44` → `0x445A828`（tbb）→ `0x445A9B0` → `0x445AD6E` → `0x4444978` → `0x4255990(r0=0,r1=1)` → `0x425593C` → `0x41C0FCA` → `0x41C0C30(menu_on=1)` |
| 关闭菜单 | 事件 `0x7F`/`0x01`/`0x11` → `0x42A8FE6` → `0x41C100C` → `0x41C0C30(menu_on=0)` |
| 菜单策略 | `0x4255990`：`r1==1` 开；`r1==2/4/8` 关 |
| 事件字节 | `[0x05ECFA74 + 0x15]` |
| 事件分发 | `0x42A8FE6`（菜单上下文）/ `0x445A828`（全局 UI 动作） |
| 消息载体 | `0xF05000B`，sub-ID `0xF000003`，payload `{event_id, arg}` |

已复核的关键指令：

```
0445A88E: B3            ; event 0x44 -> 0x445A9B0
0445A9B0: DD E1         ; b 0x445AD6E
044449A2: 01 21         ; movs r1,#1
044449AA: ...           ; bl 0x4255990
0425598C: 6B F7 1D BB   ; b.w 0x41C0FCA (open)
0425590E: 6B F7 7D BB   ; b.w 0x41C100C (close)
```

**未证明的最后一环**：物理 MENU/SET 的 keycode → 事件 ID `0x44`。
19 项 keycode 表 `0x045D9010` 运行时填充，静态没有 writer；事件
`0x44` 也可能由另一个固定按键/子 MCU 产生。

只读验证（不写、不刷）：
1. 在 `0x445A828` 记录 `r0/r1`，按 MENU/SET；预期看到 `(0x44, arg)`，
   然后 `0x4255990(0,1)`、`0x425593C`；
2. 读 `[0x05ECFA74+0x15]` 在按键前后是否为 `0x44`（菜单打开后 `0x7F`）；
3. dump `0x045D9010`（19×8 B）与 `0x063991D4` 事件表，确认 keycode→action
   是否把 MENU 映射到 `0x44`；
4. 读 `0x06174BD0` 0x54 B 状态，前后 diff。

## 9. CEC/19 项表负结果（2026-12-11 继续拆解）

19 项 keycode 表 `0x045D9010` **不是相机按键表**，是 **HDMI-CEC 遥控器
键→动作表**：

- queue-8 `0xE003` 唯一 sender `0x042A7852`，payload[1] 只接受
  `0x76/0xA9/0xAA/0xAB/0xAF/0xEF`，全部是镜头/变焦/光圈/模式拨盘；
- queue-8 `0xE004` 唯一 sender `0x043C3B92`，注册为 **CEC 回调**
  （CEC 状态块 `0x05EC76E8+0x10`，字符串
  `cecsys_SndKeyPressCommand key:%02x`）；
- 19 项表默认值在 `0x04098CC2`（不是 EEPROM；`eeprom_backup_83f00000`
  的 `+0x18CC2` 就是 link `0x04098CC2`），内容与 CEC 表一致；
- 因此 MENU/SET/DISP/Fn 不在 `0xE003/0xE004` 路径。

相机自己的菜单开关路径（第 8 节）仍然有效：事件 `0x44` → 打开；
`0x7F/0x01/0x11` → 关闭。**唯一缺口**是物理 MENU/SET 产生 `0x44`
的那一环；CEC、postboot1 `0x79`、19 项表都已排除。

## 7. 复核

已复核字节：

```
040F9058: ff f7 49 ff          bl 0x040F8EEE
040F905E: 01 20 77 f1 cf fd    movs r0,#1; bl 0x04270C02
04270C02: 2d e9 f8 43 e8 4c 5f ea
0426FA7A: 30 b5 85 b0 05 46 00 24
0426FA98: b4 48 ...            ldr r0,=0x000EC001
0426FD6C: 01 c0 0e 00          0x000EC001
04270FA8: b8 c1 ec 05          0x05ECC1B8 (state base - 0x80)
042D114E: 2d e9 f0 41 e6 4e a6 b0
04332762: f0 b5 61 4c 60 4d 24 68
043B8D50: 2d e9 fc 41 22 4c ef f3
```
