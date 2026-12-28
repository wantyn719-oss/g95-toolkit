# GND 复开：把 12-21 的“做不了”推翻（2026-12-22）

> 触发：用户追问“为什么拿不到？不能查得更深入吗？”
> 结论：**12-21 的否定结论作废**；GND 重新判定为“有一条真实存在、未走过的路”。
> 相关：`research/map/g95-gnd-feasibility.md`（§6.5 已划掉、§7 = 本文件内容的详细版）。

## 1. 误判根因

12-21 的结论建立在 `research/map/still-jpeg-pipeline.md`（2026-12-08）的断言上：
“postboot2 只有 `EncMov`，**没有 `EncStl`**，静帧编码不在 STC 层”。
**该断言错误**——postboot2 里明确存在 `StcCodecControllerEncStl`。

教训：**项目自己的旧文档也要复核**，不能当事实直接引用。

## 2. 新证据（全部离线，`06_postboot2.bin`）

| # | 证据 | 位置 |
|---|---|---|
| E1 | 日志串 `StcCodecControllerEncStl State:%s -> %s`、`...AdjustState:%s -> %s` | file `+0x38114A` / `+0x381176`（VA `0x04FB114A/1176`，PA `0x84FB114A/1176`） |
| E2 | 状态名 `StcCodecStateOpened / Encoding / Stopping / Starting / EncEnd` | 同区域 `+0x3810xx..+0x3811xx` |
| E3 | **EncStl 类的 C++ 虚表**：`+0x361F70` 起为函数指针数组，`+0x361F60` 前有 RTTI 类型名尾（`C_BuffInfo*` 等） | file `+0x361F60..+0x36200` |
| E4 | 虚表里的析构函数已确认：`0x04E96FAC` / `0x04E97054`（ARM，`push {r4,lr}; str vtable; 释放 +0x68/+0x6C`） | VA `0x04E96FAC` / `0x04E97054` |
| E5 | EncStl 成员函数簇在 VA `0x04E96xxx..0x04E97xxx`（虚表其余槽位：`0x04E96938/0x04E96DEC/0x04E96B38/0x04E96C20/0x04E96A84/0x04E96A20/0x04E965A8/0x04E969E4/0x04E9657C/0x04E96508/0x04E96548/0x04E96968`） | 同上 |
| E6 | postboot2 1:1 载入 `0x84C30000`，MMU `0x80000000..0x8FFFFFFF` = Cached RWX → **插件可给 postboot2 打 RAM 补丁** | `postboot2-map.md` + `mmu_map.json` |
| E7 | program↔postboot2 IPC：`0x43D9A14` 填 `{0x5B,0x2C,id,arg2,arg1}` → `0x062D2778+slot*20` → post；静帧/ME 路径发 `0x2F026`(带指针 `0x0631CFE8`)/`0x2F009`/`0x2F015` | program `0x0438AC8C`、`0x04271F64`、`0x0438AAB0` |
| E8 | 句柄表 `0x062D2958`（6×0x610）、引用计数 `0x06313C18`、`ME_STATE 0x0631D8C0` 同在一块共享 RAM | 前序反汇编 |

## 3. 修正后的判断

- **不是“CPU 看不到像素”**：静帧编码由 postboot2 的 `EncStl` 驱动，它必然持有整帧缓冲。
- 可切入的三层（风险由低到高）：
  1. program 侧拦 IPC / 描述符（`0x43D9A14`、`0x04272486`）→ 拿每帧句柄；
  2. 解 `0x062D2958+idx*0x610` 记录的全部字段 → 找整帧平面地址/几何；
  3. 必要时给 postboot2 `EncStl` 打 RAM 补丁，在编码入口取缓冲。
- 风险：**首次跨组件**（以往只钩 program/postboot1），仍属可离线验证范畴。

## 4. 今日已完成的下一步（E3–E5）

- 通过字符串簇的字面量指针（`+0x361FE4..+0x362004` 指向 `0x04FB11xx`）找到 **C++ 虚表**，
  从而把 `EncStl` 的成员函数从“未知”缩小到 `0x04E96xxx` 一簇。

## 5. 紧接着要做

1. 在 `0x04E96xxx` 簇里找**接收帧/启动编码**的方法（特征：读 `[this+0x6x]` 成员、取缓冲指针、
   或调用 `0x43xxxx` 系列的 VCL/编码接口）。
2. 追 `0x2F026/0x2F009/0x2F015` 的 postboot2 接收端（消息分发器），看它把参数交给谁。
3. 拿到“整帧缓冲地址 + 宽高 + 格式”后，才进入合成方案与 FMEA；**在此之前不写卡、不实机**。

## 6. 红线不变

不刷 flash；不碰 `0x40000000`；FS 缓冲 `< 0x10000000`；`[0x06393CD0] |= 0x40` 永久禁用；
任何上机前必须过预检 + 仿真 + 用户确认。

## 7. 追加进展（同日第二轮）

### 7.1 找到静帧编码控制器所在的类与代码区
- 日志串 `Reserve YC Output MmlID=0x%x, DispAspect=0x%x` 由 **ARM 代码**在 VA `0x04E7ADF0` 引用
  （`movw r1,#0x1078; movt r1,#0x4fb` → `0x04FB1078`），所在函数 `0x04E7ADC0` 是该控制器的 **stop()**：
  检查 `[this+0x64]==5`、`[this+0x88]!=0` 后记录 YC 输出保留信息。
- 同类方法簇：`0x04E7A910/0x04E7A978/0x04E7AB30/0x04E7AB74/0x04E7AD2C/0x04E7ADC0`，
  以及 `0x04E96xxx` 一簇（含 `inputStream` `0x04E96C20`）。
- "YC Output"（亮度/色度输出）是**静帧**概念 → 该控制器即 `EncStl` 一族（与 EncMov 共用 STC 框架）。

### 7.2 抓到它的消息协议
- `0x04DCEFAC(handle, payload)`：`malloc(0x248)` → 填 `{−1, type=0xC, +8=0xC}` → `memcpy(+0x10, payload, 0x50)`
  → `0x4DCE10C(handle, msg)` 发送。
