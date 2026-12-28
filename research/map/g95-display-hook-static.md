# G95 显示 hook 静态确认（P1.3-B1）

> 日期：2026-12-11。只读反汇编；不碰相机、不刷机。
> 目的：确认 B 线“自绘菜单”的显示 hook 点能安全替换，并给出 trampoline 约束。

---

## 1. 地址换算（必须用 `g95_addr.py`）

| 项 | link | runtime | 说明 |
|---|---|---|---|
| UI present 包装 | `0x048F1AD0` | **`0x848F1AD0`** | postboot1；唯一 caller `0x048EED5A` |
| `eglSwapBuffers` impl | `0x049111AA` | **`0x849111AA`** | postboot1；被 present 包装调用 |
| SetOsdDisplaySource | `0x041C8CFA` | **`0x84048CFA`** | program；文档里的“PA 0x04048CFA”就是 runtime |
| SetGfxDisplaySource | `0x041C8FCC` | **`0x84048FCC`** | program |

`postboot1` 文件基址 `0x047F0000`，代码从 +0x1C 开始；文件偏移 = link - `0x047F0000`。
`0x048F1AD0` → 文件 `0x101AD0`；`0x049111AA` → 文件 `0x1211AA`。

**B.W 范围**：`0x848F1AD0 - 0x847D0000 = 0x121AD0`（约 1.2 MB），
在 Thumb `b.w` 的 ±16 MB 范围内。**可以直接从 present 包装 B.W 到插件**，
不需要 GX9 那种 near stub。

---

## 2. present 包装 `0x848F1AD0` 的真实指令

文件 `0x101AD0` 的字节：

```
2d e9 f8 43   push.w {r3, r4, r5, r6, r7, r8, sb, lr}
2d 4e         ldr    r6, [pc, #0xb4]      ; literal 0x048F1B8C
00 24         movs   r4, #0
f1 68         ldr    r1, [r6, #0xc]       ; EGLSurface
30 68         ldr    r0, [r6]             ; EGLDisplay
1f f0 65 fb   bl     0x849111AA           ; eglSwapBuffers impl
df f8 ac 80   ldr.w  r8, [pc, #0xac]
...
```

- 首指令是 **4 字节宽** `push.w`，地址 `0x848F1AD0` 4 字节对齐；
  **必须用 4 字节 `b.w` 替换，不能用 `bl`**：
  这是函数入口，进入时 LR 是调用者的返回地址；`bl` 会把 LR 改成
  `0x848F1AD4`，调用者的返回地址丢失，函数结尾会返回到错误位置。
  2026-12-12 实测教训：B4a 的按键 stub 用了 `bl` 到函数入口的思路，
  必须先纠正为 `b.w` 才能做 present hook。
- 函数参数在 `r0/r1`（present 包装自己重新从 `r6` 取），
  所以 trampoline 不需要保留调用者的 r0/r1 语义，但必须保留 `r3-r8/sb/lr`
  的原始 prologue 效果。
- `r6` 指向 UI 显示状态（文档：`0x07E67C84`）：
  `+0x00` EGLDisplay，`+0x0C` EGLSurface。
- 包装在 `bl 0x849111AA` 之后继续做统计/后续 present；hook 点选在包装入口，
  可以在真正的 swap 之前画我们的 overlay。

---

## 3. 推荐的 trampoline 形态

替换 `0x848F1AD0` 的 4 字节为 **`b.w <plugin_trampoline>`**（保留 LR），
trampoline 做：

1. `push {r0-r3, lr}` 保存参数和**调用者的 LR**。
2. `bl <tick/draw>`（画菜单/覆盖层；不写 EGL/DMP surface）。
3. `pop {r0-r3, lr}` 恢复参数和调用者 LR。
4. 执行原 `push.w {r3,r4,r5,r6,r7,r8,sb,lr}`（重放 prologue，保存调用者 LR）。
5. `b.w 0x848F1AD4`（回到原函数第 2 条指令），**不要 `pop`**：
   原函数的 epilogue 会负责弹出 prologue 保存的寄存器。
6. 退出菜单时写回原 4 字节 + 清 I-cache（与 GX9 的还原方式一致）。

注意：
- 不能在 trampoline 里 `pop {...,pc}` 返回；这是“重放 prologue + 跳回函数体”的钩子，
  不是普通函数调用。
- 必须保存/恢复 `r4-r8/sb` 以及条件标志（如果绘制代码改 flags，跳回前恢复或确保原函数
  不依赖进入时的 flags）。
