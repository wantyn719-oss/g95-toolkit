# 钩子安装语义与自证：install=1 但站点字是原厂字（2026-12-13）

构建：`archive/experiments/menu_draw/G95LDR.BIN`，SHA-256
`c323e9a97c3595fc83e2a61ffae101c09eff8247ed4065aebf2f6f53b62bdbdc`，
76,032 B（`0x12900`）。installer 996 B / key stub 404 B / sync 336 B /
close reporter 108 B。状态区 `0x847C0D00`，**224 B（`0xE0`）**，tail magic `MND1`。
预检报告 `research/preflight/menu_draw_24look_2026-12-13d.json`：
**136 项检查，136 个不同名字**。

> **未上机**。相机、SD 卡、flash 均未触碰，没有运行 `g95_sdcard.py` /
> `g95_native.py` / `g95_policy_probe.py`；本文件只记录离线静态调查、构建与六道门禁。
> 本次**没有**推翻任何既有实机事实；`firmware/dumps/hwlogs/`、`incident_*.json` 均未修改。

---

## 0. 结论摘要（先给答案）

1. **没有"安装失败"。** 本次日志（`fde240d9…`，196 B）里
   `S_SITE / S_FSITE / S_CSITE` 是安装器**在写入之前**读到的原厂字，而
   `S_INSTALL / S_FINST / S_CINST` 是**写入之后**置位的"补丁分支已走"标志。
   两者语义不同，所以"install=1 + 站点字是原厂值"并不矛盾——它只说明
   "读到的确是原厂字，于是补丁被执行了"，**并不能说明补丁在内存/取指路径上生效**。
   `S_SITE` 的拷贝点在 `0x847d015e`（`str.w r8,[r5,#0x2c]`），
   写入点在 `0x847d019e`（`str r1,[r4]`），`S_INSTALL` 在 `0x847d01ac`。
2. **`S_SCANS/S_HITS/S_SETTLE/S_SWAPS` 全为 0 也不是"钩子没被调用"的证据**：
   这条日志是**本次开机第 1 次安装**（`S_SERIAL=1`、`S_DMAGIC` 刚写）在
   **安装器尾部**写出的快照，写盘时任何钩子都还没有机会跑。
   对照 test3（`e682c067`）的 140 B 日志：那条是**第 2 次安装**
   （`S_SERIAL=2`）写的，于是带了累计计数（`S_SCANS=2548`）和**写后**站点字
   （`S_SITE=0xDBE3F057`）——那正是第 1 次安装写入的字，
   **反证第 1 次安装的 store 确实落在了同一块内存上**。
3. **真正的缺陷是"可观测性"，不是补丁机制**：
   - `S_INSTALL…` 来自"分支是否被走"，不是"字是否真的是我们的"；
   - 日志只在安装时写一次，于是安装后的整段行为在卡上完全不可见；
   - 项目至今唯一被实机证明"写入后真的执行"的代码是**新写进去的跳板**
     （`0x847C0F00/0x847C0F40`，test3 的 `S_LUTSAVED=1`），
     **从来没有**证明过"改写一条已经被执行过、已在 I-cache 里的程序行"这条路。
     而 key/funnel/consumer 三个站点恰好都属于后者。
4. 因此本次修复做两件事：**(a) 写后回读自证**（同步后读一次、再用固件自己的
   raw D-cache clean+invalidate 后读一次，`S_INSTALL…` 只由"内存里的字是不是我们的"
   决定）；**(b) 一次性的安装后验证重载**（加载窗口释放的那一次 key-scan
   清一次 guard → payload 重装 → installer 把 `S_HITS≥1` 写进卡），
   让下一次日志能区分"补丁没生效"和"钩子跑了但菜单逻辑有问题"。
5. **功能失败（无菜单）本次仍未定位**，且**用当前日志无法定位**——这正是 (4)
   要解决的问题。已知事实只有：test4 只发生过 1 次安装 ⇒ 期间没有任何 close
   ⇒ 菜单从未被关闭（也从未被打开到能被关闭）。

---

## 1. prior-art（第 0 条铁律，先于任何 G95 结论）