- `0x04DCEF34(handle)`：同样 `malloc(0x248)`，`type=0xE`，发送（释放/停止类消息）。
- → 控制器**不自己持有像素**：YC 缓冲通过消息向"编码器侧"申请，地址应在**回复消息**里返回。

### 7.3 下一步
1. 找 `0x4DCE10C` 的对端（消息分发器）与回复通道，抓"YC 缓冲申请回复"里的地址/尺寸字段。
2. 若回复里带地址 → 那就是整帧 YUV 缓冲，GND 合成有了落点。
3. 同时确认两次曝光（Q2）仍走同一控制器（每帧一次 open/input/stop）。

## 8. 第三轮：STC 消息框架与堆（阶段性结论）

### 8.1 找到消息分发器与跳转表
- `0x04DCE10C(handle, msg)`：`<handle+0x60>` 释放信号量 → `0x4DEC1C8(handle, 1)` 唤醒。
- **接收端分发器 `0x04DCE12C`**：取 `[msg+8]`（消息类型，0..0x1F），`ldrls pc,[pc,r5,lsl#2]` 跳转。
  跳转表（VA→处理函数）：type 0→`0x04DCE1D8`、1→`0x04DCE218`、2→`0x04DCE258`、3→`0x04DCE26C`、
  4→`0x04DCE2B0`、5→`0x04DCE30C`、6→`0x04DCE370`、7→`0x04DCE4A4`、8→`0x04DCE4F4`、9→`0x04DCE528`、
  10→`0x04DCE558`、11→`0x04DCE58C`、**12(0xC)→`0x04DCE5C0`**、13→`0x04DCE604`、**14(0xE)→`0x04DCE634`**、15→`0x04DCE664`。
- 0xC/0xE 处理函数把负载（`msg+0x10`，0x50 B）交给 `0x4DD91B8` / `0x4DD95F8` 等 worker。

### 8.2 堆
- `0x04DF5DA0(size)`：按大小选堆（`>0xFF` / `>0x2F` / 其它）→ 三个堆头在 `0x045D8E90/8E94/8E98` → `0x4DEDCBC` 分配。
  消息体（0x248 B）走大堆；**整帧 YC 缓冲另有大块分配路径（未定位）**。

### 8.3 阶段性结论（确切）
1. **不是"做不了"**：静帧编码控制器 `EncStl` 存在，帧缓冲经 STC 框架（`STC_BuffInfo`）传递，
   postboot2 在 `0x84C30000` 的 Cached RWX RAM 中 → 插件具备补丁能力。
2. **也不是"现在就能做"**：还差三件：
   - **A. STC_BuffInfo 字段级布局**（缓冲地址/宽高/stride/格式）——目前只到框架层（消息类型、0x50/0x6C B 结构、堆选择器）；
   - **B. 两次不同曝光**的控制点；
   - **C. 合成结果回写并让编码器采用**（时序 + 缓存一致性）。
3. **工作量/风险**：**月级**；首次跨组件（给 postboot2 打补丁）；失败可能死机（可拔电池恢复）；
   在 A/B/C 全部离线验证前，不写卡、不实机。

**下一步唯一入口：A —— 解 `STC_BuffInfo`。** 找到"缓冲地址 + 宽高 + 格式"字段，才能判断 B/C 的可行性。

## 9. **决定性证据：STC_BuffInfo 的 +8 就是 CPU 可访问的缓冲地址**（2026-12-22 第四轮）

### 9.1 `outputStream` 完整反汇编结论（VA `0x04EA8298`）
```
r2 = STC_BuffInfo*
[r2+0x04]  → 长度（累加进 [this+0x68] 的字节计数）
[r2+0x20]  → 字节标志（为 0 则直接返回）
[r2+0x08]  → 缓冲区地址（r5）
日志格式串（VA 0x04FB3CFC，file +0x383CFC）：
      "SYS_File_Replace(FH=0x%x, Buf=0x%x, Size=0x%x)"
调用：FH=[this+0x64]，Buf=[BuffInfo+8]，Size=累计值 → `0x4DF5D3C` 记录
随后发 type 0xD 消息（0x4DCEAA4），携带该指针
```

### 9.2 由此确定
1. **`STC_BuffInfo` 是"地址 + 长度"的 RAM 描述符**：`+4 = Size`、`+8 = Buf(地址)`、`+0x20 = 标志`。
2. **这个地址会直接进文件写入路径**（`SYS_File_Replace`），说明它是 **CPU 可访问的 RAM 地址**，不是只能给 DMA 用的抽象句柄。
3. **G95 的 MMU 是 1:1 恒等映射**（`mmu_map.json`：`0x00000000..0x0FFFFFFF` Cached RWX）：
   即使某处给的是"物理地址"，CPU 也能用同一 VA 直接读写。
4. 同一族接口 `inputStream(const StcInputInfo*, const STC_BuffInfo*)` 用同一个描述符结构
   → **输入侧（整帧 YUV）同样是 RAM 地址，CPU 可读写**。

### 9.3 **最终结论（确切）：GND 在 G95 上可以做**

| 判据 | 结论 | 证据 |
|---|---|---|
| 像素地址可达？ | **是** | `STC_BuffInfo+8` 进 `SYS_File_Replace(FH,Buf,Size)`；1:1 Cached RWX |
| 我们够得到？ | **是** | postboot2 在 `0x84C30000`，插件可写；`inputStream`/`outputStream` 是虚表方法，可打补丁 |
| 硬件支持多帧？ | 是（ME 引擎已实机跑 ND64） | 既有证据 |
| 剩余工作 | B 逐帧曝光、C 合成回写时序 | 工程问题，非原理障碍 |

**性质**：不是"参数级小改"，而是**跨组件工程**（首次给 postboot2 打 RAM 补丁），工作量以月计，
有死机风险（可拔电池恢复）。但**不是"做不了"**。

### 9.4 剩余风险（如实记录）
- 输入帧可能由"成像子系统"直接 DMA 到该地址、CPU 侧只写描述符；但地址仍是 RAM，
  **CPU 读写可行**，难点变成"时序/缓存一致性"而非"拿不到"。
- 逐帧改曝光未实测；合成回写需在 `inputStream` 前后精确插入。

## 10. 阶段 B 与几何字段（2026-12-22 第五轮）

