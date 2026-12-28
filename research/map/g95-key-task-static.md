# G95 按键任务静态证据：消息驱动，不是 100 Hz 轮询（2026-12-12）

> 目的：回答“G95 的按键扫描是不是周期轮询”的质疑。
> 只读反汇编 `03_program.bin`；不碰相机。

## 1. 按键任务循环 `0x040F9000`

反汇编（link 地址）：

```
040f9000: movs r0, #0
040f9002: strb r0, [r1]
040f9004: mov.w r6, #-1
040f9008: ldr r4, [pc, #0x17c]
040f900a: movw r5, #0xe005
040f900e: subs r4, #0x14
040f9010: ldr r1, [pc, #0x174]
040f9012: movs r0, #8
040f9014: mov r2, r6
040f9016: subs r1, #0x14
040f9018: bl 0x04373c1a        ; 等待/接收消息（阻塞）
040f901c: ldr r0, [r4, #8]     ; 消息 code
040f901e: sub.w r1, r0, #0xe000
040f9022: subs r1, #5
040f9024: cmp r0, r5           ; 0xE005 ?
040f9026: beq 0x040f90b6
040f9028: bgt 0x040f9046
040f902a: mvn r1, #0xe000
040f902e: adds r0, r0, r1      ; code - 0xE001
040f9030: beq 0x040f9058       ; code == 0xE001
040f9032: cmp r0, #1
040f9034: beq 0x040f905e       ; code == 0xE002
040f9036: cmp r0, #2
040f9038: beq 0x040f9066       ; code == 0xE003
040f903a: cmp r0, #3
040f903c: bne 0x040f9010       ; 其他 code 回到消息循环
...
040f9058: bl 0x040f8eee         ; 0xE001 -> 按键 dispatcher (mode 0)
040f905c: b 0x040f9010
040f905e: movs r0, #1
040f9060: bl 0x04270c02         ; 0xE002 -> key scan (mode 1 / service)
```

## 2. 调用关系（字节扫描结果）

- `0x040F8EEE` 的调用点**只有一个**：`0x040F9058`（`0xE001` 消息分支）。
- `0x04270C02` 的调用点**只有两个**：
  - `0x040F8EF6`（`0x040F8EEE` 内部，mode 0）
  - `0x040F9060`（`0xE002` 消息分支，mode 1）
- 没有任何 timer/tick 调用点。

## 3. 结论

G95 的按键扫描由 **RTOS 消息 `0xE001`** 触发：
- 任务在 `0x04373C1A` 上**阻塞等消息**；
- 收到 `0xE001` 才调 `0x040F8EEE` → `0x04270C02`；
- 收到 `0xE002` 走 mode 1（服务模式分支）；
- 没有“每 10 ms 调一次”的周期路径。

这与 GX80/NOVA 的 `key_tramp` 环境不同：NOVA 的注释明确说它的 key task
“about 100 times per second”，`HOLD_SCANS 55` 数的是扫描次数。
G95 是消息驱动，按住键不会产生 55 次扫描，所以**不能照搬 `HOLD_SCANS`**。

## 4. 对 B4a 的影响

长按计时必须改用**真正的周期时间基准**：

1. 首选：找 G95 的 1 ms tick（RTOS systick / 全局毫秒计数），按毫秒计时；
2. 备选：用 present 帧计数（每帧一次），按帧数计时；
3. 不再用“按键扫描次数”。

本文件是 `menu_proto_hits_2026-12-12.json` 的静态证据补充。
