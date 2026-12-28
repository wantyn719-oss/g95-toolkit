# G95 固件地图 FIRMWARE-MAP

> **用途**：造 loader / 插件时的查询手册。所有地址都有**链接地址**和**运行时地址**两个。
> **生成方式**：`g95-tools/g95_fwmap.py`（可复现）+ 两个 agent 深挖（FS / RTOS+缓存）。
> **数据文件**：`research/map/*.json`
> **遵守**：`g95-tools/FIRMWARE-ANALYSIS-RULES.md`（9 条铁律）

---

## 0. 地址模型（最重要，先读这个）

```
链接地址 (CPU 执行)  = 0x04000000 + program 偏移
service 读写地址      = 0x83E80000 + program 偏移
运行时地址            = 链接地址 + 0x7FE80000
```

**程序里实际存在三套指针族**：

| 族 | 范围 | 数量 | 用途 |
|---|---|---|---|
| 链接地址 | `0x04000000..0x049FFFFF` | 21,415 | CPU 执行、BL 相对跳转 |
| **运行时地址** | `0x83E00000..0x847FFFFF` | 1,144 | **stub 的绝对跳转/写目标必须用这个** |
| 未知族 | `0x03E00000..0x03FFFFFF` | 5,001 | 语义未明，**勿假设能寻址 program** |

**验证依据**（probe8 实机成功）：
- 挂点 `0x040F9060` 用**链接地址**（BL 相对跳转）
- stub 在 program 偏移 `0x940000` = 链接 `0x04940000` = **运行时 `0x847C0000`**
- stub 内的绝对目标（写魔数、尾跳）全用**运行时地址** → 魔数 `0x47393550` 成功写入

⚠️ **G95 的偏移是 `0x7FE80000`，不是 GX9/NOVA 的 `0x80000000`** —— 不可照搬。

---

## 1. 文件系统 API（造 loader 的核心）

### 1.1 API 表

| API | 链接地址 | 运行时地址 | 签名 | 返回 |
|---|---|---|---|---|
| `fs_parse_path` | `0x437F534` | `0x845F534` | `(const char *full /*r0*/, void **out_drive /*r1*/, const char **out_rel /*r2*/)` | 0 / -15 |
| `fs_drive_idx_to_handle` | `0x42E9690` | `0x841E9690` | `(uint idx /*r0*/, void **out /*r1*/)` | 0 / `0xA401` / `0xB001` |
| **`fs_open`** | `0x42E9238` | `0x841E9238` | `(drive_h, param*, out_file, a3..a11)` | 0 / `0xA401` / `0xA508` / `0xA411` / `0xB001` |
| **`fs_close`** | `0x42E93B2` | `0x841E93B2` | `(drive_h /*r0*/, file_h /*r1*/)` | 0 / `0xA401` / `0xC301` |
| `fs_getsize` | `0x42E93F2` | `0x841E93F2` | `(drive_h, uint32 out[2])` → 64 位大小 | 0 / `0xA401` / `0xB001` |
| `fs_seek` | `0x42E8672` | `0x841E8672` | `(drive_h, file_h, int64 off /*r2,r3*/, int reverse /*sp+0x28*/, int whence /*sp+0x2C*/)` | 0 / `0xA401` / `0xA411` |
| **`fs_write`** | `0x42E8490` | `0x841E8490` | `(drive_h, buf, len, uint *out, uint sync /*sp+0x38*/, uint8 *mode /*sp+0x3C*/)` | 0 / `0xA401` / `0xA411` / `0xB001` |
| `fs_stat` | `0x42E8872` | `0x841E8872` | `(drive_h, path, follow, out, a4)` | 0 / `0xA301..0xA613` |
| `fs_unlink` | `0x42E839E` | `0x841E839E` | `(handle /*r0*/)` — 28 callers | 0 / `0xB014` / `0xB001` |

### 1.2 fs_open 参数块（0x1C 字节）

三个独立调用点（`0x437F5C6`、`0x43C1166`、`0x4492528`）一致：

```
+0x00  相对路径指针 (char*)
+0x04  u16 = 3
+0x06  u16 = 1 或 0x3E7
+0x08  必须为 0
+0x0C  必须非 0
+0x10  = 0
```

### 1.3 SD 卡驱动号

```
A: = 索引 0
B: = 索引 1
驱动句柄 = [0x05EC78C4 + idx*4]   (运行时 0x85D478C4)
句柄为 0 → 返回 0xB001（未挂载）
```