### 10.1 STC_BuffInfo / YC 信息：已确认的字段
| 结构 | 字段 | 偏移 | 证据 |
|---|---|---|---|
| `STC_BuffInfo` | Size | `+0x04` | `outputStream 0x04EA8298`：`ldr r3,[r2,#4]` 累加进字节计数，并作为 `SYS_File_Replace(...,Size=)` 的 Size |
| `STC_BuffInfo` | **Buf（缓冲地址）** | `+0x08` | 同函数 `ldr r5,[r5,#8]` → 作为 `Buf=0x%x` 记录并随 type 0xD 消息下发 |
| `STC_BuffInfo` | 标志字节 | `+0x20` | `ldrb r2,[r5,#0x20]; cbz` 决定是否继续 |
| YC 分量信息 | `{Addr, Size, Width}` | 每分量 3 字段 | 格式串 VA `0x04FAF2A0`：`Y={Addr=0x%x, Size=0x%x, Width=%u}, C={Addr=0x%x, Size=0x%x, Width=%u}` |

**几何推导**：分量内 `Height = Size / Width`；**stride 未单列字段**（按紧凑打包，stride = Width）——这是当前唯一未证实的假设，
需实机/仿真数据校验（若 Stride≠Width，`Size/Width` 就不等于 Height，届时以实际缓冲内容为准）。

### 10.2 阶段 B：两次不同曝光——静态确认
1. **每张都走完整静帧拍摄**：ME 的每一张都经 `0x04271CF0`（wrapper）→ 静帧描述符构建（`0x04271D00..0x042724xx`）
   → `0x0438B192` 送入 ME 引擎；**描述符每次重新构建**，不是复用第一张的快照。
2. **曝光来自"实时设置"**：构建函数在调用时读取 `0x06323D60` / `0x0631F200` 等设置结构（`0x04271D4E/0x04271D5A`），
   并把结果写进描述符（如 `+0x720/+0x722` 等字段）。**未发现任何"把第一张曝光缓存给后续张"的代码**。
3. **ME 状态里没有曝光字段**：`ME_STATE 0x0631D8C0` 已知字段仅为 `+0:n`、`+4:active`、`+0x2C:auto_gain`、
   `+0x24/+0x28/+0x38` 等控制位；`0x0438B568` 的"自动增益"算的是**混合权重**（`1024/(2n)`、`2048n/(n+1)`），
   不是曝光补偿，且可关闭（`[ME_STATE+0x2C]=0`）。
4. **结论**：在 **M 档**（曝光由用户设定、无 AE 介入）下，**两次快门之间改写快门/光圈/ISO 设置 → 第二张必然按新值曝光**。
   这是结构性的（每次重建描述符、每次读实时设置），不是"可能"。

### 10.3 仍待实施（非原理问题）
- 找到"快门速度/ISO/曝光补偿"的具体 RAM 变量或 setter（用于在两张之间写入）；
- 合成算法（按行渐变，Y/C 分量分别处理）与 `inputStream` 前后插入时序；
- 缓存一致性（写完缓冲要 clean/invalidate）。

## 11. 阶段 C 第一步（曝光控制点）：**已找到，且是现成钩子**（2026-12-22 第六轮）

### 11.1 关键：Tv→积分行数的中枢 `0x04216F92`
- 函数 `0x04216F92(r0=快门时间, r1=设置结构指针)`：
  - `r0<0` 走 `0x04216F4A`，否则 `movw r1,#0x3E8; umull; lsrs #8` 做 ns 换算，
  - 然后 `bl 0x04216ECE`（ns → 传感器积分行数），
  - 末尾用 `[r1+0x30]`（上限行数）做钳位。
- **这个站点我们早已挂过钩**：v10.0「同步扫描」就是挂 `0x04216FB8`（`bl 0x04216ECE` 那条）来微调积分行数，
  已离线仿真 + 实机通过（`SSCAN_SITE_LINK=0x04216FB8`）。

### 11.2 结论：逐帧曝光不需要"设置变量"，直接在中枢改
- GND 第 2 张要在**同一场景**下压暗 N 档 → 只要在**那次曝光的 `0x04216F92` 入口把 r0（快门时间）乘以 2^N**
  （或等价地直接改写 `0x04216ECE` 的入参 = 积分行数 × 2^-N），后续行数计算、传感器读出全部沿用。
- 好处：
  1. **不用找/不用改相机菜单设置**（避免与 AE/界面状态打架）；
  2. 用的就是同步扫描已验证过的站点（同址、同模式、同 ABI）；
  3. 每张曝光独立生效（该函数每张拍摄都会走）。
- 注意：只改积分行数 = 只改"每张的曝光量"，光圈/ISO 不动；成片亮度差即为 GND 需要的"暗帧"。
  曝光时间变长时要注意手抖/运动（与真实 GND 同理），必要时配合三脚架或提高 ISO。

### 11.3 备选（若中枢方案受限）
- 设置结构基址 `0x05F81F10`；`0x04218250` 读 `[0x05F81F10+0x54]` 作为 `0x42160F8` 的输入（快门相关候选字段），
  但直接改设置会影响界面/Exif，优先级低于中枢方案。

### 11.4 阶段 C 第一步结论
**曝光控制点已定位且已有实机验证过的钩子**（`0x04216F92` / `0x04216FB8`）。
剩余工作全部属于"实现"：合成算法（按行渐变、Y/C 分量分别处理）、在 `inputStream` 前插入合成、
缓存一致性、stride 现场校验。

## 12. stride 校验 + 按行渐变合成参考实现（2026-12-22 第七轮）

### 12.1 stride 结论：**平面紧凑打包，stride = width**
- "Reserve YC Output"（type 0xC）消息构造点 `0x04E8139C..0x04E8140C`：
  - `vldr d16,[r5,#0x18]` → 只把**两个 32 位几何字**（+0x18/+0x1C）拷进负载；
  - 另一分支 payload = `{3, w0, w1}`（同样只有两个几何字）。
- **整条消息里没有任何 stride/行距字段** → 平面按 `Size = Width × Height` 紧凑打包。
- 与 `Height = Size / Width` 自洽。剩余风险：若成像引擎对宽度做了 16/32 字节对齐填充，Size 会大于 W×H；
  这一点在实机取到真实 (Addr, Size, Width) 后一次除法即可判定（`Size % Width == 0` 且商=已知高度 → 无填充）。

