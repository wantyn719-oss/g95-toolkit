# 功能逆向状态审计（离线工作到此为止的边界）

日期：2026-12-08（晚）。目标：把不需要用户决定/测试的离线工作全部做完，
列出只剩硬件测试或产品决策的事项。

## 1. FS 写入（✅ 2026-12-08 实机通过）

- `fs_write = 0x42E8552`，签名与 fs_read 平行。
- 打开语义（已验证）：
  - 新建文件：`r3=1, [sp]=0`（0x402）→ 文件创建成功但返回 0xA406、无句柄。
  - **写已存在文件：`r3=1, [sp]=1` → 0x402 失败 0xA406 后自动重试 0x802，
    返回 0 + 可写句柄。**
- **probe31 实机结果（PASS）**：
  open-for-write=0、fs_write=0、写入 32B、open-for-read=0、fs_read=0、
  读取 32B、parse/close 全 0、handle `0x18D7DE70`、
  回读 `G95WRITE0123456789ABCDEFGHIJKLMN` 逐字节一致、guard `0x600D0000`。
- 归档：`research/evidence/probe31_success.json`、`g95-tools/g95_probe31_build.py`/
  `g95_probe31_check.py`；镜像 SHA `1e4d91b5…`，载荷 SHA `bdf81e3d…`。
- 注意：绝不能在按键线程调用会阻塞的 FS 接口（probe29 教训）。

## 2. LUT / JPEG 管线（基址已解决，目标组件已排除）

## 2. LUT / JPEG 管线（基址已解决，目标组件已排除）

**已解决（2026-12-08，实机只读 RAM 校验）：**
- postboot2 的执行基址是 **VA 0x04C30000 / PA 0x84C30000**，文件 1:1 载入，
  代码起点 VA `0x04C3001C`。证据：服务模式下 `0x84C30000` 起 10 个采样点
  各 1024 字节与 `06_postboot2.bin` 完全一致；文件内 90.1% 的 0x04xxxxxx
  指针映射回文件范围。
- 由此，postboot2 的全部地址 = `0x04C30000 + file_offset`。
  此前 `0x04D0C000` / `0x04FB815C` 的推断作废。
- **139 条完整 C++ 签名串**已提取并按日志引用定位到方法（见
  `research/map/postboot2-map.md`）：`StcCodecControllerEncMov::open`
  `0x04E96B38`、`::start` `0x04E96C20`、`::inputStream` `0x04E96DEC`、
  `StcCodecEncMovMultiOutputController::open` `0x04EDA114`、`::fileCut`
  `0x04ED940C`、`StcApiSequencer::doWriteRec` `0x04DB5ED0`、
  `::changeVideoSamplingFrameRate` `0x04DB5AA8`。

**已排除：**
- 固件里没有 `LUT_3D_SIZE`/`LUT_1D_SIZE` 等 VLT 解析字符串 → 无原生 VLT 解析器。
- **postboot2 里没有 `StcCodecControllerEncStl` 方法**。0x381138/0x381164
  两条 `StcCodecControllerEncStl …` 只是状态机日志格式串（`State:%s -> %s`），
  不是 RTTI，也没有方法入口引用。静图 JPEG 编码不在 postboot2。
- postboot1 的 JPEG 头（0x2C5EF6，含 JFIF/Ducky/Adobe/DQT）位于资源表，
  是嵌入式资源，不是编码器。
- **postboot1 载入位置已实测确定：PA 0x847F0000 / VA 0x047F0000**，
  文件 1:1 载入；文件内 21,082 个指向本段的 dword **100%** 映射回文件
  范围。它与 program/postboot2/3/4/5 在 RAM 中连续排列（见
  `research/map/postboot2-map.md` §7）。旧推断 0x047D1000 作废。
- postboot1 是 **UI/OSD + 图形栈 + 音频提示** 组件（`FDL Font`、
  `EGL_DMP_*`/`GL_OES_*`、`Audio Test`、`MOVIE ERROR`），**不含 C++
  方法签名，也不是静图编码器**。
- 标准 JPEG 量化/Huffman 表只出现在资源里，ARM 侧没有软件编码器特征。

