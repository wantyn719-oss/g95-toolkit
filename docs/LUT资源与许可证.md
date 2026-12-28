# LUT 资源与许可证

> 一句话：**开源许可证（MIT/CC0）的 LUT 可以随工具分发；厂商官方 LUT 和达芬奇内置 LUT 只能自己下载使用，不能再分发。**
> 本工具内置 **Nova 326 + Film-Luts 24**（MIT / MIT + Commons Clause）；厂商官方 LUT 不打包，只保留下载入口。

## 1. 收录原则

| 情况 | 能否收录/打包 | 说明 |
|---|---|---|
| MIT / CC0 / Apache 等明确许可证 | ✅ 可以 | 需要保留版权声明/许可证文本；CC0 最干净 |
| 仓库没写 LICENSE | ❌ 不可以 | 默认版权保留（All rights reserved） |
| 厂商官方 LUT | ❌ 不可以 | 免费下载 ≠ 允许再分发；通常只允许配合自家相机使用 |
| 达芬奇内置 LUT | ❌ 不可以 | 授权内置，复制/分发通常违反许可 |

## 2. 已验证可用的开源项目

| 项目 | 许可证 | 内容 | G95 使用建议 |
|---|---|---|---|
| [YahiaAngelo/Film-Luts](https://github.com/YahiaAngelo/Film-Luts) | MIT | G'MIC 胶片 LUT 合集（柯达 2383、Ektachrome、富士、黑白胶片等） | 选 0..1 / Rec.709 的 `.cube`；2383 已实测可转 |
| [frxncyyy/NOVA (G85)](https://github.com/frxncyyy/nova) | MIT + Commons Clause | G85/GX80 固件项目，`NOVALUTS.BIN` 内含 326 条 LUT | 免费使用/发布可以，不能售卖；不是松下官方 |

没有许可证的反例：`abpy/FujifilmCameraProfiles`（很流行，但仓库未写 LICENSE，不能打包）。

### 内置 Film-Luts 24 样例（通用名字版可任意混搭）

软件内置这 24 张 Film-Luts 表（不是整个仓库）；配合「通用名字版」可任意混搭：

Kodak 2383 / 2393、Fuji 3510 / 3513、Portra 160 / 400 / 800、Ektar 100、
Elite Color 200、Agfa Vista 200、Agfa Ultra 100、Lomo Redscale、
Kodachrome 25 / 64 / 200、Ektachrome 100VS、Elite Chrome 200、Agfa Precisa 100、
Polaroid 669 / 690、Ilford HP5 400、Ilford Delta 3200、Kodak Tri-X 400、Kodak T-Max 100。

- 来源：<https://github.com/YahiaAngelo/Film-Luts>（MIT，Copyright (c) 2024 Yahia）
- 许可证全文：`g95-wizard/assets/FILM_LUTS_LICENSE.txt`
- 每张表的源文件/CRC：`g95-wizard/assets/FILMLUTS_PACK_REPORT.json`
- 这 24 个名字编译在插件里；换表不会自动改名，任意改名需要后续通用名字插件。

## 3. 厂商官方 LUT：免费，但不是开源

松下、索尼、佳能、尼康、富士、Blackmagic、DJI 都提供免费 LUT，但：

- 许可一般只允许配合自家相机使用，**不允许再分发**；
- 绝大多数是 **Log 专用**（V-Log / S-Log3 / Canon Log / N-Log / F-Log / D-Log）；
- **G95 没有 Log**，拍的是普通 Rec.709 JPEG，直接套 Log LUT 会偏灰/偏色。

用法：去品牌官网搜对应 LUT（如“V-Log LUT”“S-Log3 LUT”），下载后按普通 `.cube` 导入；**不要把厂商文件放进本工具的安装包/仓库**。

## 4. 输入色彩空间

- G95 照片：普通 Rec.709 / 0..1 图像域 → 用给 Rec.709 做的 LUT。
- Log LUT（LogC/V-Log/S-Log3 等）→ 不能直接套在 G95 JPEG 上。
- 不确定时先拿一张试拍；偏灰、偏平、颜色怪，通常就是输入空间不匹配。

## 5. 商标与命名

“Kodak 2383”“Fujifilm”等是各自公司的商标。用名字描述“模拟风格”一般可以，但不要暗示官方授权/联名；本工具与柯达、富士、松下等厂商没有隶属关系。

## 6. 免责

这不是法律意见。公开分发前请自行核对每个 LUT 项目的许可证原文；如不确定，咨询律师。