- 绘制代码不能重入 present；需要 `s_render_busy` 之类的重入锁。
- 先进 Unicorn 仿真：从 `0x848F1AD0` 带真实 LR 执行，断言 prologue/返回路径/
  `r0-r3`/栈平衡。

---

## 4. 菜单画在哪里：OSD/GFX plane，不是 EGL surface

文档 `g95-display-osd-static.md` 的结论：

- UI surface 是 1024×768、YUV semiplanar，GPU 所有；**不要直接写 RGBA**。
- 正确路径：`SetOsdDisplaySource`（runtime `0x84048CFA`）或
  `SetGfxDisplaySource`（runtime `0x84048FCC`）设置一个 OSD/GFX plane 的 scanout buffer；
  用 `SetVisibility` / applier 控制可见性；在 present 前后冻结/交还。

描述符（SetOsd/SetGfx 同基布局）：

| 偏移 | 含义 |
|---|---|
| +0x00 | out（输出 index） |
| +0x04 | layer（plane id） |
| +0x08 | addr（scanout buffer 地址，bus/PA 形式） |
| +0x0C | stride（字节） |
| +0x10/+0x14 | h / v |
| +0x18/+0x1C | hsize / vsize |
| +0x20/+0x24 | hz / vz |
| +0x28 | mode/flag |

plane 描述符表 `0x07F9F920`（每 (out,layer) 0x14 B）；
visibility `0x041CFD62` / applier `0x041CFB8A`；锁 id 0x13（`0x604C0`）。

下一步静态确认：
- 选哪个 out/layer 给菜单（不能覆盖实时取景/原厂 OSD）；
- buffer 的像素格式/stride/几何（先读描述符/调用点，不写相机）；
- 菜单 buffer 放哪里（插件 `.bss`/堆，必须 64 B 对齐、非缓存问题）；
- 退出时如何恢复原 plane（保存原描述符或直接隐藏我们的 plane）。

---

## 5. OSD plane 包装（B1 后续，2026-12-11）

`0x048377AC` 是 postboot1 里 SetOsd 的包装（caller `0x04835B14` 循环调用）：

- `r2` 指向源描述符：`[r2]` = buffer 地址（经 bus 地址转换），`[r2+0xC]` = stride。
- `r3` 指向几何：`[r3]`、`[r3+2]`、`[r3+0x20]`、`[r3+0x22]`、`[r3+0xC]`、`[r3+0xE]`。
- 本地描述符（`sp`）按文档布局填：
  `+0 out`、`+4 layer`、`+8 addr`、`+0xC stride`、`+0x10/+0x14` h/v、
  `+0x18/+0x1C` hsize/vsize、`+0x20/+0x24` hz/vz、`+0x28 mode=1`。
- `0x04835B24` 初始化一个 **360×240**（`0x168×0xF0`）的 OSD 描述符；
  这印证了文档里的示例几何，不是猜的。
- 最后 `bl 0x84048CFA`（SetOsd runtime），描述符在 `r0`，`r1` 是一个 literal。

**对最小菜单的意义**：不要自己写 EGL/DMP surface；复用这条 SetOsd 包装的
描述符路径，选一个不覆盖实时取景/原厂 OSD 的 `out/layer`，把菜单 buffer
地址/stride/几何填进去。像素格式仍缺最后一步证据：`0x07F9F920` 的
(buf0/buf1/w/h/stride) 和 `0x05F910B4` 的 shadow 记录需要在 G4 只读实机
确认（后续，需授权）；在此之前不写 plane。

## 6. 结论

- `0x848F1AD0` 是 4 字节 `push.w`；**必须用 B.W 替换**（函数入口，BL 会覆盖 LR）。
- 首指令 `push.w` 必须重放，跳回 `0x848F1AD4`，不能当普通函数返回。
- 菜单应画在 OSD/GFX plane，不直接写 EGL/DMP surface。
- **2026-12-12 负结果**：B4a' 用 B.W 钩了 `0x848F1AD0`，`install_status=1`，
  但 tick 的 `hits/frames=0`；这个 wrapper 在实时取景/回放里**没有被调用**，
  **不能当帧时钟**。证据 `research/evidence/menu_present_zero_log_2026-12-12.json`。
- 已证明的每帧路径是 **live LUT hook `0x8405C506`**（BL 到 `0x8405BB78`），
  它在实时取景里每帧跑；回放会停。
- 下一步：live hook 帧时钟 + key-event 关闭，或**双击 Playback** 的事件方案
  （不需要帧时钟）。
- 本步只读，未改任何镜像/卡片/相机。