结论（2026-12-08 审计完成，详见 `research/map/still-jpeg-pipeline.md`）：
**静图 JPEG 由硬件编码器（Venus Engine）产生，活动 ARM 组件里没有软件
RGB/YUV→JPEG 编码器，也没有可供 LUT 注入的颜色处理阶段。**
- `program` 只有 `a:\%08d.jpg` 模板、Exif 资源表和 `VENUS 12bit CCD IMAGE`
  字段 → 只做文件/Exif 封装；全组件找不到标准 JPEG 量化表。
- `postboot2` 的 STC 层有 `EncMov`/`DecStl`，**没有 `EncStl`**。
- 唯一的 `img_jpeg.c`/`avp_stl_*` Thumb-2 代码在 32MB `focus_selec`
  组件里；该组件是 FAT12 演示卡镜像（GX8 样片），这些代码位于已分配簇的
  **旧固件残留**中，不属于 G95 V1.2 活动固件。
- AVP/APU 固件不在更新镜像的可分析部分（apu_boot 256KB、apu_inst 11KB，
  zimage/dtb/rootfs 无相关文件）。

因此“机内 LUT/富士胶片模拟”不是 SD 插件能解锁的软件项，而是成像硬件/
固件能力边界；若要走，只能逆向/替换成像子系统固件（当前无副本）或改在
PC 端 RAW 后期。无需 Ghidra。

## 3. 视频格式表（访问者已找到，仍无菜单映射）

已找到：
- postboot2 文件 0x366E90（VA 0x04F96E90）起是 56 条 20 字节记录
  `{rate, width, height, mode_id, flag}`：24/4096×2160/6,7；22/3840×2160/2,3；
  20/3840×2160/4,5；23/3840×2160/6,7；21/3840×2160/8。
- **访问者函数 0x04D2ABCC**（用 `movw/movt` 构造表地址）：按
  (宽, 高, mode, 标志) 反查**帧率**；唯一调用者 0x04D2AC8C。
  这证明 4096×2160 在编码器侧有定义，但它不是“菜单可选项表”。
- psm 的 videoquality 词汇表（77 项）与菜单 XML（16 项）的差异见 §2。

结论：还需要一次“改一个模式 → 实拍 30 秒 → 检查文件”的硬件实验，
或先找到 0x04D2AC8C 的入参来源。这是硬件测试，不是纯离线工作。

## 4. 中文菜单 / 设置 API（架构性阻塞）

- 菜单 XML（`/etc/menuxml/MC381_allmenu.xml`）已含 13 种语言，包括 zh-CN/zh-TW，
  中文标题完整。
- 解析 XML 的是 Linux 程序 `psm`（rootfs2，已 strip，无符号表）；
  相机自己的按键/OSD 在 RTOS 侧，两者通过未定位的 IPC 通信。
- RTOS 组件里没有 `zh-CN` 字符串，语言选择很可能在 Linux 侧或由数字代码控制。

结论：要做“强制中文”或“加菜单项”，需要定位 psm↔RTOS 的 IPC/设置传递，
或改 rootfs（需要重新打包+刷机）。两者都超出纯离线静态分析，属于产品决策/
硬件测试。

## 5. 已完成的离线交付（无需用户）

- 底座 loader v2（守卫/CRC/load-once）+ 实机验证
- 安装器 v1（单文件 EXE、五步向导、本地补丁构建、USB 策略注入、验证）
- 插件 SDK（格式、构建器、示例；与实机插件逐字节一致）
- 完整固件功能目录（384 项）+ NOVA/Luminol/fpSup 对标
- rootfs 解包工具（纯 Python LZO）+ 菜单 XML + psm
- **postboot2 运行时映射 + 139 条符号 + 7 个关键方法地址**
  （`research/map/postboot2-map.md`，实机 DDR 校验）
- FS 写入语义 + probe30 待触发

## 下一步（按优先级）

1. 触发 probe31（一次按键）→ 确认 FS 写入。【需要用户：按一次快门】
2. ~~postboot1 载入实例定位~~ ✅ 已完成（0x847F0000）。UI/OSD 图形栈在
   postboot1；静图/LUT 编码改查 `program` 或硬件编码器。
3. psm setsetting 报文编码已解析（220 项类型表、value 异或+hex、0x3E0
   事件包、Unix socket 路径）；下一步可据此做 rootfs/XML 隐藏模式补丁。
4. 视频：找 0x366E90 表的偏移式访问者，或 psm→RTOS 设置 ID 链。
5. 中文菜单：决定是否投入 IPC 定位或 rootfs 重打包。
