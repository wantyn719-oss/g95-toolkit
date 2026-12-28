# G95 回放 swap funnel：与 GX9 同码，可直接移植冻结/自绘（2026-12-12）

> 只读静态；未上机。依据 GX9 NOVA 的 `port/gx9/hookdraw`
> （`sites.h` / `hookdraw.c`）——同代 Venus/EGL，swap funnel 代码逐字节相同。

## 1. 关键发现：funnel 是同一段代码

G95 postboot1 文件偏移 `0xEE41E`（link `0x048DE41E`，runtime **`0x848DE41E`**）：

```
048de41e  404a        ldr  r2,[pc,#0x100]      ; literal 0x07DF5BBC
048de420  70b5        push {r4,r5,r6,lr}       <- 4 字节补丁点
048de422  143a        subs r2,#0x14             ; -> 0x07DF5BA8 (display state)
048de424  0c46        mov  r4,r1                 ; r4 = idxp
048de426  0546        mov  r5,r0                 ; r5 = EGLSurface
048de428  0146        mov  r1,r0
048de42a  5068        ldr  r0,[r2,#4]            ; display handle
048de42c  bdf0...     bl   eglSwapBuffers 0x849111AA
...
```

`40 4a 70 b5 14 3a 0c 46 05 46 01 46` 在 4.45 MB postboot1 里**唯一**
（与 GX9 `0x0480A442` 的 12 字节签名完全一致）。GX9 hookdraw 已证明：
替换 `0x0480A442` 的 4 字节、冻结 swap、写回当前 index、`eglWaitClient`、
返回 1，就能让扫描输出停在一帧上，然后往这一帧里画菜单。

G95 的补丁点 = **`0x848DE420`**（push+subs 两条 2 字节指令），
4 字节原值 `0x3A14B570`；`b.w` 目标 `0x847D0440`（插件内，
距离约 1.1 MB，在 ±16 MB 内）。

## 2. surface 记录

funnel 的调用者 `0x0483787E`：

```
r0 = [r4+0x2C]        ; S = surface record
r0 = [r0+4]           ; EGLSurface
bl 0x048DE41E         ; funnel(surface, &new_index)
...
r1 = [r4+0x2C]        ; S
r0 = [sp]             ; funnel 写出的 new index
strh r0,[r1,#0x0E]    ; S+0x0E = front index
```

screen context 来自 `0x0483647E` 的 literal：`0x07F9F790 + 0x80 =
0x07F9F810`。所以：

- `S = [0x07F9F810 + 0x2C]`
- `S+0x04` = EGLSurface（funnel 的 r0）
- `S+0x08` u16 w、`S+0x0A` u16 h、`S+0x0C` u16 stride
- `S+0x0E` u16 front index
- `S+0x10` u32 bufA、`S+0x14` u32 bufB

这与 GX9 `SCR_LCD 0x07F98248 +0x2C` 的 0x18 B 记录布局一致。

## 3. 只读探针（已构建）

`archive/experiments/swap_probe/G95LDR.BIN` SHA `9eed92bf…`：

- installer 检查 `0x848DE420` 原值，装 `b.w -> trampoline`，清 cache/I-cache；
- trampoline 先调 probe，再**重放原 prologue**（`push {r4,r5,r6,lr}` +
  `subs r2,#0x14`），`b.w 0x848DE424`；**不冻结、不画**；
- probe 在第一次 swap 读 `S = [0x07F9F810+0x2C]`，把 0x18 B 记录、
  surface、idxp、w/h/stride/idx/bufA/bufB 存进 state，清 loader guard；
- 下一次 Playback 重载并写 `A:\G95SWAP.BIN`；相机行为不变。

审计/仿真 PASS（`g95_swap_probe_audit.py` / `_sim.py`）；
地址 lint PASS。

## 4. 拿到记录之后

1. 用 S 的 w/h/stride/bufA/bufB 确认扫描缓冲和像素格式；
2. 在 funnel 里冻结：`*idxp = S->idx`，调 `eglWaitClient`（0x84911102），
   返回 1，不跑原 funnel；
3. 把菜单画进 `S->buf[idx]`（GX9 `compose()` 的做法），
   清 dcache；需要周期性重画（固件会抢回画面，GX9 实测不到 1 秒）；
4. 关闭时恢复原 4 字节 + I-cache，下一次 swap 正常运行。

## 5. 风险/边界

- 冻结 swap 会停住回放画面；只应在菜单打开时做，关闭立刻恢复。
- 固件会重画/抢回画面（GX9 实测），需要 swap hook 内按 cadence 重画。
- 像素格式未实测；探针的 S 记录会给出 w/h/stride/buffer，格式仍要
  一帧验证（GX9 是 0xRRGGBBAA，G95 待确认）。
- 不碰 `0x40000000`；不写 flash；只在 RAM 补丁。