| 项 | 内容 |
|---|---|
| library | `frxncyyy/nova`（G85/GX80，本仓库 `third_party/repos/nova`） |
| file/func ① | `developer/src/tramp.S` + `fw.c` 的 `key_tramp` / `key_after` |
| what ① | key-scan 里先调原扫描，再只做"读状态/置标志"；重活（FS/UI/配置）留给任务上下文 |
| g95_counter ① | `0x83F78EF6` 只读钩子 → stub（`bl 0x840F0C02` 原扫描在前）；关闭只写 `STATE_VA`+guard（纯 RAM） |
| same ① | 同一约束：key-scan 上下文不做 FS；不写 `ks` |
| differ ① | NOVA 用队列推事件；G95 用"RAM 标志 + 清 guard ⇒ 下一轮 UI 重载 ⇒ installer 落盘"（本项目 `68eb2f0a…` 底座的既有机制） |
| verify ① | `incident_2026-12-10_engine_from_keyloop_hang.json`；本版 audit/preflight 仍断言 close/stub/swap 不引用任何 FS/cache/log 目标 |
| file/func ② | `developer/src/disp.c:166-181`（`eglWaitClient` 排空后才做显示动作） |
| what ② | 热路径（swap/EGL）只做最小状态改动 |
| g95_counter ② | swap 入口只 `S_SWAPS++`，hold cap 只写 `S_CREASON=3` |
| same ② | `S_KSW/S_KMEM/S_FSW/S_FMEM/S_CSW/S_CMEM/S_RELOG` 全部在 installer/UI 上下文写；hot path 一个字节没加 |
| differ ② | G95 的"验证"没有队列可回传，只能靠 guard 重载 + installer 落盘 |
| verify ② | audit `key-scan context OK: stub and swap reach no FS/cache/log target`；sim `verify reload: disarming asks for one reload, never a second` |
| file/func ③ | **no prior art**：NOVA 没有"安装器自证钩子字"的对应物（`NOVA.RUN` 是启动标记，不是回读校验）。检索词：`verify`、`readback`、`checksum hook`、`patch confirm`，`third_party/repos/nova/developer/src/*` 无命中 |
| what ③ | G95 自己的模式：写后回读 + 用固件自己的 raw cache 函数落盘/失效 |
| differ ③ | 新增"pre-write / post-sync / post-flush 三视图"，NOVA 无对应 |
| verify ③ | audit `installer OK: hook sites verified after sync (pre/post/memory reads)`、`cache OK: firmware raw dcache/icache helpers used, addresses resolved`；sim `installer: unpatched site reports install 0 from the read-back` |
| file/func ④ | `developer/src/plat.h` / 各 port 的 `hook_swap`（GX9 `port/gx9/hookdraw`） |
| what ④ | 4 字节站点替换后必须"刷 I-side"才能指望新指令被执行 |
| g95_counter ④ | `research/map/g95-swap-hook-static.md`：G95 funnel `0x048DE41E`，补丁点 `0x048DE420`；调用者 `0x0483788C` `bl 0x48de41e`（本次复核） |
| same ④ | 同一套"替换 + 刷 cache"协议 |
| differ ④ | G95 的 I-side 刷此前只有自写 MCR（`c7,c1,0` = ICIALLUIS）与 NOVA 的一致性论证，**没有**"改写过热行"的实机证据；本版改为同时调用固件自己的 `0x044CB110` |
| verify ④ | audit 从 `program.bin` 读 `0x044CB110` 前 4 字节 = `04e02de5`（`str lr,[sp,#-4]!`，ARM）、`0x044CAF3C` 前 4 字节 = `f0432de9`（`push {r4-r8,sb,lr}`，ARM）；preflight `installer_firmware_cache_helpers` |

---

## 2. A：逐项结论（每条都带反汇编/字节证据）

证据来源：`archive/experiments/menu_draw/G95LDR.BIN`（本次构建，installer 段
`0x847D0020..`）、`firmware/decoded/03_program.bin`、`05_postboot1.bin`、
`firmware/dumps/hwlogs/G95DRAW_2026-12-13_test4_card_fde240d9.bin`（196 B，
SHA `95210360…`）、`G95DRAW_2026-12-13_test3_card_e682c067.bin`（140 B，
SHA `8f69535d…`）。旧构建 `fde240d9…` 的反汇编与本次构建在 `0x847D0020..0x847D030A` 上逐条相同
（本次改动从 `0x847D030C` 的 `bl SYNC` 开始），所以下面这些地址对**两次测试都成立**。

### A1 写入的机器码 / 目标地址 vs 定义值

| 站点 | 常量（由 `g95_addr.py` 推导） | 写入字 | capstone 在**站点地址**上译码 | 结论 |
|---|---|---|---|---|
| key scan | `KEYSCAN_SITE=A.program_link_to_runtime(0x040F8EF6)=0x83F78EF6` | `0xDBE3F057` | `83f78ef6  bl #0x847d06c0` | = `STUB_VA` ✅ |
| funnel | `FUNNEL_SITE=A.postboot_common_to_runtime(0x048DE420)=0x848DE420` | `0xBAAEF6F2` | `848de420  b.w #0x847d0980` | = `TRAMP_VA` ✅ |
| consumer | `CONSUMER_HOOK=A.program_link_to_runtime(0x042D114E)=0x8415114E` | `0xB7D7F27F` | `8415114e  b.w #0x847d1100` | = `CONSUMER_VA` ✅ |
| live LUT | `0x8405C506` | `0xF4FBF364` | `8405c506  bl #0x847c0f00` | ✅ |
| still LUT | `0x8405C99E` | `0xB2CFF364` | `8405c99e  b.w #0x847c0f40` | ✅ |

写入序列（`G95LDR.BIN` 实际字节）：

```
847d014a  48f6f664   movw r4, #0x8ef6        ; r4 = 0x83F78EF6
847d014e  c8f2f734   movt r4, #0x83f7
847d0152  d4f80080   ldr.w r8, [r4]          ; 站点字
847d0156  movw r5,#0xd00 / 847d015a movt r5,#0x847c
847d015e  c5f82c80   str.w r8, [r5, #0x2c]   ; S_SITE = 读到的字（写之前！）
847d016c  8845       cmp r8, r1              ; r1 = 0xFE84F177 (KEYSCAN_ORIG)
847d016e  12d0       beq #0x847d0196
...
847d0196  4ff25701   movw r1, #0xf057
847d019a  cdf6e331   movt r1, #0xdbe3        ; r1 = 0xDBE3F057
847d019e  2160       str r1, [r4]            ; <== 真正的补丁写入
847d01a0  47f00107   orr r7, r7, #1
847d01a4  movw r5,#0xd00 / 847d01a8 movt r5,#0x847c
847d01ac  2f63       str r7, [r5, #0x30]     ; S_INSTALL = 1
```

- **写入地址 = 读回地址**：同一寄存器 `r4`，在 `0x847d014a/014e` 装站点地址，
  `0x847d0152` 读、`0x847d019e` 写，中间没有任何 `r4` 重装。
- 本次日志 `S_SITE = 0xFE84F177` 与 `03_program.bin` 文件偏移
  `0xF8EF6` 处的字**逐字节相等**（`77 f1 84 fe`），说明读到的确实是
  program 的原始指令字，安装器走的是"识别到原厂字 → 补丁"这条分支。
