# 前人资料库 ④：G9 RAM Unlocker（`anthtogs/lumix-g9-ram-unlocker`）

> 用途：**10-bit 4:2:2 / 码率 / V-Log 的“RAM 改参数”思路参考**。只读参考，**从不执行**其任何文件。
> 本地克隆：`third_party/repos/g9-ram-unlocker/repo`（上游 `https://github.com/anthtogs/lumix-g9-ram-unlocker`，
> commit `8726e28`，2026-12-06；MIT）。适用机型：DC-G9 固件 v2.7（非 G9 II）。
> 用户 2026-12-19 同意克隆作参考。G95 侧结论见 `g95-10bit-quality-table-survey.md`。

## 0. 速查表

| 想查什么 | 前人节点 | 做什么 | G95 对应物 | 状态 |
|---|---|---|---|---|
| 10-bit 4:2:2 ALL-Intra 怎么开 | `payload/script_runner.c:325–420`（`alli_*`） | 把菜单选中的 8-bit 规格键换成 10-bit 键：4K30 `0x8C→0x8B`、4K24 `0x8D→0x8F`、FHD60 `0xA0→0x9E`、FHD30 `0xA3→0xA1`、FHD24 `0xA2→0xA4`；地址例 `0x068603C4`、`0x06860432`、`0x081A1334`、`0x06E48176`、`0x0637E76A`（`movs r0,#0x8C`）、`0x064B132A`（`cmp r1,#0x8C`） | G95 规格总表 `0x045EE49C`（207 行）与读取模块 `0x0427E5F0..` | **不能搬**：G9 键在 G95 表里是别的行；G95 的 10-bit 样行无读者、录像层无对应引擎配置 |
| 10-bit LongGOP / HEVC 码率 | `README.md`“Custom Bitrates”；`docs/ARCHITECTURE.md` §3 | 4K60 `0x0674DC78/0x0674D87C`，4K 30p/24p 10-bit LongGOP `0x0674DCF0/0x0674DD68`，4K30 HEVC `0x0674D804` | G95 码率在规格行 `+0x18`（v8.x 的 FHD 50/100/200M 就是改这里） | 机制同（改目标码率）；地址必须本机定位 |
| 10-bit 的“实现”在哪 | 整个工具没有新增编码配置，只是选已有键 | — | G95 未找到 | **G95 侧否定**（离线，见上） |
| 免费参数功能（V-Log 等） | `ARCHITECTURE.md` §3：V-Log 标志 `0x06140000`、HEVC V-Log `0x064E5BC2` | 改 RAM 标志/分支 | G95 出厂自带 V-Log L，不需要 | 不适用 |
| 录像时长/限制解除 | `0x0702DE8A`（`0x4604→0xBF00`） | NOP 掉分支 | G95 已有 29:59 相关改动 | 机制同 |
| 安全做法 | `ARCHITECTURE.md` §1 | 只写 DRAM；`safe_w16/safe_w32` 先比对原值；每次改完刷缓存；Unicorn 7 套测试后才上机 | 与本项目规则 14/15 一致 | 一致 |
| 按键/菜单/显示 | `ARCHITECTURE.md` §3–5：叶子分发器钩子 `0x063F2482`、OSD 发布钩子 `0x06418BB0`、键码表 `0x0685B568` | — | G95 自己的方案（key-scan 只读钩子 + swap 冻结）已上线 | 不搬地址 |
| 6K 开门/变形宽银幕 | `README.md`“Experimental” | 实验项，“开始录制时卡住” | 与 G95 无裁切 4K 无关 | 不适用 |
| 刷机/注入通道 | Service USB `04DA:2370`，一帧内原子改 `0x06418BB0` 后还原 | — | G95 走 SD 卡插件，不走 USB | 不适用 |

## 1. 与 G95 的机制对照（2026-12-19）

- **G9**：官方就卖 10-bit 4:2:2 ALL-I 与 10-bit LongGOP，固件里实现齐全，工具只是把键换掉。
- **G95**：规格总表里留着同源的 61 行“10-bit 样”行（(1,2) 族 52 行、(2,1) 族 9 行，码率
  400M/150M/200M/100M），但：
  1. G9 的键在 G95 表里指向普通行（G9 `0x8B`=4K30 ALL-I 400M；G95 `0x8B`=`DB` C4K 类 100M）；
  2. 读这些格式字段的函数在全部已解密组件里没有调用者、没有导出；
  3. 录像层里找不到这些行用的引擎编号（`0x1002..0x100B`、`0x2003..0x203A`）。
- **结论**：前人的“换键”机制可以借，但在 G95 上没有可换的目标；要做只能从零造编码器配置。

## 2. 本机验证方法

1. 表与读取模块：见 `g95-10bit-quality-table-survey.md` §8（转储文件 `map/data/g95-video-quality-table-045EE49C.txt`）。
2. 任何“G95 也有 10-bit 实现”的说法，必须先给出录像层里对应的引擎配置或位深参数链路的反汇编证据。

## 3. 维护记录

- 2026-12-19：建索引；登记 10-bit 可行性离线否定结论。
- 2026-12-19 深夜（“彻查”追加）：GH5S Yi Peng 项目对照见 `prior-art-gh5s-yipeng.md`；
  G95 207 行表 `+0x14==2` 共 52 行（GH5S 同字段语义 = 10-bit 4:2:2），但 G95 的
  `is 10-bit` 谓词 `0x0427EAB2` 0 调用者（死代码）；postboot2 有 ColorDepth/ColorSampling
  字段但无赋值路径。详见 `g95-10bit-hardware-recheck.md` §10–§13。
- 2026-12-19 继续（GH5 固件不可解 → 改解 G9 对照）：本机 `firmware/extracted/G9___V27.bin` 用公开 G9
  钥匙全部解密（48 个非空组件 SHA 校验通过，明文在临时目录）。G9 的 207 行质量表与 G95 同构
  （O*/P* 10-bit 行、+0x14==2、selector 0x2003..0x203A 相同），0x74 编码器/RCP 表 104 条与 G95
  逐字节相同；G9 的 10-bit 选档走它的 16 位“质量码”表（0x89..0xA3 等，解锁工具改的 0x8C→0x8B
  即此处；G9 program 基址 = file+0x060A0000），G95 只有 0x00..0x28 的 16 项小码表、没有 10-bit 码。
  详见 `g95-10bit-hardware-recheck.md` §18。
