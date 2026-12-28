# G95 按键消费点静态分析（P1.3-B2）

> 日期：2026-12-11。只读反汇编；不碰相机、不刷机。
> 目标：B 线自绘菜单打开时“吞键”，同时**不改 `ks`、不钩 key-scan 内部**。
>
> **2026-12-12 地址纠正**：program 内部 link 地址的 runtime 是
> `link + 0x7FE80000`（`0x83E80000` 基），不是 `+0x80000000`。
> 因此：
> - key consumer `0x042D114E` → runtime **`0x8415114E`**
> - ring 调用点 `0x042D11C8` → runtime **`0x841511C8`**
> - ring writer `0x04332762` → runtime **`0x841B2762`**
>
> key-drop 首次测试误用 `0x842D11C8`（+0x80000000），安装器读到
> `0xF8BDD127`、`install_status=0`，钩子没装上，测试无效；
> 见 `research/evidence/incident_2026-12-12_key_drop_wrong_runtime_addr.json`。
> 修正版 `68a67a1c…` 已过审计/仿真，并已实机验证：**有效负结果**。
>
> **2026-12-12 有效负结果**：修正版在正确站点 `0x841511C8` 安装成功
> （日志 `G95DROP.BIN`：site word `0xFACBF061`、`install=1`），
> 按回放仍进入回放。结论：**这条 ring 写不是原厂 Playback 动作路径**。
> 动作在 ring 之前（consumer 的前置解码 `0x042D9136`/`0x042D91C2`）
> 或由 GUI/APU 直接读 `ks` 完成。**拒绝 ring 点**；
> 证据 `research/evidence/key_drop_ring_negative_2026-12-12.json`。

---

## 1. 已确认的安全部分

- 正常模式 key-scan 调用点：link `0x040F8EF6` → runtime `0x83F78EF6`。
- 只读钩子已实机成功（`KSN2` 探针）：先调原扫描，再读 `ks`；
  MENU = `ks[0]/ks[1]` 的 `0x10`。
- **禁止**：在 key-scan 内部改 `ks`（sender 点 `0x04270CB2`/`0x04271204`
  半按死机，永久放弃）。
- 因此 B 线的方案是：
  1. `0x83F78EF6` 只读检测触发键/导航键；
  2. 在 **UI/事件发布层** 决定“菜单打开时是否把按键事件交给原厂 UI”；
  3. 绝不在 key-scan 上下文写 `ks`。

---

## 2. 按键事件链（program）

```
key scan 0x04270C02
  -> sender 0x0426FA7A (key state -> task 8, code 0xC6)
  -> dispatcher 0x0425BA40
       case 0xEC001 -> 0x0425BB4E
         -> consumer 0x042D114E
              copy 0x54 B state
              decode/pack
              -> ring writer call site 0x042D11C8
                   r0 = 0x100 (event type)
                   r1/r2 = packed key state
                   r3 = 0
                   -> ring writer 0x04332762
```

### 2.1 消费者 `0x042D114E`

- 唯一 caller：`0x0425BB4E`（dispatcher case `0xEC001`）。
- 入口 `push.w {r4,r5,r6,r7,r8,lr}`，复制 0x54 B 到栈，
  调多个解码器，最后在 `0x042D11C8` 调 ring writer。
- 这条链是 **UI 任务上下文**，不是 key-scan 上下文；在这里做“吞键”不会碰
  key-scan 的 `ks`。

### 2.2 ring writer `0x04332762`

- 入口 `push {r4,r5,r6,r7,lr}`，关 IRQ（`cpsid i`），
  把 `r0-r3` 写成 16 B 环项（`{type,p1,p2,p3}`）；
  环基址 `[0x05EC79B0]`，索引 `0x03EA80A2`，wrap 0x1000。
- 它是**通用事件环**：program 里有 **106 个 BL 调用点**。
  **不能全局 hook 它**（会把所有 UI/事件都吞掉）。
- 正确做法：只 hook **按键消费者的调用点** `0x042D11C8`，
  或 hook ring writer 但按调用者 LR/事件类型过滤。

---

## 3. 建议的吞键点

### 候选 A：hook 调用点 `0x042D11C8`

- 原指令：`bl 0x04332762`（4 字节）。
- 替换为 `bl <trampoline>`；trampoline：
  1. 保存 `r0-r3,lr`；
  2. 若菜单打开：直接返回（不调用 ring writer）；
  3. 否则恢复 `r0-r3,lr`，调原 ring writer，再返回。
- 优点：只影响“按键消费者 → ring”这一条路径，不影响其他 105 个事件；
  不在 key-scan 上下文，不碰 `ks`。
- 风险：如果原厂菜单不走这条 ring，吞键不会阻止原厂菜单；
  需要 B3/实测确认。

### 候选 B：hook 消费者入口 `0x042D114E`

- 之前为“抑制原厂菜单”试过：钩子装上但原厂菜单照开，index 不变。
  说明原厂菜单**不依赖**这个消费者（或还有另一条路径）。
- 因此候选 B 不作为主方案；只作为对照。

### 候选 C：hook ring writer 并按 LR 过滤

- 106 个调用点，风险高；只有候选 A 不可行时才考虑。

---

## 4. 关键未知

1. **原厂菜单的按键路径**是否经过 `0x042D114E`/ring？
   - 之前 `0x042D114E` 入口钩子没有抑制原厂菜单，证据偏向“不经过”或“另有路径”。
   - 如果原厂 UI 直接读 `ks`（GUI/APU 共享内存），program 侧吞键无法阻止它。
2. **菜单打开时原厂 UI 是否仍在跑**？
   - 若我们用 B 线自绘 overlay，原厂 UI 可能仍在后台处理按键；
     需要确认哪些键会穿透（方向键/拨盘/SET）。
3. **ring 消费者位置**：
   - `0x05EC79B0` 只在 program 和 `06_postboot2` 出现；
     `06_postboot2` 的那处是数据区（`develop.bin` 附近），不是代码引用。
   - 消费者可能在 GUI/APU 侧，静态未定位。

---

## 5. 结论与下一步

- **安全结论**：吞键必须放在 UI/事件发布层；`0x83F78EF6` 只读检测；
  `0x042D11C8` 是当前最干净的候选（单条按键路径、非 key-scan 上下文）。
- **未证明**：它是否覆盖原厂菜单/原厂方向键穿透。需要：
  1. Unicorn 仿真：从 `0x042D114E` 带真实参数执行，验证候选 A 的
     trampoline 保存/恢复、菜单打开时跳过 ring、关闭时原样调用；
  2. 只读实机探针（后续，与 B3/B4 合并）：按 MENU/方向键，
     记录 `0x042D11C8` 是否被调用、`r0` 是否为 `0x100`。
- **B3 触发键**：优先选原厂无阻塞动作的组合（DISP+AF/AE LOCK），
  用只读 key-scan 钩子确认 `ks` 位；不在 key-scan 内改 `ks`。
- **B4 菜单**：显示 hook 已确认（`g95-display-hook-static.md`）；
  菜单 buffer 走 OSD/GFX plane，不写 EGL/DMP surface。

本步只读，未改任何镜像/卡片/相机。