- funnel：`0x847d01ae movw r4,#0xe420 / 0x847d01b2 movt r4,#0x848d`，
  `0x847d01c2 str.w r8,[r5,#0x58]`(S_FSITE)，`0x847d01ea str r1,[r4]`
  （`0xBAAEF6F2`），`0x847d01f8 str.w sb,[r5,#0x5c]`(S_FINST=1)。
- consumer：`0x847d0200 movt r4,#0x8415` → `0x8415114E`，
  `0x847d0210 str.w r8,[r5,#0x70]`(S_CSITE)，`0x847d0238 str r1,[r4]`
  （`0xB7D7F27F`），`0x847d0246 str.w sb,[r5,#0x74]`(S_CINST=1)。
- 站点地址与固件字节的对应关系（不是自证，是读原始镜像）：
  `03_program.bin[0xF8EF6]=0xFE84F177`、`[0x2D114E]=0x41F0E92D`；
  `05_postboot1.bin[0xEE420]=0x3A14B570`；funnel 的唯一调用者
  `05_postboot1.bin` link `0x0483788C: bl 0x48de41e`（byte dump：
  `a6f0c7fd`），也就是说 `0x848DE420`（`push {r4,r5,r6,lr}`）确实在
  执行路径上，补丁点没有偏 2 字节。

### A2 三个标志在写入前还是写入后置 1？读回顺序如何？

**都在写入之后。** 三个分支都是"`str` 站点 ← 我们的字"紧接
"`orr r7/r9/sb, #1`"，然后才写 `S_INSTALL/S_FINST/S_CINST`：

| 站点 | store | 置标志 | 写状态 |
|---|---|---|---|
| key | `0x847d019e` | `0x847d01a0 orr r7,#1` | `0x847d01ac` |
| funnel | `0x847d01ea` | `0x847d01ec movs.w sb,#1` | `0x847d01f8` |
| consumer | `0x847d0238` | `0x847d023a movs.w sb,#1` | `0x847d0246` |

所以 `S_INSTALL=1` 只能推出"store 指令执行过"，**推不出**"store 落在
CPU 取指会看到的那份内存里"，更推不出"取指路径已经刷新"。
这正是本次要补的一层（见 §3.1）。

### A3 写入是否有条件短路？test4 走的是哪条分支？

有，是"站点字白名单"：

```
847d016c cmp r8, 0xFE84F177 ; 原厂字            -> beq patch
847d0178 cmp r8, 0xDAE3F057 ; 24 合 1 旧跳板字   -> beq patch
847d0184 cmp r8, 0xDB03F057 ; 更早的旧跳板字     -> beq patch
847d0190 cmp r8, 0xDBE3F057 ; 我们自己的字       -> beq patch
847d0194 b 0x847d01a4       ; 其它一律不写，S_INSTALL=0
```

test4 的 `S_SITE = 0xFE84F177` 命中**第一项**，所以走 `ks_patch`
并在 `0x847d019e` 写入；`S_INSTALL=1` 与之一致。没有"读回原厂字却报 1
却不写"的路径——`orr r7,#1` 只有 `ks_patch` 一条。funnel/consumer 同构
（`0x847d01d2` / `0x847d0220` 命中原厂字）。

### A4 `S_SITE` 是"读回的"还是"写完之后的"？日志拷贝在什么位置？

- `S_SITE/S_FSITE/S_CSITE` = **写入之前**读到的字（`0x847d015e` /
  `0x847d01c2` / `0x847d0210`）。
- 日志内容 = 状态区的一份拷贝，发生在**安装器最尾部**：
  `0x847d03ca..0x847d03ec`（`copy_state`，56 字 = `0xE0`）→
  `0x847d03fa bl 0x847d0440`（LOG，FS 写 `A:\G95DRAW.BIN`）。
  也就是说日志**携带的是 pre-write 的站点字 + 安装瞬间的计数**。
- 由此，"install=1 且站点字是原厂值"必然同时出现，**这是设计的必然结果**，
  不是异常。旧版把 `S_SITE` 当"安装证据"读，才产生了本次的疑问。

### A5 `S_SERIAL=1` vs `2`：是否存在"第一次不装、第二次才装"的短路？

不存在这种短路。差异只来自**安装次数**，而安装次数由 payload 的 guard 决定：

从**已刷底座** `artifacts/base/postboot1_probe/G95__V13.bin` 的 program 组件解出
（CPU 地址 `0x047C0800`，runtime `0x847C0800`）：

```
047c082c  movw r0,#0xe00 / 047c0830 movt r0,#0x847c   ; guard
047c0834  0168       ldr r1,[r0]
047c0836  0b0c       lsrs r3,r1,#0x10                 ; 高 16 位
047c0838  46f20d02   movw r2,#0x600d
047c083c  9342       cmp r3,r2
047c083e  04d1       bne #0x47c084a                    ; 不是 0x600D -> 继续装载
047c0840  11f0010f   tst.w r1,#1
047c0844  00d0       beq #0x47c0848                    ; 0x600D0000 -> 重装
047c0846  52e1       b #0x47c0aee                      ; 0x600D0001 -> 什么都不做
```

- 装载成功即写 `0x600D0001`，**此后不再装载**；只有 guard 被清 0 才会再装载。
- 2026-12-13 的两条日志：test3 `S_SERIAL=2` = 期间发生过**一次 guard 清零**
  （close reporter `0x847d0ce8 str r0,[r5]`，只有"菜单开着且 Playback 上升沿"
  或"SET 关闭"才会走到）；test4 `S_SERIAL=1` = 一次都没清。
- 因此"第一次装不上、第二次才装"不成立：两次安装写的是**同一个字**
  （`0x847d0196..0x847d019e` 是常量），第二次只是把第一次的结果读出来
  （`S_SITE=0xDBE3F057`）并写进日志。**这反过来证明第一次的 store 生效了。**