两处独立推出同一地址（`0x411C7B8` 与 `0x411D14C`）。`0x437F534` 用 `strcmp`（`0x44CB188`）比对 `"a"` / `"b"`（`0x437F8B0`/`0x437F8B4`）。**单卡槽机器 B: 应为 0。**

### 1.4 fs_seek 的 whence

```
FAT 内部编码:  {1,0}=SET   {2,1}=CUR   {4,2}=END
POSIX 包装 0x4290156 做转换: 1→0, 2→1, 4→2
其他值 → 0xFFFF → 返回 0xA401
arg4 == 1 时偏移取负
```

**与 Luminol S5 文档完全一致** → 确认 FS 层同源。

### 1.5 fs_file 句柄结构

对象表 `0x062B2264`（运行时 `0x86132264`），**13 项 × 12 字节**。

校验器 `0x412B3E2`：`cmp r4,r0` + `cmp r1,#0xD` → **句柄必须精确等于 `0x062B2264 + i*12`**，否则 `0xB001`。

```
+0x00  u32  state   0=已关闭(→0xA503)   1=已打开
+0x04  u32  slot 分配时写入 (0x411C560)
+0x08  u32  inner*  [[+8]+4] = 计数 (0x412B5BE)
```

配套表：`0x06154D40`（RT `0x85FD4D40`）18 项×8B `{ctx, handle}`；`0x06154DD0` 10 项×8B；semaphore 表 `0x0434BBE0`。

### 1.6 错误码（52 个，FS 区域全部 `movw` 立即数）

| 码 | 含义 | 出现次数 |
|---|---|---|
| `0xA401` | **参数错误** | 66 |
| `0xA508` | **文件不存在** | — |
| `0xA411` | 底层 `(r0&0x3F)==0xC\|0xD` 统一映射 | 31 |
| `0xA503` | 句柄已关闭 | — |
| `0xB001` | 通用失败 | 19 |
| `0xC301` | 句柄不在注册表 | — |

### 1.7 ⚠️ 明确"未找到"

- **无 `fs_opendir` / `readdir`** —— 4 种方法搜索（51 个入口逐一反汇编归类、8 个内核区间错误码产生点、138,219 边调用图、ARM 区扫描），7 个最接近的候选（`0x42E8B1A`/`0x42E8C2A`/`0x42E904C`/`0x42E912E`/`0x42E8F40`/`0x42E8FAE`/`0x42E970A`）都无目录项枚举结构
- **无静态 vtable** —— 44 个 wrapper 入口双对齐扫描只命中 2 处，调用图显示几乎无直接 caller → **运行时 RAM 函数指针表**

### 1.8 ⚠️ 写 loader 前必读

`fs_write` (`0x42E8490`) 的内核 `0x4174E10` **按介质类型分派**（type 7 → `0x4174920`，type 0x10 → `0x41743BA`），**读写方向由 mode 参数与内核状态共同决定**。

**建议先用 Unicorn 在运行时地址空间模拟确认，不要直接刷机。**

---

## 2. 缓存与内存

### 2.1 缓存函数（ARM 模式，`0x44CAF00..0x44CB180`）

| 功能 | 链接地址 | 运行时地址 | 实现 |
|---|---|---|---|
| `dcache_clean(addr, len)` | `0x44CAFFC` | `0x84E2AFFC` | `DCCMVAC`，64 字节步进 |
| `icache_invalidate_all()` | `0x44CB110` | `0x84E2B110` | `ICIALLU` + `BPIALL` |
| dcache clean+invalidate | `0x44CAF3C` | `0x84E2AF3C` | `DCCIMVAC` |
| dcache clean 到 PoU | `0x44CB050` | `0x84E2B050` | `DCCMVAU` |

**GX80 对应**：`0x43413C` / `0x434250`（NOVA 用这两个）

### 2.2 ⭐ 固件唯一的全缓存刷新组合入口

```
0x43C285E  (Thumb 包装层, 含 per-core 自旋锁)
  blx 0x44CAF3C   ; dcache clean+invalidate
  blx 0x44CB110   ; icache invalidate
调用方: 0x435BA6E
```

**自旋锁**：`0x43C2684` acquire / `0x43C28FE` release，lock_id=`0x11`，锁在 `0x60000 + id*64`。

