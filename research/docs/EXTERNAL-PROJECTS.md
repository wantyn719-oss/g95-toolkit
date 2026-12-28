# 外部项目对标：NOVA（G85/GX80）与 Luminol（S5）

> 记录日期：2026-12-08。信息来自两个仓库的 README 与我们的项目记忆；
> 只作为**方法参考**，任何地址/常量都不可照搬。

---

## 1. NOVA — frxncyyy/nova

**目标机型**：DMC-GX80 / GX85 / GX7 II（即 G80/G81/G85 家族，同一台机器的地区命名）。
测试固件 1.2 / 1.3；版本不匹配会拒绝运行。

**架构（与 G95 项目当前形态一致）**
- 一次性准备：刷一个"轻微修改的 Panasonic 固件"作为底座。
- 开机时在卡上找 `GX80LDR.BIN`，拷进 RAM 执行；**只改 RAM，不写相机内存**。
- 没卡或删掉文件 = 完全原厂行为。
- 安全设计：启动失败下次自动跳过；按住 `DISP` 开机可跳过 NOVA。
- 配置放卡上 `NOVA.CFG`；用户 LUT 放 `LUTS` 文件夹（`.CUB`）。
- 服务接口 `04da:2370`；临时服务模式为 P 档 + 按住 `PLAYBACK + AF/AE LOCK + RIGHT`。

**已实现功能**
- 82 种胶片模拟 + 14 种 Lumix 风格（真实 3D 色彩表、强度控制、色调曲线/色卡预览）
- Film WB（暖/色调滑块）、仅 JPEG 的胶片颗粒
- 实时 LUT（300+ 内置 + 用户 .cube）、V-Log L / V-Log L (709)、隐藏 Cinelike D/V、L.Monochrome D
- 色调调谐器、8 段色彩混合器、实验性纹理/细节
- 视频：Open Gate 4:3 24p 3328×2496（1.11×裁切）、真 4K 24.00p、全宽 23.98/24.00p、4K 码率 125/150/200 Mbps、隐藏 FHD 200 Mbps ALL-Intra、无 29:59 限制、Synchro Scan 0.1 Hz 步进、麦克风自动电平关闭、红色录制框、构图线/安全区
- 曝光：M 档曝光补偿、Auto ISO 与最低快门限制、测光模式曝光偏移、AF 点放大、夜间模式
- NOVA Fn（32 个可分配功能）、设置备份到卡
- 大图标触屏菜单（S9 风格，覆盖 145 项设置 + My Menu）、菜单主题、多语言、启动指示、快门数
- USB 1080p30 网络摄像头（Windows/macOS/Linux，OBS/虚拟摄像头/MJPEG）

**限制**
- 模型专用：功能是为 GX80 固件地址硬编码的，不是通用插件框架。
- 一次性准备会重写固件两次，断电有变砖风险；移除 NOVA 同样有风险。
- 部分功能实验性（高码率需要 V60+ 卡）。
- 许可证 MIT + Commons Clause（不可售卖）；网络摄像头部分 GPL-2.0。

---

## 2. Luminol — LumiMod/Luminol

**目标机型**：DC-S5 / S5D，官方固件 V2.90。

**架构**
- 刷一次"防砖底座"（bootloader/dock 固件）。
- 功能全部是 SD 卡插件，用 `MODS\LIST.TXT` 启用/排序；升级插件不用重刷。
- 拔卡 = 100% 原厂行为。
- 钩 Venus Engine，NEON/SMP 优化；Safe-Updater 23 分区硬锁 + 离线恢复通道。
- 开发工具：QEMU 虚拟相机、SDK、USB-C PTP "DevLink" 热加载/调试。

**已实现功能**
- `lut17`：实时 3D LUT 预览 + JPEG 输出 + EXIF + 快速切换
- `v_patch`：去 30 分钟限制、10-bit、6K Open Gate 23.98p、400M ALL-I
- `sfx`：28 个提示音槽、对焦音静音
- `flash`：TTL 延迟优化、解锁 60fps 限制、支持 120Hz
- `menu_bg`：960×640 菜单壁纸
- `wfm`：硬件波形图/矢量示波器（零 CPU 像素开销）
- `cinhud` 录制 HUD、`dualiso` 手动双原生 ISO
- `spktr` SpektraFilm 物理胶片模拟引擎（20 胶片 × 8 相纸，Beta）
- `lumixlab`：BLE/USB-C/Wi-Fi 连接 LUMIX Lab，不改 EEPROM
- `netssh` 无线调试、`shutoff` 关机合快门、`LidarEye`（Beta，仅 QEMU 验证）
- 原生中文菜单

**限制**
- 部分插件 Beta/不稳定；FAT32 需 8.3 短文件名；卡根目录必须干净。
- 绝不能放 `MC801e.upd`（永久抹工厂校准）。
- 刷机有风险，建议先备份 EEPROM。

---

## 3. 与 G95 项目的关系

**已追平的部分**：刷一次底座 + SD 卡加载器 + RAM 执行 + 拔卡回原厂。
G95 已实机验证（probe24 / 阶段 48），核心机制与 NOVA 同级。

**差距**：
- 功能实现（NOVA 82 胶片模拟、Luminol 实时 LUT/视频解锁等）—— 需要逐个逆向 G95 的对应表/函数。
- 插件框架（Luminol 的 LIST.TXT、SDK、QEMU 测试环境）。
- 安全设计（失败跳过、DISP 跳过、日志、配置/资源目录规范）。
- 安装器体验（一次性准备、驱动、服务模式引导）。

**可移植性分层（G95）**

| 层级 | 功能 | 判断 |
|---|---|---|
| 高概率 | 胶片模拟/LUT、隐藏 Cinelike D/V、提示音、菜单壁纸、构图线/HUD、曝光工具、自定义 Fn、码率表扩展、4K 24p、4:3 Open Gate | 同代 G 系列已证；方法复用，地址重找 |
| 有条件 | 10-bit 4:2:2 / ALL-I / MOV、更高码率、实时 LUT 预览性能 | 取决于 G95 编码器/预览管线，必须实测稳定性 |
| 低/不可能 | 6K Open Gate、4K60p、全幅 4K、10-bit HDMI、RAW、PDAF | S5 硬件优势或 G95 物理上限 |

**直接借鉴清单**
- NOVA：SD 加载器架构、失败跳过/DISP 跳过、`NOVA.CFG`、LUT 目录、安装器思路。
- Luminol：`LIST.TXT` 插件注册表、插件头/API、QEMU 虚拟相机、Safe-Updater、实时 LUT 与硬件示波器实现思路。

---

## 4. 来源

- https://github.com/frxncyyy/nova
- https://github.com/LumiMod/Luminol
- https://github.com/anthtogs/lumix-g9-ram-unlocker （2026-12-19 加；只读克隆在 `third_party/repos/g9-ram-unlocker/repo`，
  索引 `research/map/prior-art-g9-ram-unlocker.md`；参考其“RAM 换规格键开 10-bit 4:2:2、改码率、
  一帧内原子挂钩、先比对原值再写”的做法；仓库里的程序一律不运行）

> 以上功能清单来自仓库 README，可能随上游更新变化。任何移植都必须以 G95 本机固件
> 的实际反汇编与实机验证为准（铁律 5：外部项目常量只当线索）。