### A6 是否"写入了但被后续逻辑还原"？

逐段核对（都在 installer 开头，**都早于**三个站点的写入）：

```
847d0026..847d0044  cl_live : [0x8405C506] 0xF4FBF364 -> 0xFB37F7FF
847d0046..847d0064  cl_still: [0x8405C99E] 0xB2CFF364 -> 0xB8EBF7FF
847d0066..847d0090  cl_ui   : [0x847F0034] 0xFFA4F7D0/0xFF64F7D0 -> 0x22149905
847d0092..847d00bc  cl_ev   : [0x842DAF82] 0xF28DF0F5/0xF2BDF0F5 -> 0xFC51F7FF
847d00be..847d0124  状态初始化（magic/清零/FLAGS/SERIAL）
847d0128..847d0148  加载窗口播种（PREV/ARMED）——早于钩子
847d014a..          三个站点的读/写
```

- 四个还原块的**四个站点**（live / still / UI / event）与
  key/funnel/consumer **没有交集**；还原条件只匹配"旧跳板字"，
  test4 的 `S_SITE/S_FSITE/S_CSITE` 全是原厂字，四个块一个都没命中
  （否则 `S_SITE` 不可能是原厂字）。
- 之后没有任何代码再写这三个站点：整个插件里对 `0x83F78EF6`
  的 `movw r4,#0x8ef6` 只出现在 installer（写）与 sync（clean 区间参数）两处；
  sync 只调 `DCACHE_CLEAN(addr,len)`，不写站点。
- 结论：**不存在"写入后又被还原"的路径**。

### A7 那么 test4 到底发生了什么（能说/不能说）

能说：

1. 本次开机**只发生了一次安装**（`S_SERIAL=1`，`S_DMAGIC` 是本次写的），
   该安装把三个站点从原厂字改写成本插件的钩子字，并把状态（196 B 的
   pre-write 视图）写到了卡上。
2. 整段 `S_HITS/S_SCANS/S_SETTLE/S_SWAPS/S_DRAWS = 0` 是**安装瞬间**的值，
   对安装之后的行为**零信息量**。
3. 期间**没有发生 close**（否则会有第 2 次安装、`S_SERIAL=2`、覆盖日志）。
   结合 close 的两条触发条件（菜单开着+Playback 上升沿 / 菜单开着+SET），
   可推出**菜单从未处于"开着"的状态**。

不能说（当前二进制无法区分）：

- (a) key 钩子根本没被执行（取指路径仍是原厂指令）；
- (b) key 钩子执行了，但 AF/AE 的上升沿被 armed 窗口/`ks` 位吞掉，菜单没开；
- (c) 菜单打开了，但 funnel 从未执行（`S_SETTLE` 在第 1 次安装时被清零，
      直到进程结束都没机会再写）或 60 帧没到，所以一帧没画。

---

## 3. B：改动

### 3.1 installer：写后回读自证（`build_installer()`）

新增序列（构建后实际字节，`0x847d030c..0x847d03b0`）：

```
847d030c  bl #0x847d0500            ; SYNC（每区间 D-cache clean + I-cache 刷）
847d0310  movw r5,#0xd00 / movt r5,#0x847c
847d0318  movw r4,#0x8ef6 / movt r4,#0x83f7 ; ldr r0,[r4]
847d0322  str.w r0,[r5,#0xc0]       ; S_KSW  = 同步后的 key 站点字（D 侧视图）
847d0326  movw r4,#0xe420 / movt r4,#0x848d ; ldr r0,[r4]
847d0330  str.w r0,[r5,#0xc8]       ; S_FSW
847d0334  movw r4,#0x114e / movt r4,#0x8415 ; ldr r0,[r4]
847d033e  str.w r0,[r5,#0xd0]       ; S_CSW
847d0342  movw ip,#0xaf3c / movt ip,#0x8434 ; blx ip    <== 固件 0x044CAF3C
847d034c.. 再次读三个站点
847d0356  str.w r0,[r5,#0xc4]       ; S_KMEM = 只能来自内存的值
847d035a  movw r1,#0xf057 / movt r1,#0xdbe3 ; cmp r0,r1
847d0366  movs r0,#1 / b ... / 0020 movs r0,#0
847d036c  str r0,[r5,#0x30]         ; S_INSTALL = (S_KMEM == 我们的字)
847d036e.. 同样处理 funnel（S_FMEM 0xcc / S_FINST 0x5c）
847d0390.. 同样处理 consumer（S_CMEM 0xd4 / S_CINST 0x74）
```

- `S_INSTALL/S_FINST/S_CINST` 现在**只由回读决定**：站点字是原厂字 →
  只可能是"没写成功"→ 0；站点字已是我们的 → 1（重装时也如实为 1，
  顺带修掉了旧版"重装 install=0"的诊断失真）。
- 回读分两段：第一段在 `SYNC`（含每区间 `DCACHE_CLEAN`）之后，第二段在
  **固件自己的 raw D-cache clean+invalidate**（`0x044CAF3C`）之后，
  所以 `S_*MEM` 不可能是"脏行回读"的假象。两段的差异本身也是证据：
  若 `S_*SW` 是我们的而 `S_*MEM` 不是，就说明 clean 没落到内存。
- 负控（sim）：把 funnel 站点种成 `0xDEADBEEF` → `S_FINST=0`
  而 `S_INSTALL=1`（`installer: unpatched site reports install 0 from the read-back`）。

### 3.2 sync：同时用固件自己的 I-cache 刷（`build_sync()`）

