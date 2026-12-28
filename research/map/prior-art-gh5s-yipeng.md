# 前人资料库 ⑤：GH5S “Yi Peng” 开源魔改固件（`d3n3m4/yipeng-gh5s`）

> 用途：**同代 / 同 Venus 引擎的松下微单改机项目**（GH5S V2.5），10-bit 4:2:2 与
> “质量档位（RecQuality）”机制的最直接对照。只读参考，**从不执行**其任何文件。
> 本地克隆：`third_party/repos/yipeng-gh5s/repo`（上游 `https://github.com/d3n3m4/yipeng-gh5s`，
> 浅克隆 2026-12-19；MIT）。适用机型：DC-GH5S 固件 V2.5。
> 用户 2026-12-19 要求“同硬件其他机型和它们的破解项目全部彻查”后克隆。
> G95 侧结论见 `g95-10bit-hardware-recheck.md` §10–§13。

## 0. 速查表

| 想查什么 | 前人节点 | 做什么 | G95 对应物 | 状态 |
|---|---|---|---|---|
| 10-bit 4:2:2 怎么判定 | `patches/open_gate.py:117`（`FN_LOOKUP_RECQ=0x061DC288`）、`:220-241`（`is_profile_10bit_a4k`） | `LookupRecQualityEntry(profile_id,&entry)` → **`[entry+0x14]==2` 即 10-bit 4:2:2** | `program` 207 行规格表 `0x045EE49C`：`+0x14` 146 行为 0、**52 行为 2**（(1,2) 族 4K 400M/150M、FHD 200M/100M）、9 行为 1（(2,1) 族）；判定函数 `0x0427EAB2`（读 +0x14，`cmp #2`）同构 | **同构，但 G95 判定函数 0 调用者（死代码）**；G95 表里 52 行是货真价实的“10-bit 4:2:2”标志 |
| 10-bit 档位/编码器描述符 | `patches/open_gate.py:119-131`（`A4K_DESCRIPTORS`，selector `0x200E..0x2015`）、`:560-720`（`sync_and_get_rcp`） | 每个 10-bit 档 = 1 个 selector：RCP info（步长 0x74，`+0x20` 宽）、chan_ram（`+0x114`）、**GAIA 硬件 blob**（`+0xc70/+0xc74/+0xd0c/+0xd10/+0xed8/+0xf84/+0xf9c`、16-slice 表）、SPS 模板 | G95 规格表 `+0x2C/+0x30` = `0x2003..0x203A`（与 GH5S selector 同编号段）；G95 也有 `0x74` 步长编码器入口表 `0x04502E10/0x04503130`（`g95-video-format-survey.md`），VCL_Open 转储里也有 `AvfwWork/GaiaWork` | **G95 没找到这些 10-bit selector 对应的 RCP/GAIA blob 数据**（`0x2003..0x203A` 除 207 行表外无成簇数据） |
| 8-bit ↔ 10-bit 切换 | `osd_c/osd_cinema.c:1657-1706`（`MOVIE_10B_PAIRS`，26 对：如 MOV UHD `0x8A/0x8B`）、`:5051-5062`（`SetMovieRecQuality`） | 只是在**原生已有**的 10-bit 画质码之间切换（LongG 10b ↔ ALL-I 10b），不把 8-bit 档改造成 10-bit | G95 的 16 项视频质量菜单里没有任何 10-bit 项 | **不能搬**：G95 没有原生的 10-bit 质量码可选 |
| 码率 / GAIA RC | `patches/bitrates.py:56-70`（`A4K_LONGG_RC_BASES` 等 GAIA RC 基址） | 在 10-bit 档的 GAIA 硬件 RC blob 上改码率 | G95 的 v9.x FHD 50/100/200M 是自己改表 | 机制参考；地址全部不同，不能照搬 |
| 传感器窗口 / Open Gate / ISP 裁切 hook | `patches/open_gate.py:280-520`（Hook 1a/1b/2a ISP 裁切拦截）、`:826-900`（Profile Aspect/W） | 按 10-bit 4K/A 才改宽高（`is_profile_10bit_a4k` 守卫），8-bit 50p/60p 保持原厂 | 我们的“无裁切 4K”要改窗口字段（`g95-4k-readout-tables.md`） | 可参考“按档位守卫”的写法；地址/模式号完全不同 |
| 持久化安装（空闲 postboot3/4） | `tools/persistent_builder.py:10-13`、`README.md:30,97` | 把自定义 loader/OSD 写进**空闲的 128 KiB `postboot3/postboot4` LOAD 分区**（GH5S 上 `0x40BC0000/0x40BE0000`），47 个分区其余原样 | G95 的 `postboot3/4` 同样是空壳（`LOAD` 头 + 0xFF，`07_postboot3.bin`/`08_postboot4.bin`） | 思路可参考（G95 目前走 SD 卡 loader，不改 flash） |
| 传感器/RAW 等 | `README.md:45-63`、`patches/photo_full_raw.py` | 多宽高比、14-bit RAW | 与 10-bit 无关 | 不搬 |

## 1. 与 G95 的机制对照（2026-12-19 深夜）

- **GH5S**：官方/原生就有 10-bit 4:2:2 4K/A、C4K、UHD 4K 档；Yi Peng 从未“造”10-bit。
  它的 `is_profile_10bit_a4k()` 直接查 `[RecQualityEntry + 0x14] == 2`（与 G95 规格表
  `+0x14 == 2` 的字段语义一致），10-bit 档的编码器参数/GAIA blob 都取自原厂表。
- **G95**：207 行规格表里同样有 52 行 `+0x14 == 2`（(1,2) 族：4K 400M/150M、FHD 200M/100M），
  并且从 `0x2C/0x30` 的 `0x2003..0x203A` 与 GH5S selector（`0x200E..0x2015`）同编号段来看，
  G95 表就是同一代“RecQuality”表的一个子集；**但 G95 主程序不读 `+0x14`**：
  `0x0427EAB2`（`is 10-bit 4:2:2` 谓词）全 `program` 扫描 0 个调用者（2026-12-19）。
- **结论**：GH5S 经验说明“同代引擎的 10-bit 能力 = 原厂 10-bit 档数据 + 描述符”。
  G95 有“档位表行”，但缺少 GH5S 那套 10-bit selector → RCP/GAIA blob 的数据（未找到）；
  “换质量码”在 G95 上无 10-bit 码可换。

## 2. 本机验证方法

1. G95 规格表字段与 207 行数据：`g95-10bit-quality-table-survey.md`、`map/data/g95-video-quality-table-045EE49C.txt`。
2. G95 10-bit 谓词死代码 / postboot2 色深字段：`g95-10bit-hardware-recheck.md` §11–§13。
3. G95 `postboot3/4` 空壳：`postboot2-map.md` §7、`g95-10bit-hardware-recheck.md` §10。

## 3. 维护记录

- 2026-12-19 深夜：按用户“同硬件/同代机型的破解项目全部彻查”克隆（浅克隆只读）；
  建索引；登记与 G95 的 RecQuality 字段对照与“G95 无 10-bit 描述符数据”的结论。