### 12.2 按行渐变合成：参考实现已落地并通过自测
- 新工具：`g95-tools/g95_gnd_blend.py`
  - 模型：`out = bright·m(y) + dark·(1-m(y))`，**不做亮度归一化**（GND 的本质是"按区域取两张不同曝光的像素"，
    不是把暗帧拉亮）；
  - 过渡带：soft=40%、medium=20%、hard=6% 画面高度；
  - 档位：GND2/GND4/GND8 = 1/2/3 档（仅作参数与合法性校验，合成本身是逐像素加权）；
  - 自测 17 项全 PASS（含过渡带形状、上下取帧、中心交叉淡化、边界越界、尺寸守卫）；
  - `--demo` 生成 `archive/experiments/gnd_demo/demo_{bright,dark,gnd}.pgm/.png`，已目视确认：
    上带取暗帧、下带取亮帧、中间平滑过渡（合成示例中的亮线是合成测试图的硬边造成的，真实连续场景不会出现）。
- 说明：这是 PC 参考实现；上机版要用 Thumb-2 重写（逐行、Y/C 分开），并放入 `inputStream` 前。

### 12.3 阶段 C 剩余
1. Thumb-2 版合成（按行、Y/C 分量、内联缓存友好）；
2. 在 `EncStl` 的 `inputStream` 前插入（取两帧句柄 → 合成 → 回写第二帧缓冲）；
3. 缓存一致性（`DCACHE_CLEAN` + 广播 `ICIALLUIS/BPIALLIS`，沿用本项目既有 raw cache 函数）；
4. 实机取真实 (Addr, Size, Width) 验证 stride 假设与格式（YUV420/422）。

## 13. 阶段 C-3：Thumb-2 合成已离线跑通 + 插入方案（2026-12-22 第八轮）

### 13.1 Thumb-2 合成函数：已构建并仿真对拍
- 新工具：`g95-tools/g95_gnd_blend_thumb_build.py`
  - Keystone 汇编 + Unicorn 执行，**56 条指令 / 140 字节**，无字面量池、无外部调用、无 NEON/VFP；
  - API：`r0=bright, r1=dark, r2=width, r3=height, [sp]=lo, [sp+4]=step_q16`；
    结果**原地写回 bright 平面**（8-bit 紧凑行）；
  - 设计：循环内**零除法**（`step_q16 = 65536/band` 由调用方一次性算好），逐行权重
    `m = clamp((y-lo)*step, 0, 0x10000)`，像素 `out = (b*m + d*(0x10000-m)) >> 16`。
- 自测 7 组（含边界在画面上方/下方、带宽为 0 的退化情形）与 Python 位精确模型**逐字节一致，全部 PASS**。
- 调试记录：① Keystone 0.9.2 不支持数字标签 `1f/1b` 与 `UDIV` → 改具名标签、除法外移；
  ② `bhi` 换成 **`bgt`**（`lo` 可能为负，必须用有符号比较）——这是自测抓到的真实缺陷。
- 性能估算：内层约 9 条指令/像素；4608×2592（Y）+ 半分辨率色度 ≈ 18 M 像素 → 约 **1.6 亿条指令**，
  A9 量级下 **0.3–0.5 s**，对静帧可接受（放在 ME 提示等待窗口里做，不阻塞快门响应）。

### 13.2 插入方案（设计定稿，待实现）

**总体流程（ME 双帧 → 我们合成 → 相机保存一张）**
1. 菜单开 GND：`ME_ON`、`ME_LIMIT=2`、**Auto Gain = OFF**（`[ME_STATE+0x2C]=0`）。
2. 第 1 张：正常曝光（亮帧）。
3. 第 2 张：在 `0x04216F92` 入口把 `r0`（快门时间）**×2^N**（N=1/2/3 对应 GND2/4/8），得到暗帧。
4. 第 2 张入库（`0x0438B192` 第二次被调用）后，两个乒乓描述符里各有一帧句柄：
   - 帧 A：`ME_STATE+0x78`，帧 B：`ME_STATE+0x78+0x868`；
   - 各取 `+0x71C` 句柄 → `0x434c920(handle)` 得记录 → 记录里取 YC 平面 `{Addr,Size,Width}`。
5. **在 ME 的 "Next/Exit" 提示等待窗口**里跑 Thumb-2 合成（bg 任务，不占快门路径）：
   把 A、B 的 Y 平面按行渐变混合，结果写回 **B**；色度平面同理（或直接取 B 的色度）。
6. 缓存：写完 B 平面后 `DCACHE_CLEAN`（raw `0x8434AF3C`，ARM 模式 `blx`），确保后续硬件编码读到新数据。
7. 强制 ME 混合权重为 `(acc=0, new=1.0)`（钩 `0x0438B568`，n==2 时改写入 `0x043BDC7E` 的两个 u16），
   使最终合成 = 我们写回的 B 帧。
8. Exit → 相机编码保存 = 带渐变减光的成片。

**为什么不直接让 ME 混合**：`0x043BDC7E` 只有两个**全局** u16 权重，无法按行变化（§6.5-2 已证）。

**风险与回退**
- 若第 4 步的句柄记录里取不到 YC 平面（或格式不是 8-bit 紧凑），退回"只改第二帧亮度曲线"不可行 → 方案判死；
- 若第 7 步权重接管失败，可改用"把合成结果写到 A、并把 B 完全覆盖为同内容"等变体；
- 全程可离线仿真（Unicorn 跑 Thumb-2 + 模拟句柄/记录）+ 单变量实机；不写卡不实机直到预检通过。

### 13.3 C-3 剩余（实现顺序）
1. `0x434c920` 记录里 YC 平面字段的真实偏移（用真机/仿真取一次）；
2. 把 Thumb-2 函数接进插件（菜单 GND 页 → 状态机 → 调函数）；
3. 钩 `0x0438B192`（拿两帧句柄）+ 钩 `0x0438B568`（改权重）；
4. 缓存一致性 + 预检 + 仿真 + 实机单变量。

## 14. 句柄记录的 YC 字段：**负结果**——记录里只有 64×48 缩略图（2026-12-22 第九轮）