```
847d063a  movw ip,#0x940 / 847d063e movt ip,#0x847d ; blx ip   ; 原有 NOVA 风格 helper
847d0644  movw ip,#0xb110 / 847d0648 movt ip,#0x8434 ; blx ip  ; 固件 0x044CB110
847d064e  pop {r4,r5,r6,r7,pc}
```

理由：`0x044CB110` 是 loader 在跳进"刚从卡读进 RAM 的插件代码"前用的同一个
函数（`str lr,[sp,#-4]!; sub sp,#0xc; mcr c7,c5,0; mcr c7,c5,6; dsb; isb`），
是**被底座实机验证过能让新写入代码执行**的那条路径。原来的 helper 用
`c7,c1,0`（ICIALLUIS），在 G95 上只能靠"trampoline 能跑"间接佐证——
而 trampoline 是**从没进过 I-cache 的新代码**，证明不了"改写过热行"。
两条都走，任何一种编码无效都不至于单独决定成败；地址全部经
`g95_addr.program_link_to_runtime()`，preflight 再从 `program.bin` 核前 4 字节。

### 3.3 key stub：一次性"安装后验证重载"（`build_stub()`）

```
847d0728  ldr.w r1,[r3,#0x8c] / str.w r1,[r3,#0xbc]   ; S_RELARM = S_SWAPS
847d0730  movs r1,#0 / str.w r1,[r3,#0x88]            ; ARMED = 0（释放）
847d0736  ldr.w r1,[r3,#0xd8]                          ; S_RELOG
847d073a  41b9       cbnz r1, #0x847d074e              ; 已经要过一次 -> 跳过
847d073c  movs r1,#1 / str.w r1,[r3,#0xd8]             ; 只此一次
847d0742  movw r1,#0xe00 / movt r1,#0x847c / movs r0,#0 / str r0,[r1]  ; guard=0
```

- 纯 RAM（与 close 清同一个 guard），audit/preflight 的
  "key-scan 上下文不得引用 FS/cache/log 目标"扫描仍然 PASS。
- 语义：加载窗口释放的那一次扫描**必然**经过 stub 入口（`S_HITS++` 在
  armed 判断之前），所以它清 guard ⇒ payload 立刻重装 ⇒ installer 把
  `S_HITS≥1` 写进卡。**下一次日志就能证明"补丁的站点真的执行了"**。
- 防环：`S_RELOG` 在**受 magic 保护的诊断尾部**，重装不清；
  只有整个尾部被判定"不是我们的"（开机后 RAM 是映像字节）才会重新为 0。
- 开关：`G95_MENU_VERIFY_RELOAD=0` 时 installer 在 `diag_ok` 之后写
  `S_RELOG=1`，stub 永不触发（stub 代码形状不变，断言不变）。

### 3.4 状态布局（`0xC4 → 0xE0`）

| 偏移 | 字段 | 说明 |
|---|---|---|
| `0xB0..0xBF` | `S_CREASON/S_LOGKIND/S_CLOSELOG/S_RELARM` | 不变 |
| `0xC0` | `S_KSW` | key 站点字，SYNC 之后读 |
| `0xC4` | `S_KMEM` | key 站点字，D-cache flush 之后读（=内存） |
| `0xC8/0xCC` | `S_FSW/S_FMEM` | funnel 同上 |
| `0xD0/0xD4` | `S_CSW/S_CMEM` | consumer 同上 |
| `0xD8` | `S_RELOG` | 一次性验证重载已请求 |
| `0xDC` | `S_DMAGIC` | `'MND1'` |
| `0xE0` | end | `0x847C0D00+0xE0 = 0x847C0DE0 < guard 0x847C0E00`，余 `0x20` |

体清零仍为 34 字（`0x04..0x8B`），尾部清零 20 字（`0x8C..0xDB`），
都从布局推导（`S_SWAPS//4-1`、`(S_DMAGIC-S_SWAPS)//4`）。

### 3.5 日志时机（`build_installer()` 尾部顺序）

旧：`补丁 → copy_state → bl LOG → bl SYNC`
新：`补丁 → bl SYNC → 回读/刷/回读/定标志 → copy_state → bl LOG`

理由：让"写到卡上的东西"就是"验证过的东西"。这是**加强**（旧顺序下
日志里的站点字永远是 pre-write，且没有内存视图）。audit/preflight 的
`sync_at < kind_load < kind_store < log_at` 已相应改写并加了注释。

### 3.6 改动文件清单