### 2.3 ⚠️ 广播版缓存刷新不存在

5 种方法扫全片 9,895,936 字节：

| 指令 | 命中 | 编码 |
|---|---|---|
| `ICIALLUIS`（广播 4 核） | **0** | `EE 71 1F 15` |
| `BPIALLIS`（广播分支预测器） | **0** | `EE 77 1F D5` |
| `ICIALLU`（本地，对照组） | 1 @ `0x44CB12C` | `EE 07 0F 15` |
| `BPIALL`（本地，对照组） | 1 @ `0x44CB130` | `EE 07 0F D5` |

对照组命中证明方法有效 → **G95 固件只有本地核刷新**。

**含义**：`0x44CB110` 和 `0x43C285E` 都只覆盖当前核。G95 是 4 核 → **loader 若要跨核执行，需自备 stub**（但需要 CP15 权限，program 上下文没有）。

### 2.4 中断锁（ARM，各 0x10 字节，无参无返回值）

```
0x44CAEC8  mrs r3,apsr / orr r3,r3,#0x80 / msr cpsr_c,r3 / bx lr   ← 加锁，不保存旧 CPSR
0x44CAED8  mrs / bic #0x80 / msr / bx lr                            ← 无条件开中断
```

调用模式：`mrs → str [sp,#4] → bl lock → ... → ldr → tst #0x80 → bne skip → bl unlock`（仅原开中断时才重开）。5 个调用点全在缓存函数内。

### 2.5 DMA 缓存路径

| 函数 | 调用点数 | 说明 |
|---|---|---|
| `0x43C26BE` | **70** | clean+invalidate range，按 2MB 分块 |
| `0x43C278A` | 16 | invalidate + delay |

集中在 `0x40EC51A` / `0x40EE1FA` / `0x40F5D92` 外设驱动区。

### 2.6 内存分配器

**无标准 malloc/free**。走自定义 per-core 堆：
```
0x44A1B94  heap_alloc  →  0x44AC054  (core 相关)
错误串: 0x44A1BD0 'SIGRTMEM: Out of heap memory'
        0x44A1BF0 ': Heap memory corrupted'
栈检查: 0x44989D0，按 0x1000 页
```

### 2.7 ARM 模式代码区域

**仅 76 KB / 82 个函数**（判据：1KB 窗口 ARM 覆盖率 ≥95% 且 Thumb 指令数塌缩）。主区 `0x44BA800..0x44CB800`。

⚠️ **`functions.json` 里 2,455 个 `mode='arm'` 标注不可信** —— capstone ARM 模式几乎能解码任意字。`arm_regions.json` 的 80 处 cp15 + 16 处 barrier 是准确的。

---

## 3. RTOS（ThreadX SMP）

### 3.1 身份

```
0x491ACC0 = "ThreadX SMP/Cortex-A7/RVDS Version G5.6.1.5.1 / v2.0rel2.6"
```

**固件预留 5 个 core 槽**（`0x491ACA8`：`0x7F058000..0x7F058400`，间隔 0x100），**硬件 4 核**。

### 3.2 消息 ID 表（8 个分支，已穷尽）

循环头 `0x040F9010`，消息 ID 在 `[r4+8]`，收消息 `0x4373C1A`。

| ID | 处理函数 | 参数 |
|---|---|---|
| `0xE001` | `0x040F8EEE` | 内部调 key scan **mode 0**（`0x04270C02`） |
| **`0xE002`** | **`0x04270C02`** | **r0=1 按键扫描；★ `0x040F9060` 在此分支** |
| `0xE003` | `0x040F9066` | 二级分发：`[r1+1]` ∈ {`0x76`,`0xA9`,`0xAA`,`0xAB`,`0xAF`,`0xEF`} |
| `0xE004` | `0x04270CFA` | 键码查表（19 项，运行时填充） |
| `0xE005` | `0x0435B21C` | `[r4+0xc]` 半字 |
| `0xE006` | `0x041220DC` | 无 |
| `0xE009` | `0x043489B0` | `[r4+0xc]` |
| `0xE011` | `0x04121E18` | 无 |

**未匹配 ID 静默丢弃**（`bne 0x40F9010`）。

### 3.3 消息队列对象（不是 TCB）

```
对象地址 0x06236250  (运行时 0x860B6250)
+0x08  消息 ID
+0x0C  载荷
+0x28  tick
+0x2C  标志
+0x40  keyscan flag
```