### 14.1 记录里的"平面"到底是什么
- `0x434c9ce/0x434c9e6` 返回 `0x0712377C / 0x0722577C + idx*0x1800`，`0x1800 = 6144 B`；
- 使用它的 worker `0x043E28F0`（RAW 平面填充）完整反汇编后，结构是：
  ```
  u16 type(@0) / u16 w(@4)=0x40 / u16 h(@6)=0x30 / u8 shift(@0xC) / u16 *dst(@8)
  outer: r5 = 0..h-1
    inner: r1 = 0..w-1 : *dst++ = 从 0x7C023C00 抄一个 u16
  ```
  总像素 = 64 × 48 = 3072 个 **u16** = 6144 B —— 与 0x1800 槽大小**完全吻合**。
- → 记录 `+0x5DC/+0x5E0` 是 **64×48 的 u16 缩略图**，**不是整帧 YUV**。

### 14.2 其它候选也排除了
- 记录 `+0x5D4`：20 字节参数块（`0x434c95a` 写入、`0x434c99a` 另有 0x3C 块），内容是几何/参数，不含整帧地址
  （`0x04367980` 处把它写成单个 word；`0x042F419E` 只判空）。
- 描述符 `+0x5E8`：`0x434CBF0` 返回的是**全局变量** `[X+4]`，不是缓冲。
- → **program 侧的帧记录/描述符里没有整帧 YUV 地址**。

### 14.3 计划修正（重要）
原来打算"从 `0x0438B192` 拿两帧句柄 → 记录里取 YC 平面"，**这条路不成立**（记录只有缩略图）。
整帧 YUV 只能来自 postboot2 的 STC 输入路径：`inputStream(const StcInputInfo*, const STC_BuffInfo*)`
的那份 `STC_BuffInfo`（`+4=Size`、`+8=Buf`）。

**修正后的 C-3b 步骤**
1. 在 postboot2 里定位静帧编码控制器的 `inputStream` 实现（`0x04E96C20` 是 EncMov 族那份；
   静帧对应 `0x04E7AA3C` 一族），确认它拿到的 `STC_BuffInfo*` 指针参数；
2. 在插件里给该函数打 RAM 补丁（或钩其调用者），把每次输入的 `Buf/Size` 记下来；
3. 第 2 张时用第 1 张的 `Buf/Size` 与当前帧做渐变合成（Thumb-2 函数已就绪）；
4. 缓存一致性 + 权重接管（`0x0438B568`）后让相机保存。
5. 由于跨组件，必须先在 Unicorn 里用伪造的 BuffInfo 跑通"取指针→合成→回写"，再谈实机。

## 15. postboot2 静帧输入链 + 端到端离线验证（2026-12-22 第十轮）

### 15.1 静帧控制器的 inputStream 链
- 入口 `0x04E7AA3C`（`inputStream`）做状态检查（`[this+0x64]==2`、`[this+0x7C/7D/7E/7F]` 标志），
  然后 **`0x04E7AA7C: ldr r3,[r1,#0x10]` 判空**（`r1 = StcInputInfo*`），再 `bl 0x04E7A8E0(r4,r5,r6)`。
- `0x04E7A8E0`：`ldrb r3,[r2,#0x20]` —— **读 `STC_BuffInfo+0x20` 标志**；为 0 才继续；
  再用 `[r1+0x84]` 与 `[this+0x6C]+[this+0x78]` 比较进度。
- EncMov 同族 `0x04E96C20` 末尾把 **`r2`（STC_BuffInfo*）原样传给 codec 对象 `vtable+0xC`**
  （`r0=[this+0x68]`, `r1=StcInputInfo+0x10`, `r2=BuffInfo`）。

**结论（接受两个来源）**
| 字段 | 含义 | 证据 |
|---|---|---|
| `StcInputInfo + 0x10` | 输入帧来源指针（判空后使用） | 静帧 `0x04E7AA7C`、EncMov `0x04E96C20`(0x04E96D?前) |
| `STC_BuffInfo + 0x04/0x08` | Size / Buf（输出/继续流） | §9.1 |
| `STC_BuffInfo + 0x20` | 标志字节（0=继续） | §9.1 + `0x04E7A8E0` |

### 15.2 端到端离线验证：**PASS**
- 新工具 `g95-tools/g95_gnd_pipeline_sim.py`：
  - 把 **胶水 stub + Thumb-2 合成** 汇编成一体（75 条指令 / **176 字节**），
  - 伪造两个 `STC_BuffInfo`（`+4=Size, +8=Buf, +0x20=0`），胶水从 **`+8` 取 Buf**，
    调合成、**原地写回**，
  - 5 组尺寸/边界（含边界在顶部/底部）与整数参考模型**逐字节一致 → PIPELINE SIM PASS**。
- 调试记录：① Keystone 需要显式 `gnd_blend:` 标签；② 入口必须放在胶水（否则从合成函数中间进入）；
  ③ 伪造的 BuffInfo 不能重叠映射。

### 15.3 现在的完整链路（除实机外全部有离线证据）
```
第1张（正常曝光）
   ↓  program 静帧描述符 → postboot2 inputStream(StcInputInfo*, STC_BuffInfo*)
第2张（0x04216F92 入口把 Tv ×2^N → 暗帧）
   ↓  同一 inputStream 再次进入
合成：StcInputInfo+0x10 / BuffInfo+8 取两帧指针 → Thumb-2 渐变 → 写回
   ↓  DCACHE_CLEAN
编码 → 保存（必要时用 0x0438B568 把混合权重强制为 (0,1.0)）
```

### 15.4 仍待实机确认的两点（不影响可行性结论）
1. `StcInputInfo+0x10` 指向的是**像素**还是**描述符**（实机读一次即可判定）；
2. 平面格式（YUV420/422）与是否有宽度对齐填充（`Size % Width` 一次除法）。

## 16. 输入指针的真实来源：静态定位 + 真实代码 Unicorn 验证（2026-12-22 第十一轮）

### 16.1 真实 postboot2 代码运行结果（只读探针）
- 新工具 `g95-tools/g95_gnd_stc_input_probe.py`：把**真实 `06_postboot2.bin`** 载入 `0x04C30000`，
  伪造 `this/StcInputInfo/BuffInfo`，从 `0x04E7AA3C` 执行。