| 文件 | 行 | 改了什么 / 为什么 |
|---|---|---|
| `g95-tools/g95_menu_draw_build.py` | 78-80 | `INST_MAX = LOG_OFF - INST_OFF`：上限由布局推导（installer 增长到 996 B） |
| 同上 | 289 | `STATE_BYTES 0xC4 → 0xE0`（新增 7 个字段） |
| 同上 | 306 | 新增 `VERIFY_RELOAD`（`G95_MENU_VERIFY_RELOAD`，默认 1） |
| 同上 | 374-381 | 新状态字段 `S_KSW..S_RELOG`，`S_DMAGIC 0xC0 → 0xDC` |
| 同上 | 396-397 | `DCACHE_FLUSH`/`ICACHE_INV`（`g95_addr` 推导，固件 raw 函数） |
| 同上 | 437-455 | stub：释放时一次性请求验证重载 |
| 同上 | 1050-1066 | sync 末尾追加固件 I-cache 刷 |
| 同上 | 1239-1275 | installer：SYNC 前移 + 三站点三视图回读 + 标志由回读决定 |
| 同上 | 1288-1299 | installer 尾部去掉重复 SYNC，BL 顺序改为 `[SYNC, LOG]` |
| 同上 | 1130-1135 | `diag_ok` 后按开关 park `S_RELOG` |
| 同上 | 1493-1501 | 构建报告新增 `verify_reload/verify_fields/dcache_flush/icache_inv` |
| `g95-tools/g95_menu_draw_audit.py` | 19, 225-236 | 尾部 0xDC/20 字；BL 顺序 `[SYNC, LOG]`；新增 7 个布局断言 |
| 同上 | 276 | 拷贝 56 字 / 日志 224 B |
| 同上 | 300-312 | 日志顺序改为 `sync < kind < log` |
| 同上 | 314-357 | 新增：三视图回读、flush 位置、标志由回读推导 |
| 同上 | 430-445 | 新增 stub 验证重载断言 + 计数 |
| 同上 | 447-467 | 新增：固件 cache 函数地址/前 4 字节/ SYNC 尾部顺序 |
| `g95-tools/g95_menu_draw_sim.py` | 43-46, 60-64 | 映射 `0x84340000` 页并桩掉两个 ARM cache 函数 |
| 同上 | ~545-590 | installer：三视图/标志断言 + "非法站点 → install 0"负控 |
| 同上 | ~500-520 | 新增"一次性验证重载，第二次不再清 guard"用例 |
| 同上 | ~640 | 尾部清零同时清 `S_RELOG` |
| `g95-tools/g95_menu_draw_preflight.py` | 30 | 报告改名 `…2026-12-13d.json`（保留 13c 作历史证据） |
| 同上 | 328-347 | `state_armed_layout` 新布局 + 新增 `state_verify_layout` |
| 同上 | 392-410 | 尾部 magic/清零字数/拷贝字数/日志长度 |
| 同上 | 420-467 | 新增 5 项：回读顺序、flush 位置、标志推导、固件 cache、sync 尾部 |
| 同上 | 470-485 | 新增 `stub_verify_reload` |
| 同上 | 545-552 | 新增 2 项 sim 输出（`sim_installer_verify`、`sim_verify_reload`） |

**没有删除或弱化任何既有断言**。按新布局调整的只有 8 处常量
（`S_DMAGIC 0xc0→0xdc`、尾清零 `0xd→0x14`、拷贝 `0x31→0x38`、
日志 `0xc4→0xe0`、`STATE_BYTES 0xc4→0xe0`、`INST_MAX 0x400→0x420`、
BL 顺序 `[LOG,SYNC]→[SYNC,LOG]`、日志/清关顺序），每一处都在
audit/preflight 里由布局推导而不是手写；其余全部是**新增**。
"日志必须在同步之后"是规格变更（加强），在 §3.5 说明了理由。

---

## 4. 六条验收命令完整输出

```
$ python g95-tools/g95_addr.py
OK   program link->runtime hook: got 0x83f79060, want 0x83f79060
OK   program link->runtime fs_mount: got 0x8416986e, want 0x8416986e
OK   program link->runtime dcache: got 0x8434af3c, want 0x8434af3c
OK   program link->runtime icache: got 0x8434b110, want 0x8434b110
OK   program link->runtime flush: got 0x8424285e, want 0x8424285e
OK   program common->runtime parse: got 0x841ff534, want 0x841ff534
OK   program common->runtime open: got 0x84168268, want 0x84168268
OK   postboot1 common->runtime bridge: got 0x847c0000, want 0x847c0000
OK   postboot1 common->runtime old bug: got 0x84940000, want 0x84940000
OK   program runtime->link roundtrip: got 0x044cb110, want 0x044cb110
OK   program common roundtrip: got 0x041ff534, want 0x041ff534
OK   postboot common roundtrip: got 0x047c0000, want 0x047c0000
g95_addr self-test PASS
```

```
$ python g95-tools/g95_addr_lint.py g95-tools/g95_menu_draw_build.py
ADDRESS LINT PASS: 1 file(s), no hand-typed program runtime literals
```

