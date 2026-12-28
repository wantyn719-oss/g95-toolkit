# G95 固件功能目录（以固件自身为准，不需要看相机菜单）

来源：`/etc/menuxml/MC381_allmenu.xml`（rootfs1 解包所得，menuset model=G90 v2.0）
机器可读版：`research/map/menu_catalog.json`（384 个菜单项）

## 1. 固件实际提供的菜单项

- 总菜单项：**384**，全部可从 `mainmenu` / `photosettings` / `qmenu2` 到达，
  **没有"定义了但没挂到菜单"的隐藏项**。
- 设置类型统计（cmd_type）：drivemode 35、exposure 31、iso 27、sceneguide 24、
  filter_setting 23、creativectrl 22、pictsize 19、recmode 19、
  bracket_* 约 40、videoquality 16、whitebalance 16、colormode 12、afmode 12 等。

## 2. 照片格调（colormode，12 种，全部原厂）

`standard, vivid, natural, bw, l_bw, l_bw_d, scenery, portrait,
custom_detail, cinelike_d, cinelike_v, vlog_gamma`

相机菜单已确认全部显示 —— 这些是原厂功能，不是破解目标。

各项用途：
| 值 | 名称 | 特点 / 用途 |
|---|---|---|
| standard | 标准 | 通用直出 |
| vivid | 生动 | 高对比高饱和，风景/花卉 |
| natural | 自然 | 低对比接近真实，人像/后期 |
| bw | 单色 | 标准黑白 |
| l_bw | L.单色 | 层次丰富、深黑，胶片黑白 |
| l_bw_d | L.单色 D | 更高对比、强调纹理，戏剧化黑白 |
| scenery | 风景 | 绿/蓝更浓、锐度更高 |
| portrait | 人像 | 肤色柔和、对比低 |
| custom_detail | 自定义 | 自己调的风格槽 |
| cinelike_d | Cinelike D | 平、宽容度高，视频调色用 |
| cinelike_v | Cinelike V | 对比/饱和更高，视频直出用 |
| vlog_gamma | V-Log L | 最平，约 12 档，需 LUT/调色 |

## 3. 视频格式（固件只提供这些，没有 10-bit/ALL-I/MOV/Open Gate）

`videoformat`：AVCHD、MP4
`videoquality` 16 种：
- 4K：`mp4_24p/25p/30p_100mbps_4k`
- FHD：`mp4_50p/60p_28mbps`、`mp4_25p/30p_20mbps`、`mp4_25p/30p_10mbps`
- AVCHD：50p/60p 28M、50i/60i 17M/24M、24p 24M
`4kcrop`：off / 20 / 40（对应 1.0×/2.0×/4.0×? 以菜单值为准）
`aspectratio`：4:3 / 3:2 / 16:9 / 1:1
`recmode`：iA、P/A/S/M、创意控制、创意视频、C1/C2、场景指南

**固件菜单中不存在**：LUT 加载、View Assist、波形图/矢量示波器、10-bit、
ALL-I、MOV 封装、HDR、VFR、Open Gate、变形宽银幕。这些不是"隐藏项"，
而是菜单定义里就没有 —— 要做只能写插件/改格式表。

## 4. NOVA（G85/GX80）已实现 vs G95 现状

| NOVA 功能 | G95 固件现状 | G95 实现路径 |
|---|---|---|
| Cinelike D/V | ✅ 原厂已有 | 无需做 |
| V-Log L | ✅ 原厂已有 | 无需做 |
| 82 胶片模拟 / 300+ LUT | ❌ 无 LUT 管线 | 插件：解析 .cube/.VLT + JPEG/预览管线挂钩 |
| 4K 24p | ✅ 原厂已有（24p 100M） | 无需做 |
| 4K 125/150/200 Mbps | ❌ 菜单无 | 插件：格式表/编码器参数（高风险，需实测） |
| FHD 200 Mbps ALL-I | ❌ 菜单无 | 同上 |
| 4:3 Open Gate 3328×2496 | ❌ 菜单无 | 插件：传感器模式/格式表（高难度，需验证硬件） |
| 无 29:59 限制 | ✅ G95 本来无限制 | 无需做 |
| Synchro Scan 0.1Hz | 菜单未列出 | 可能已有/需查设置项 |
| 麦克风自动电平关闭、红色录制框 | 菜单未列出 | 插件：设置/OSD |
| 构图线/安全区/峰值 | ✅ 部分原厂 | 插件补齐 |
| M 档曝光补偿、Auto ISO 下限 | 菜单未列出 | 插件：设置 API |
| NOVA Fn（32 功能） | ❌ | 插件：自定义菜单/按键 |
| 大图标触屏菜单 | ❌ | 插件：OSD 菜单（工程量大） |
| USB 网络摄像头 | ❌（USB 2.0） | 需评估，优先级低 |

## 5. 工作顺序（"以上都要做"的执行计划）

1. ✅ 插件格式/loader v2（守卫 + CRC + load-once）
2. ✅ 固件功能目录（本文件）
3. **LUT→JPEG + 配方槽位**（核心功能；先找 JPEG 编码/RAW 开发管线）
4. 中文菜单（先确认语言列表是否已含中文；XML 已有 zh-CN 文本）
5. 视频格式/码率（格式表 + 编码器；高风险，最后做）
6. UI 类：构图线/HUD/菜单壁纸/提示音
7. fpSup 式优化：验证 `A:\settings.lcs` 等卡上启动配置 → 争取免刷机入口；
   USB Shell；浏览器版 card-composer
8. 官方包回刷实测 + 一键安装器（PC 软件）