- 结果：**34 条指令后正常返回 r0=0**（走"未就绪"分支），
  **对 `StcInputInfo+0x10` 指向的页面访问次数 = 0**。
- → `0x04E7AA3C` 是**校验函数**（只判 `[info+0x10]` 非空、`BuffInfo+0x20` 标志），**不解引用输入指针**。

### 16.2 真正的数据路径在 `0x04E7B1B0`
反汇编其调用链（`0x04E7B3FC` 区）得到：
```
0x04E7B1B0(this=r0, info=r1, BuffInfo=r2)
   r6 = 0x4DEB528(info)          ; info -> 内部对象
   [r2+0x04]  = BuffInfo.Size     ; 累加进 [this+0x6C]（字节计数）
   [r6+0x0C]  = 另一长度           ; 累加进 [this+0x70]
   [r6+0x88]  = 字节标志
   ...
   0x04E7B414: r0=[this+0x68]     ; codec 对象
                r2=[r6+0x1C]       ; <<< 输入指针
                r1=r2
                blx [codec_vtable+0x14]
```
- → **交给 codec 的输入指针 = `0x4DEB528(info) + 0x1C`**；`+0x0C` 是配套长度。
- `StcInputInfo+0x10` 只是"有没有输入"的判空哨兵。

### 16.3 结论（静态闭环）
| 问题 | 答案 | 依据 |
|---|---|---|
| `StcInputInfo+0x10` 是像素还是描述符 | **都不是**——只做判空 | Unicorn 实跑（0 次访问） |
| 输入指针在哪 | `0x4DEB528(info) + 0x1C`，传给 codec `vtable+0x14` | `0x04E7B414..0x04E7B428` |
| 配套长度 | `+0x0C` | `0x04E7B220..0x04E7B264` |

### 16.4 剩下唯一未证项
`[r6+0x1C]` 指向的是**像素**还是**再一层描述符** + YUV 格式/宽度对齐——需要实机取一次真实值
（只读探针：在该点 dump 该指针前 64 字节与 `+0xC` 长度，即可一次性判定）。

## 17. 只读探针已构建并仿真通过（2026-12-22 第十二轮）

### 17.1 探针内容
- 工具：`g95-tools/g95_gnd_probe_build.py`（Keystone ARM + Unicorn 自测）
- 打点：postboot2 `0x04E7B414`（ARM）原始两条指令
  ```
  04E7B414  ldr r0,[r4,#0x68]
  04E7B418  ldr r2,[r6,#0x1c]
  ```
  替换为 8 字节跳转：`04f01fe500407d84`（`ldr pc,[pc,#-4]` + `0x847d4000`）
- Stub（124 字节，30 条 ARM 指令）：重放这两条原指令 → 记录
  - `[ring+0]` = `0x47504E31`（'GNP1'）
  - `[ring+4]` = 命中次数
  - `[ring+8]` = **`[r6+0x1C]` 指针值**
  - `[ring+0xC]` = **`[r6+0xC]` 长度**
  - `[ring+0x10..0x4F]` = 指针前 64 字节（仅当指针落在 `0x04000000..0x0FFFFFFF`）
  → 跳回 `0x04E7B41C`。
- **自测 PASS**：伪造 this/info/frame，运行 30 条指令后 ring = magic/count=1/ptr/len=1234，
  payload 64 字节逐字节一致。

### 17.2 实机运行步骤（需用户配合；只读，不改相机状态）
1. 把探针打成插件（loader + 在插件加载时写入 `0x04E7B414` 的 8 字节补丁 + 写 stub +
   `DCACHE_CLEAN` + 广播 `ICIALLUIS/BPIALLIS`），卡上替换 `G95LDR.BIN`。
2. 开机 → 回放一次（插件加载、打补丁）→ 拍一张照片（进入静帧编码，命中打点）。
3. 再按回放（插件侧把 ring 写到 `A:\GNDPROBE.BIN`，128 B）。
4. PC 读回 `GNDPROBE.BIN`：
   - `[+8]` 指针若落在 `0x04xxxxxx..0x0FFFFFFF` 且 `[+0x10]` 看起来是像素（非全 0/非结构体）→ 是像素；
   - `[+0xC]` 与已知画幅比对：`len ÷ width` 是否等于 height → 判定 stride/对齐。
5. 断电即恢复（补丁只在 RAM）。

### 17.3 说明
包装成可写卡插件（loader 集成 + ring 落盘）属于下一构建步骤，**需要用户同意写卡后执行**；
在任何上机前按项目规则先出预检 JSON（hook 站点原始字、目标地址、模式、ABI、首帧时序）。

## 18. 探针插件已打包（未写卡）：独立、带安全校验、可恢复（2026-12-22 第十三轮）

### 18.1 产物
- `archive/experiments/gnd_probe/G95LDR.BIN`：**1,536 B**，SHA-256 `ecd5e26ab2cfdf7f70244e80b1209c2d2d131a5004e126fab71b7ae6dbf82352`
- 生成器：`g95-tools/g95_gnd_probe_plugin_build.py`（**新文件**，未改任何既有 builder）
- 布局：header 0x20 / installer 0x20-0x9F / dump 0x200 / hook 0x340 / stub 0x400 / path 0x500

### 18.2 与既有代码的隔离（用户要求）
- 只新增文件：`g95-tools/g95_gnd_*.py`、`archive/experiments/gnd_probe/*`、`archive/experiments/gnd_demo/*`；
  既有 builder、快照、`firmware/stable-sd/` **均未改动**（按 mtime 核对）。
- 探针插件**不读取/不修改 NOVA 的状态区**；探针环放在 `0x847E0000`（镜像之外、插件窗口内）。
- 与 NOVA 互斥使用：卡上只放其一。

### 18.3 安全校验（防止误改）
installer 在打补丁前逐字节核对：
| 位置 | 期望原字 | 不匹配时 |
|---|---|---|
| postboot2 `0x04E7B414` | `0xE5940068` | **跳过**该补丁 |
| postboot2 `0x04E7B418` | `0xE596201C` | **跳过**该补丁 |
| program `0x842DAF82` | `0xFC51F7FF` | **跳过** hook |
只有全部匹配才写入；随后 D-Cache/I-Cache 刷新。