内部对象经 `0x06253F84 + id*4 - 4` 索引，含 `+0x118/+0x11C/+0x120` 双向链表、`+0xEC` 状态码。

ThreadX `TX_THREAD` 近似字段：`+0x2C` 优先级、`+0x140` core_mapped。

### 3.4 RTOS API（三层架构）

应用不直接调 `tx_*`。**76 个 wrapper**（字节模式 `movw r0,#0x7ffe` → 84 处 → 回溯 push prologue）。

**统一错误码**：`-0x11` id 越界 / `-0x10` NULL / `-0x0A` 状态非法 / `-0x18` 非本核 / `-0x1B` 优先级冲突；**id 上限 `0x7FFE`**。

**对象注册表** `0x05ECC000`（10 个 slot = 10 类对象）：

| 对象类型 | 数组地址 |
|---|---|
| task | `0x06251438` |
| mutex / sem | `0x062581BC` |
| queue-recv | `0x06253F84` |
| queue-send | `0x06255F84` |

**已命名 API**：

| API | 地址 | 说明 |
|---|---|---|
| `msg_recv` | `0x4373C1A` | `(size, queue, timeout)` |
| `msg_send` | `0x4373AF8` | |
| `msg_pend` | `0x439AB5C` | |
| `queue_peek` | `0x4373898` | |
| `task_resume` | `0x4329098` | |
| `task_suspend` | `0x4385C60` | |
| `mutex_core` | `0x4438BD0` | |
| `get_core` | `0x44CA708` | SMP 原语，155 个 blx |
| `spinlock` | `0x44CA734` | SMP 原语，238 个 blx |

### 3.5 ⚠️ 任务表未枚举出

76 个 wrapper 全是「按 id 操作已有对象」形态；创建类 API 首参不是 id，未被 `movw #0x7ffe` 模式捕获；`0x06251438` 是运行期 RAM，镜像里未初始化。

**下一步需实机读**：`[0x85D4C01C]`（max_id）+ `0x86251438` 表，或在 ARM 内核区 `0x44BC000..0x44C1400` 找 `tx_thread_create` 等价物。

---

## 4. 开机链与更新引擎

### 4.1 开机链（已验证）

```
0x040F8900  开机入口
  └─ 0x040F8910  bl 0x040F8B3C     ← 模式分发器（❌ 勿挂：破坏服务模式）
      └─ 三条门禁 0x040F8B52 / 0x040F8B5A / 0x040F8B66
      └─ 0x040FBC8C  通道4 LED 循环 + 读 a:\%s.upd
  └─ 0x040F8914  bl 0x040F7FF8     ← 分发器返回后第一个调用
  └─ 0x040F9010  RTOS 消息循环（★运行期挂点区）
```

### 4.2 更新引擎

| 功能 | 地址 |
|---|---|
| 更新主流程 | `0x0419ACC6`（仅 2 个调用者：菜单 `0x040ED672` + 盲刷 `0x040FBD6A`） |
| 读 `a:\%s.upd` 模板 | `0x40FBE08` |
| 读 `a:\%se.upd` 模板 | `0x40FBE14`（⚠️ mode=3 抹校准，**禁用**） |
| `%se.upd` 先检查 | `0x040FBD32` → `r4=3`（跳过 EEPROM 保护） |
| policy 半字读 | `0x041AE75E`（`cmp #1` 跳过检查链） |
| 版本门半字读 | `0x040ED0D0` / `0x040ED376` |
| body 版本写 | `0x040ED460` |

### 4.3 policy 与版本门（易失 RAM）

```
0x83F1801A  policy  =1 跳过 ECDSA 验签
0x83F1801C  版本门  =1 跳过版本匹配检查
0x83F181E2  机身版本（BCD u16）
```

**断电归零** —— 注入后必须同一次开机内完成刷机。

---

## 5. 按键输入