```
$ python g95-tools/g95_menu_draw_build.py
warning: deprecated since v7, use 'dsb'
        mcr p15, 0, r0, c7, c10, 4
        ^
warning: deprecated since v7, use 'isb'
        mcr p15, 0, r0, c7, c5, 4
        ^
{
  "plugin": "C:/g95\\archive/experiments/menu_draw\\G95LDR.BIN",
  "size": 76032,
  "sha256": "c323e9a97c3595fc83e2a61ffae101c09eff8247ed4065aebf2f6f53b62bdbdc",
  "keyscan_site": "0x83f78ef6",
  "keyscan_orig": "0xfe84f177",
  "keyscan_target": "0x840f0c02",
  "new_bl": "0xdbe3f057",
  "funnel_site": "0x848de420",
  "funnel_orig": "0x3a14b570",
  "live_hook": "0x8405c506",
  "live_orig": "0xfb37f7ff",
  "still_hook": "0x8405c99e",
  "still_orig": "0xb8ebf7ff",
  "live_bl": "0xf4fbf364",
  "still_bw": "0xb2cff364",
  "lut_stub": "0x847d0fc0",
  "live_tramp": "0x847c0f00",
  "still_tramp": "0x847c0f40",
  "consumer_hook": "0x8415114e",
  "consumer_orig": "0x41f0e92d",
  "consumer": "0x847d1100",
  "new_cons": "0xb7d7f27f",
  "table_off": "0x1700",
  "table_count": 24,
  "velvia_va": "0x847d2264",
  "acros_va": "0x847d1700",
  "new_fb": "0xbaaef6f2",
  "tramp": "0x847d0980",
  "swap": "0x847d09c0",
  "draw": "0x847d0aa0",
  "text": "0x847d0f00",
  "looktab": "0x847d1240",
  "strings": "0x847d1400",
  "font_map": "0x847d1520",
  "glyphs": "0x847d1580",
  "close": "0x847d0c80",
  "close_len": 108,
  "auto_open": false,
  "stub": "0x847d06c0",
  "key_state": "0x6258348",
  "state_va": "0x847c0d00",
  "state_magic": "0x324e554d",
  "state_bytes": 224,
  "diag_magic": "0x31444e4d",
  "verify_reload": true,
  "verify_fields": {
    "ksw": "0xc0",
    "kmem": "0xc4",
    "fsw": "0xc8",
    "fmem": "0xcc",
    "csw": "0xd0",
    "cmem": "0xd4",
    "relog": "0xd8",
    "install": "0x30",
    "finst": "0x5c",
    "cinst": "0x74"
  },
  "dcache_flush": "0x8434af3c",
  "icache_inv": "0x8434b110",
  "path": "A:\\G95DRAW.BIN\u0000",
  "look_texts": [
    "LUT OFF", "ACROS 100", "VELVIA 50", "CLASSIC NEG", "CLASSIC CHROME",
    "ETERNA", "PROVIA 100F", "ASTIA 100F", "SENSIA 100", "PROVIA 400F",
    "PROVIA 400X", "VELVIA 100", "SUPERIA 100", "SUPERIA 200", "SUPERIA 400",
    "SUPERIA 800", "SUPERIA 1600", "X-TRA 800", "REALA 100", "160C",
    "400H", "800Z", "NEOPAN 1600", "3513 CL-MAP", "SUPERIA 200 X-PRO"
  ],
  "look_flags": [0, 5, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7],
  "installer_len": 996,
  "log_len": 78,
  "sync_len": 336,
  "stub_len": 404,
  "draw_len": 430,
  "text_len": 146,
  "lut_stub_len": 160,
  "consumer_len": 102,
  "budget": {
    "font_map_bytes": 96,
    "glyph_bytes": 329,
    "font_total_bytes": 425,
    "glyph_count": 47,
    "string_table_bytes": 269,
    "look_table_bytes": 400,
    "lut_tables_bytes": 69984,
    "code_state_bytes": 4672,
    "scratch_bytes": 84,
    "plugin_size": 76032,
    "headroom_to_stock_buffer": 22272,
    "headroom_to_window": 55040,
    "old_bitmap_scheme_bytes": 644672
  }
}
built C:/g95\archive/experiments/menu_draw\G95LDR.BIN
```
（`look_texts`/`look_flags` 在上面的输出里是逐行展开的，此处为便于阅读折行；
内容与 `archive/experiments/menu_draw/menu_draw_report.json` 一致。）

```
$ python g95-tools/g95_menu_draw_audit.py
G95P header OK: size=0x12900 crc=0x51584623 sha=c323e9a97c3595fc83e2a61ffae101c09eff8247ed4065aebf2f6f53b62bdbdc
funnel patch OK: b.w -> trampoline
trampoline OK: suppress -> return 1; else replay prologue
swap OK: 60-frame settle, EGL drain, hold cap, draws both buffers
draw OK: box/border/3 rows, look-table entry, font map, text call
text OK: 1-bit glyph rows -> 4x4 32-bit blocks, transparent skip
font OK: 96-byte ASCII map + 47 glyphs, every label char mapped
look table OK: LUT OFF + 24 looks, strings, tables, flags
installer OK: stale-hook restore, look-table init, hooks, log+sync
installer OK: load window armed before the hook, own hook words accepted
installer OK: presettle kept, close snapshot logged (kind 2)
installer OK: hook sites verified after sync (pre/post/memory reads)
swap OK: S_SWAPS entry counter before settle, hold cap reason 3
close OK: RAM-only snapshot, no FS/cache call, guard clear last
key-scan context OK: stub and swap reach no FS/cache/log target
LUT stub OK: stock save/restore, flags/mode/729 words, serial sig
key stub OK: 25 items, window scroll, serial, data-driven look
key stub OK: load window skips toggle/open/close while armed
key stub OK: two close call sites (reasons 1/2), armed-release snapshot
key stub OK: one-shot verification reload after the window disarms
cache OK: firmware raw dcache/icache helpers used, addresses resolved
LUT trampolines OK: stub + b.w to the original commit
consumer OK: strips 0x2f from the copy; scratch clear of state
log/path OK: A:\G95DRAW.BIN
budget OK: font+strings+looktab+tables within the plugin window
MENU DRAW STATIC AUDIT PASS
```

```
$ python g95-tools/g95_menu_draw_sim.py
key stub: AF/AE opens, 25-item Up/Down, window scroll
key stub: selection wraps 0 -> 24 -> 0, window stays visible
key stub: 25 steps cover every look, serial monotonic
key stub: SET closes and clears the load guard
close log: SET close snapshots keys/settle/flags in RAM only
settle: 60 passes, no EGL; 61st suppresses and waits
swap counter: entry count advances independently of settle
swap: frozen, both buffers hold 3 rows of font-rendered strings
swap: scrolled window shows items 3..5 with item 5 highlighted
swap hold: eglWaitClient each frame; cap releases the swap
swap hold: cap records reason 3
swap: menu closed returns 0
trampoline: closed path replays prologue and returns
LUT stub: flags=7, mode=7, 729 words copied, serial signature 0x4C123456/0x4C335800
LUT stub: Acros uses flags=5, its table, and a new signature serial
LUT stub: NULL pointer restores the saved stock section
consumer: menu open strips 0x2f from the copy, state/serial untouched
consumer: menu closed passes the original state pointer
load window control: unmasked load press closes the menu (incident)
load window: held Playback masked, menu stays open, next press closes
close log: Playback close keeps DIRTY, records reason 1
load window: AF/AE held at load cannot open, next press opens
verify reload: disarming asks for one reload, never a second
auto-open off: stray SET at load cannot close
incident replay: SET-close signature CLOSE=1 DIRTY=0
installer: plain install logs kind 1
installer: unpatched site reports install 0 from the read-back
installer: close snapshot logged from the UI context, kind 2
installer: body init keeps the diagnostic tail
installer: foreign tail magic is zeroed
MENU DRAW SIM PASS
```