### 18.4 恢复
- 断电即恢复（补丁只在 RAM）。
- 换回 NOVA：从锁定快照拷回 `G95LDR.BIN`+`G95FONT.BIN`（成对），或用 `firmware/stable-sd/` v9.9。
- 详见 `archive/experiments/gnd_probe/RESTORE.md`。

### 18.5 运行步骤（用户手动，未执行）
回放一次（装补丁）→ 拍一张 → 再按回放 → 取 `A:\GNDPROBE.BIN` → 分析 `[+8]` 指针与 `[+0xC]` 长度。

## 19. 收尾定稿（2026-12-22 深夜）：离线可行、最后一环未证

### 19.1 实机尝试记录（五轮）
| 轮次 | 探针 SHA | 操作 | 结果 |
|---|---|---|---|
| 1 | ecd5e26a | 回放→拍照 | 照片 EXIF 00:47:45 早于写卡 00:48，未命中 |
| 2 | 18968ede | 回放→（以为菜单坏了）未拍照 | 无文件 |
| 3 | caedf836 | 回放 | **死机**，拔电池恢复 |
| 4 | b2543702（高别名） | 回放→拍照→回放 | 未死机，但无文件 |
| 5 | 3b4804eb（高别名 + 加载期早期落盘 + 最终落盘） | 回放 | **死机**，拔电池恢复；卡上无 `GNDPROBE.BIN` |

第 5 轮把“加载时写文件”单独加进来后立刻复现死机，而第 4 轮（同一高别名补丁、无加载期文件操作）
不死机 → 死因锁定为**插件安装器在加载上下文里做 FS 写**，不是补丁字本身。
记录：`research/evidence/incident_2026-12-22_gnd_probe_v5_freeze.json`。

### 19.2 离线已证（全部有证据）
- 静帧编码控制器 `EncStl` 存在；`STC_BuffInfo`：`+4=Size`、`+8=Buf`、`+0x20=标志`；
- 整帧输入指针路径：`f(info)+0x1C` 传给 codec `vtable+0x14`；`+0xC` 为长度；
- 逐帧曝光：`0x04216F92`（Tv→积分行数），`0x04216FB8` 为同步扫描已验证钩子；
- 合成：Thumb-2 版 56 指令/140 B，7 组对拍 PASS；胶水+合成 176 B 端到端 BuffInfo 仿真 PASS；
- **加载器仿真：真实 payload 接受并对插件执行**（`guard=0x600D0001`、`plugin[0]='G95P'`）；
- 安装器高别名离线仿真 PASS（低地址故意不映射）。

### 19.3 未证（唯一）
`[r6+0x1C]` 指向的是**像素本体**还是**再一层描述符**，以及 YUV 格式/行对齐。
五次实机均未取得 `GNDPROBE.BIN`；第 3/5 轮死机，第 5 轮把死因缩小到“加载期 FS 写”
（第 4 轮同一补丁、无加载期 FS 写，不死机）。

### 19.4 结论与建议
- **技术上可行**，但不是当前插件架构能安全落地的事：需要重写级别的跨组件集成，且没有安全的实机观测手段。
- **不继续在真机上试**。若将来继续：先在 QEMU/完整固件级仿真里建模 postboot2 的内存可见性，或改用完全不碰 postboot2 的观测路径。
- 相机已恢复 NOVA v13.9（`d10c8f2d…` + `3dc53104…`），卡可用。

## 20. 三问排查（2026-12-22 深夜，纯离线，按用户“全部查”）

### 20.1 有没有内置 HDR / 多帧合成模式可借？——没有
- 菜单 XML `archive/experiments/rootfs1_extract/etc__menuxml__MC381_allmenu.xml`（206,925 B）里
  `HDR` 出现 **0 次**；`ハイダイナミック`（High Dynamic）只属于**创意控制滤镜**
  （`title_crtv_ctrl_high_dynamic`），是单张调色，不是多次曝光合成。
- postboot5 里唯一 HDR 字样是 `NETMW_WLV_CAMINF_HDR_DISP_RANGE left/upper/right/lower`
  ——手机 App 中间件的显示范围信息，不是拍摄引擎。
- 菜单里有多帧相关项 `title_bracket_focus`（焦点包围）；多重曝光存在（Live ND 已用），
  但它是**等权叠加**，没有逐行渐变权重。
- 结论：**没有可借的 HDR 合成引擎**。GND 需要的“上亮下暗、逐行渐变混合”在固件里没有现成实现。

### 20.2 程序侧能不能拿到整帧？——拿不到（程序侧没有整帧）
- 程序侧图像对象在 `0x0639CFA4` / `0x0639F0B0`，每块约 `0x205C`（8.3 KB），
  只含参数区和 LUT section（`section = image + 0x14E4`，长 `0xB78`）；
  不含约 12 MB 的帧缓冲，也搜不到 4608×3456 / 4608×2592 等画幅尺寸常量
  （以 32-bit 字面量出现在 program 里为 0 次；此前扫到的都是指令流巧合）。
- program 里 `Stc` / `Spc` / `STC_` 字符串均为 **0 次** → 程序不直接调用 STC/SPC 编解码 API。
- 整帧指针只存在于 postboot2 的 STC 框架：`StcInputInfo+0x1C` → codec `vtable+0x14`。
  STC 类清单（postboot2 字符串）里有
  `StcRamControllerRead::open(const StcInputInfo*, const STC_BuffInfo*)`、
  `StcMediaControllerRead`、`StcRomControllerRead`、`StcCommControllerInput`
  ——输入源可以是 **RAM**/ROM/媒体，静帧最可能走 RAM → 缓冲大概率是 CPU 可访问的普通内存。
- 结论：**要拿整帧只能进 postboot2**；程序侧没有可借的地址。