| 环节 | 地址 |
|---|---|
| 按键扫描任务 | `0x04270C02`（消息 `0xE001`/`0xE002`，mode 0/1） |
| GPIO/ADC/companion 刷新 | `0x042705B8`（full path；❌ 勿挂：服务模式依赖） |
| 快速去抖 | `0x042703AC` / `0x0427041E`（fast path） |
| 按键状态构建 | `0x0426FCE4`；新旧比较 `0x0426FAB8` |
| 按键事件发送 | `0x0426FA7A` → 消息 `0x000EC001` → task 8，payload 0x54 B |
| 按键事件消费 | `0x0425BA40` → `0x042D114E` → 共享事件环 `0x04332762` |
| `0xE003` 子分发 | `0x040F9066`（不是按键事件解析） |
| 键码查表 | `0x04270CFA`（`0xE004`，19 项，运行时填充） |
| 按键名表 | `0x048F60E8`（113 个名字，含 `KEY_SHUTTER_HALF` 等） |
| companion 状态 | `0x05EC79CC` ← 串行寄存器 `0x448/0x44A/0x44C/0x44E`（`0x043B8D50`） |

**按键名表无 32 位指针引用** —— 通过索引表/运行时计算访问。

---

## 6. 固件自带符号名（427 个）

**这是最可靠的命名来源**（编译时保留的调试符号）：

```
app_net_if_*        198 个   网络接口层
app_m_net_*         215 个   网络应用层
app_multi_*           5 个
```

418 个有代码引用。例如：
- `0x424D490` `app_net_if_init`
- `0x42503C0` `app_net_netapl_open`
- `0x42F847C` `app_m_net_auto_upload_smb_seek_folder`

**FS 底层 API 无符号名**（是底层库，未保留符号）。

---

## 7. 数据文件索引

| 文件 | 内容 | 大小 |
|---|---|---|
| `callgraph.json` | 138,219 条调用边（Thumb+ARM） | 9.2 MB |
| `call_sites.json` | 每条边的精确位置和模式 | 9.7 MB |
| `functions.json` | 110,926 个函数入口候选（⚠️ ARM 标注不可信） | 13.5 MB |
| `strings.json` | 4,899 个字符串 | 636 KB |
| `string_xrefs.json` | 514 个被代码引用的字符串 | 73 KB |
| `runtime_ptrs.json` | 1,144 个运行时指针 | 102 KB |
| `linked_ptrs.json` | 21,415 个链接指针 | 1.2 MB |
| `arm_regions.json` | 96 处 ARM 命中 / 50 个区域 | 19 KB |
| `fs_api.json` | **FS API 完整签名** | 37 KB |
| `module_rtos.json` | RTOS 模块 | 24 KB |
| `module_cache.json` | 缓存/内存模块 | 20 KB |
| `address_families.json` | 三套地址族定论 | 2 KB |

---

## 8. ⚠️ 已知陷阱汇总

| 陷阱 | 说明 |
|---|---|
| **ARM/Thumb 双模式** | 单模式扫描会漏指令（曾因此误判"无缓存同步能力"） |
| **`functions.json` ARM 标注** | 2,455 个标注 vs 实际 82 个，**不可信** |
| **无广播版缓存刷新** | `ICIALLUIS`/`BPIALLIS` 全片 0 命中，只有本地版 |
| **无 `fs_opendir`/`readdir`** | 4 种方法确认 |
| **无静态 vtable** | FS wrapper 走运行时 RAM 函数指针表 |
| **`fs_write` 读写方向** | 由 mode 参数 + 内核状态共同决定，**必须先模拟验证** |
| **`0x40000000` 危险** | GX9 + G97 文档记录会冻住相机 |
| **`0x03E00000` 指针族** | 5,001 个，语义未明，勿假设能寻址 program |
| **`0x04270C24` / `0x042705B8`** | 服务模式依赖，勿挂 |
| **`0x040F8910` / `0x040F8B3C`** | 开机模式判定链，勿挂 |

---

## 9. 下一步：造 loader

```
1. fs_parse_path("A:\G95LDR.BIN", &drive, &rel)      0x437F534
2. fs_drive_idx_to_handle(0, &drive_h)                0x42E9690
3. fs_open(drive_h, &param, &file_h, ...)             0x42E9238
4. fs_write / 读数据（⚠️ 方向待验证）                 0x42E8490
5. fs_close(drive_h, file_h)                          0x42E93B2
6. bl 0x43C285E  (全缓存刷新, 带自旋锁)
7. blx payload
```

**挂点**：`0x040F9060`（已实机确认触发）
**stub 位置**：program 偏移 `0x940000`（链接 `0x04940000` / 运行时 `0x847C0000`）
**绝对地址**：全部用运行时地址（链接 + `0x7FE80000`）

**必须先做**：Unicorn 在运行时地址空间模拟验证（不碰相机）。
