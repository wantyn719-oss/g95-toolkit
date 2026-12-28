# G95 图像引擎/LUT commit 静态定位（2026-12-11）

> 只读静态结论，已用 `03_program.bin` 原始字节复核。
> 地址均为 link（`0x04000000 + offset`）；运行时用
> `g95_addr.program_link_to_runtime()`。

## 1. 结论

`0x041DBB78` 是 **live 和 still 共同的 LUT 硬件 commit**，不是表拷贝：

- 读 section 描述（unit/flags/u16/mode）；
- 写 Venus LUT 控制寄存器（unit 0 `0x7C028000`，unit 1 `0x7C028E00`）；
- mode 7 时构建 8 段描述符，把 729 节点打包进 `0x05EF0F44` 的两 unit 表；
- 返回 `0xB54`。

两条路径都到它：

| 路径 | 调用点 | 指令 |
|---|---|---|
| live | `0x041DC506` | `ff f7 37 fb` = `bl 0x041DBB78` |
| still | `0x041DC99E` | `ff f7 eb b8` = `b.w 0x041DBB78` |

两者都传 `r0 = image + 0x14E4`（section 指针）。已复核字节：

```
041DBB78: 10 b5 88 b0 04 46 00 68   push {r4,lr}; sub sp,#0x20; mov r4,r0; ldr r0,[r0]
041DC506: ff f7 37 fb                  bl 0x041DBB78
041DC99E: ff f7 eb b8                  b.w 0x041DBB78
041DBBB6: ff f7 56 ff                  bl 0x041DBA66 (validator/packer)
041DBA66: 2d e9 f0 41                  push {r4-r8,lr}
```

## 2. Section 布局（G95）

section = `image + 0x14E4`，总长 `0xB78`，结束于 `image + 0x205C`：

| 偏移 | 大小 | 含义 |
|---|---|---|
| +0x000 | u32 | unit/instance（0/1；不要写） |
| +0x004 | u8 | flags：bit0 enable、bit1 absolute、bit3 delta |
| +0x005 | u8 | 未见 builder 写 |
| +0x006 | u16 | unit 寄存器值；custom 为 0 |
| +0x008 | u32 | mode：7=custom，0=off |
| +0x00C | 0xB64 | 729 节点 × 4 B，8 段 |
| +0xB70 | 8 B | signature（重载触发） |
| +0xB78 | — | section 结束 |

8 段节点数/偏移与之前静态结论一致：125/100/100/80/100/80/80/64。

控制字公式（`0x041DA5EC`）：`b0 | b1<<1 | b0<<2 | b3<<3`。
- `0x05`：相机只应用 chroma 部分；
- `0x07`：absolute（颜色+明暗），NOVA/GX80 与 G95 实测一致
  （同表 flags7 ON/OFF luma +6.7，flags5 -0.3）。

mode 7 时，只有 mode 变化或 8 字节 signature 变化才重载节点；
signature 在 `0x0437F20C` 做 8 字节 memcmp。

## 3. 图像 bank（纠正旧文档）

`0x041F2AAC(group,index)` 是 group/index 访问器，不是 9 bank 平铺：

- **group 0 = `0x073F15A8`，stride `0x210C`**，这是 live/still 工作 bank；
- group 1..3/9+ = `0x07401E08`，index < 0xA4；
- group 8 = `0x075549B8`（固定 bank）；
- `0x07556AC4` 是 5 槽 LUT node 表（5×0xB64），`0x0755A3B8` 是 5 个
  0x40 描述符。

旧文档把 `0x075549B8` 当 9 bank 基址是错的；5 槽写入实验实际写的是
node 表，和卡错误事故一致。

## 4. 对插件的意义

- 现有 selector2 的 **两钩子**（live BL + still b.w）确实挂在共同 commit
  的调用点上，能同时覆盖 live 和 JPEG；它做“选定的表一直应用”是成立的。
  之前出错是因为想在 still 每次调用时**推进 look**，不是套表本身。
- 若要做**单钩子**，可选：
  - `0x041DBBB6` 的 `bl 0x041DBA66`（两条路径都会经过 0x041DBB78 到这里）；
  - 或 `0x041DBB78` entry 内联钩子（需要搬移前 10 字节 prologue）。
  - 单钩子要注意：flags 在 `0x041DBB78` 开头已被读进栈，控制寄存器
    在 `0x041DBBAA` 已写；若在 0x041DBBB6 才改 section，控制字仍用旧
    flags。要做 flags 7 的单钩子，最好在 entry 层改或同时改控制字。
- 结论：**LUT 执行层已够用；菜单/按键控制层才是当前缺口。**

## 5. 负结果

- `0x04227B2E` 的 0x210C job bank copy 在 live/photo 8-site 探针中
  计数为 0（site0=0）；不是 live/JPEG 的统一层。
- 8 字节 signature `01 00 00 4c 00 58 33 4c` 不在任何固件文件里，
  是运行时值；不能靠文件搜索。
- `0x041DC4A4` 不是函数起点；live 函数起点是 `0x041DC050`。
- 打包表 `0x05EF0F44` 的 DMA/硬件消费者未定位；只证明了 packer 和
  控制寄存器写。

## 6. 复核/仿真计划

1. 字节复核已做（上面的 hex）。
2. Unicorn 模拟 `0x041DBB78`：合成 section（unit 0/1、flags 0x05/0x07、
   mode 7、729 节点、signature），钩住 `0x041DDEA8`/`0x041DDEB4`/
   `0x041DBA66` 记录参数，验证 r0、偏移、返回 0xB54。
3. 如要单钩子：在 Unicorn 中从 `0x041DBBB6` 和 entry 两种方案各跑一遍，
   比较 flags/控制字与节点写入。
4. 视频覆盖未静态证明；现有 live 函数 `0x041DC050` 对非 0x22 mode
   都会写 unit 1，录视频是否走同一 mode 集需只读探针。