### 20.3 有没有更安全的探针设计？——有（v6：两级、只读优先、零加载期文件操作）
- 死因回顾：第 5 轮加“加载时写文件”后死机；第 4 轮无加载期文件操作不死机 → **加载期 FS 写是红线**。
- v6a（只读探针，建议先做）：
  1. 加载时**只写自己的 RAM 环** `0x847E0000`，**不读也不写 postboot2**；
  2. 只在 program 侧 `0x842DAF82` 装 hook（NOVA 一直安全使用的同一个分发器），刷 cache；
  3. 下一次 UI 动作时 hook：无条件把环 + **现场读到的** `0x84E7B414` 8 字节、
     `0x842DAF82` 4 字节写入 `A:\GNDPROBE.BIN`，然后尾调原函数；
  4. 文件里同时有“安装标记 / 读回的原字 / 探针点是否命中”三项，
     一次就能区分：地址对不对、补丁能不能读写、静帧走没走这条路径。
- v6b（只有 v6a 取回文件且原字正确才做）：再把 0x84E7B414 换成跳转、记录 `[r6+0x1C]`。
- 若 v6a 仍取不回文件 → 连“program 侧读 postboot2 + UI 动作写文件”都不成立，GND 真机路线正式关闭。
- 离线验证方式：新文件 `g95_gnd_probe2_build.py`（不改旧 builder）+ Unicorn 仿真
  （安装器 → hook → FS 桩）+ 真实 loader 全链路 sim；通过后才谈写卡。

### 20.4 v6a 已构建并离线通过（2026-12-22 深夜）
- 产物：`archive/experiments/gnd_probe2/G95LDR.BIN`，1,536 B，
  SHA-256 `1dd77cba92a32f5dc44d7558388d87dda92904a57974aa434b8580256195bdab`。
- 门禁：`g95_addr.py` PASS；`g95_addr_lint.py` PASS。
- 插件仿真 `g95_gnd_probe2_sim.py` **PASS**：
  - 安装器零文件操作；ring magic/state/hook 原字/安装标志全对；
  - hook 先写 `GNDPROBE.BIN`（read_state=1），再读 postboot2 两字，再写
    `GNDPROBE2.BIN`（read_state=2，两字 = `E5940068` / `E596201C`）；
  - 第二次 UI 动作不重复写；尾调原分发器目标成立。
- 真实 loader 仿真 `g95_gnd_loader_sim.py` **PASS**：
  loader 接受插件，且安装器在 loader 上下文完整执行
  （ring `GNP2`/state=1/flags=1、hook 字 `FC51F7FF → F0BDF0F5`）。
- 快照：`archive/snapshots/2026-12-22_1dd77cba_gnd_probe2_readonly/`
  （builder/sim/loader sim/解析器/产物/报告/全部输出）。
- 使用说明：`archive/experiments/gnd_probe2/README.md`；日志解析
  `g95-tools/g95_gnd_probe2_log.py`（合成记录自测 PASS）。
- **未上机**：上机需用户明确同意；卡上仍是 NOVA v13.9。

## 21. 实机通道打通 + EncStl 入口证伪（2026-12-22 深夜，最终结论）

### 21.1 通道（已实机验证，可复用）
- key-scan 入口 `0x83F78EF6` 实机运行（v6c：`scans=3`、`mounts=2`；v6b：`scans=2256`）。
- 安装器写记录为实机验证过的 FS 时机；stub 清 loader guard（`0x847C0E00`）
  后，下次挂载会重新加载并**重写记录**（v6c 实机 `mounts=2` 成功）。
- 程序侧**能读** postboot2 代码页：v6c 实机读到 `0x84E7B414` =
  `0xE5940068`、`+4` = `0xE596201C`，与固件字节完全一致。
- 旧探针两次死机的真因已定位：`blx r12` 传 Thumb 偶数地址（切 ARM 执行 Thumb
  字节）；v6c/v6b 已改为正确的 Thumb `bl` / 带状态位的跳转，实机不再死机。

### 21.2 EncStl 证伪（关键负结果）
- v6b 在 `0x84E7B414` 写入 `ldr pc,[pc,#-4]; 0x847D0500`（逐字节校验后），
  key-scan 侧每次清 guard，保证下次挂载必写记录。
- 实机：拍 1 张 JPEG（`P1104654.JPG`，02:06，确认快门/编码完成）后，
  `GNDPROBE.BIN`：`mounts=279`（重载/落盘通道正常）、`key scans=2256`、
  `patch state=1`、`site=0xE51FF004`，但 **`probe hits = 0`**。
- 两种解释：
  1. `StcCodecControllerEncStl::inputStream`（`0x04E7B414`）**不是普通 JPEG
     拍照的编码入口**（更可能用于回放/转码/传输等其它 still 场景）；
  2. 或该代码在另一核/另一缓存域执行，installer 的 ICIALLUIS 广播对它不可见。
- 无论哪一种，**插件层无法可靠观测/改写静帧编码的输入**：
  - 若 (1)：真正的拍照编码路径未定位，且静态 xref 被回调表/间接调用打断；
  - 若 (2)：跨核补丁机制本身不可用。
- 追踪到程序侧图像分发器 `0x84070B3C`（live `0x8405C050` / still `0x8405C906`），
  它只传参数区指针/布尔，不携带整帧像素；整帧由 ISP/编码硬件链路持有。

### 21.3 最终结论
- **GND（拍摄期逐行渐变合成）在本项目“刷底座 + SD 插件”架构下不可行**。
  缺的不是算法（合成已离线跑通），而是**插件层拿不到拍摄前的整帧数据**；
  唯一发现的编码入口经实机证伪/不可见。
- 若将来一定要做，需要换层级：APU/Linux 侧（rootfs）或硬件/ISP 级改造，
  不属于当前插件框架，风险与工作量都远超现有项目边界。
- 替代方案：包围曝光 + 电脑后期合成（已有工作流），或物理渐变镜。

### 21.4 收尾状态
- 卡已恢复 NOVA v13.9：`G95LDR.BIN` `d10c8f2d…` + `G95FONT.BIN` `3dc53104…`；
  探针记录 `GNDPROBE.BIN` 已删除；flash 未动。
- 本轮资产（全部离线可重建）：
  - v6c 通道探针 `c8c3229c`（key-scan + mount flush）；
  - v6b 指针探针 `ddfc101d` / flush2 `4bc47525`；
  - 快照 `archive/snapshots/2026-12-22_*_gnd_probe*`。
- 可复用成果：key-scan 触发 + guard 清除 + 下次挂载落盘 + 跨组件只读，
  这四项以后做其它诊断探针可直接用。