```
$ python g95-tools/g95_menu_draw_preflight.py
PREFLIGHT PASS: 136 checks, 136 distinct names; report …\research\preflight\menu_draw_24look_2026-12-13d.json
```

---

## 5. 新插件 & 预检

| 项 | 值 |
|---|---|
| 路径 | `archive/experiments/menu_draw/G95LDR.BIN` |
| SHA-256 | `c323e9a97c3595fc83e2a61ffae101c09eff8247ed4065aebf2f6f53b62bdbdc` |
| 大小 | 76,032 B（`0x12900`），与上一版相同（状态/代码都在既有空洞里增长） |
| installer | `0x847D0020`，996 B（上限 `LOG_OFF-INST_OFF = 0x420`） |
| key stub | `0x847D06C0`，404 B（上限 0x240） |
| sync | `0x847D0500`，336 B（上限 0x1C0） |
| close reporter | `0x847D0C80`，108 B，0 个 `bl`（未改） |
| state | `0x847C0D00`，224 B，magic `MNU2`，tail magic `MND1` |
| 日志 | `A:\G95DRAW.BIN`，224 B（原 196 B），`S_LOGKIND` 1/2 |
| 预检 | `research/preflight/menu_draw_24look_2026-12-13d.json`，**136 项 / 136 个不同名字**（上一版 127/127） |

保留未动（逐条核对过 audit 断言仍在跑）：60 帧 settle、drawn gate、
hold cap 1200、consumer sanitizer（只改交给原厂 UI 的拷贝，不改 `ks`）、
armed 加载窗口、per-look serial、25 项 look 表、1 bit 字库、
close 纯 RAM（0 个 `bl`）、installer 旧钩子还原与自钩子字识别、
auto_open 开关（默认关）、25 张 LUT 表逐字节等于 `lut_multilook2` 的嵌入表。

---

## 6. 已知缺口

1. **未上机**。没有写卡、没有碰相机、没有刷 flash；相机/flash 与上次事故后一致
   （flash 仍 `68eb2f0a…`，卡上仍是 `fde240d9…`）。
2. **功能失败（无菜单）本次仍未定位**。A 的结论是"安装证据不足以说明功能"，
   而不是"找到了 menu 不显示的原因"。已排除的推断：
   `S_SCANS=0` 不能当"钩子没跑"的证据（安装瞬间快照）；
   站点字是原厂值不能当"没装上"的证据（pre-write 字段）。
3. **验证重载是新的硬件行为，未实机验证**。它会在"加载窗口释放"的那一刻
   触发一次完整重载（读 76 KB 插件 + 写 224 B 日志）。风险与缓解：
   - 只触发一次（`S_RELOG` 在受 magic 保护的尾部），仿真有负控；
   - 若用户在这次重载的几十毫秒内按 AF/AE，这一次按键会被 armed 窗口吞掉
     （与既有"加载窗口"行为同类，不是新增类别）；
   - 可用 `G95_MENU_VERIFY_RELOAD=0` 关掉，代码形状与断言不变。
4. **日志仍不携带"时间"**。同一个会话里后面的日志会覆盖前面的；
   `S_SERIAL/S_LOGKIND` 是唯一能区分"第几次安装"的东西。
   下一次上机的判读方式：
   - 卡上 `S_SERIAL=1` → 验证重载没发生 → key 钩子**没有**执行
     （armed 窗口在无按键时会立刻释放，这一点 sim 已覆盖）；
   - 卡上 `S_SERIAL=2` 且 `S_HITS≥1` → 钩子**执行了**，问题在菜单/绘制层，
     此时看 `S_SWAPS/S_SETTLE/S_DRAWN/S_DRAWS` 就能分出
     "funnel 没跑 / 60 帧没到 / 画了但没看到"。
5. **`S_HITS` 的"≥1"只证明 stub 入口被执行**，不证明 stub 的后续分支正确；
   若 `S_HITS≥1` 但 `S_OPEN=0`，下一步要查 AF/AE 位/armed 释放。
6. **`g95_addr_lint.py` 对 sim 仍有 4 处既有命中**（`g95_menu_draw_sim.py`
   的 unicorn 映射基址 `0x84000000`/`0x84150000` 与 consumer 续点
   `0x84151152`）。本版没有新增命中（新增的 `0x84340000` 映射由
   `B.DCACHE_FLUSH & ~0xFFFF` 推导）；builder 的 lint PASS。
   修掉这 4 处是纯清理，超出本任务范围。
7. **`g95_addr_audit.py` 不适用于插件 blob**（它审计 flash UPD），本次未改 flash，未运行。
8. **`research/preflight/menu_draw_24look_2026-12-13c.json` 在本次会话里被同一构建的
   一次中间运行覆盖**（当时报告名还没改到 `13d`），现在它与 `13d` 逐字节相同
   （SHA `ad941224…`，136 项，`c323e9a9…`）。上一版 127 项的原始 JSON 已无法恢复；
   它的完整输出仍保存在 `research/reports/menu_draw_closelog_report.md` §5 里。
   为不丢失可判读性，本次以 `13d` 为准，`13c` 保留但视作重复件。
9. **funnel 站点在 2026-12-13 的三次日志里都没有可判读的证据**：
   `S_SETTLE/S_SWAPS` 每次安装都被清零，而三个日志都是安装瞬间写的；
   只有 `S_DRAWS`（只在首装清零）能说明"整场没发生过一次 hold"——test3 的
   `S_DRAWS=0` 与"菜单从未打开"一致，无法单独证明 funnel 没跑。
   验证重载后，第 2 条日志会带上第 1 次安装之后的 `S_SWAPS`。
