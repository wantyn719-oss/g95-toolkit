# G95 正常模式 key scan 静态定位报告（2026-12-10）

> **2026-12-11 更新：真实 key scan 已找到。** 见
> `research/map/g95-key-scan-found.md`：ARM key scan `0x04270C02`，
> RTOS 消息 `0xE001`/`0xE002`，按键事件 `0x000EC001`。
> 本文“没有确认候选”的结论已被推翻；下面保留为排除项/方法记录。

> 目标：找到正常模式按键扫描函数/键码枚举，为最小机内开关提供触发点。
> 方法：只读 `firmware/decoded/03_program.bin`、`05_postboot1.bin`、
> rootfs1/PSM、37_focus_selec；不照搬 GX80 地址，不把未证实表当按键。
>
> 结论：**没有找到可确认的 key scan 候选**。以下是已排除项和剩余方向。

## 1. 已排除

| 候选 | 证据 | 结论 |
|---|---|---|
| postboot1 UI 事件 `0x6D101..0x6D108` | handler `0x4803B68` 把 payload `+0xC..+0x18` 复制到 `global+140*i`；`0x48032A0` 同；`0x48033DC/0x48033E6` 处理 4 条 `u16[+0xC]` 计数；`0x480396A` 4×140 B 样式记录 | 图像/样式参数事件，不是按键 |
| `0x847F0034` | 上述 UI 循环的 getter 后钩子 | 参数事件钩子，不是按键钩子 |
| postboot1/focus_selec KEY 调试串 | `0x0F9178`/`0x1757C4`/`0x17B87C`/`0x154B900`；无直接 4B 指针/候选基址命中 | 调试/资源文本，不能反推扫描码 |
| rootfs1 菜单 XML | `MC381_allmenu.xml` 206,925 B；无 `<button>/<key>/key="/assign/KEY_PLAY`；只有菜单 item + `func_type` | 菜单树，不是按键表 |
| PSM XML | 只有 DLNA/UPnP action，无 `KEY_*` | 不是按键表 |
| postboot1 `0x04BCB940` | 50 项指针，前 23 项是可分配功能名（`KEY_SHUTTER_FULL`…`KEY_Q_MENU`/`PICTURE_QUALITY`），后 20+ 项指向浮点表；无直接 xref | 按钮分配/动作表，不是扫描码表 |
| key-name 表索引 | `0x048F60E8` 113 项；`KEY_PLAY` idx 107 只是名字表索引 | 不能当扫描码 |
| program 任务/描述符表 | `0x040E33D0` 附近入口：`0x03FAC2B5`/`0x03F7AF4F` 在 program 范围外；`0x0421528F`/`0x042152C5` 反汇编为 `vmov/vcvt/vmla` 浮点图像代码；`0x042266E5` 反汇编为空/数据；`0x04226707` 是普通函数；只有 UI 任务 `0x047F0025`（stack `0x06C25FF0`）可确认 | 不是纯任务表，不能据此找 key scan |
| `37_focus_selec.bin` | 文件头是 MBR；FAT12 boot sector 在 `0x6600`（`FAT12` 在 `0x6636`），分区 LBA `0x33`、类型 `0x01`；根目录 `DCIM`/`MISC`/`PRIVATE`，含 `P1000001.MP4` 21,527,446 B 和 AVCHD 目录 | **模拟 SD 卡镜像/测试媒体，不是固件**；`0x154B900` 的 KEY 串在 FAT/视频数据里，不是代码 |
| program boot | `0x04000000` 是 ARM `ldr pc,[pc,#0x74]` 启动跳转，不是标准异常向量表 | 没有从向量表直接得到 key IRQ |

## 2. 剩余候选（未证实）

1. **program 里的固定 key code 枚举**：可能不是 key-name index，
   而是扫描函数自己的小整数常量。尚未找到该枚举/扫描函数。
2. **子 MCU/I2C key 协议**：按键可能由子 MCU 扫描后通过 I2C/UART
   上报；协议/消息格式未找到。
3. ~~`37_focus_selec.bin`~~：已确认是 MBR+FAT12 **模拟 SD 卡镜像**
   （21.5MB 测试视频），不是固件；KEY 调试串在视频/ FAT 数据里，
   不能作为 key scan 代码。**排除**。

## 3. 外部资料

在线只找到一份**付费**服务手册：Panasonic **DSC1905010CE**
（G90/G91/G95，2019，62 页 + parts list + schematics，USD 9.99，
Zeus Manuals）。ManualsLib 只有 owner's manual；Elektrotanya 无结果；
没有免费 PDF。未购买、未使用。

## 4. 结论

- 现有静态数据层没有可确认的 key scan 候选；继续在这些表里猜会违反
  “不乱猜”。
- 要闭环，需要以下之一：
  - 服务手册的 block diagram/schematic，确认按键扫描 IC/子 MCU；
  - 对 `37_focus_selec` 建立加载基址/资源表并继续拆；
  - 一次只读实机 key queue/RAM diff（用户暂不实测）。
- 最小机内开关仍被 key scan 阻塞；`0x6D10x`/调试串/按钮分配表都不能用。

## 5. 复现

```bash
python g95-tools/g95_ui_key_path.py        # UI 参数循环回归
python g95-tools/g95_rootfs1_extract.py    # 菜单 XML 提取
```
