# rootfs/菜单补丁可行性（决策备忘，2026-12-08）

> 目的：隐藏视频模式 / 中文菜单只能走“改 rootfs + 刷机”这条路。
> 本文只做**离线可行性评估**，不执行任何刷写；是否投入由用户决定。

## 1. 要改什么

- 文件：`/etc/menuxml/MC381_allmenu.xml`（rootfs1，squashfs 内，
  解出后 0x3284D = 206,925 字节）。
- 菜单项是数据驱动的：

  ```xml
  <item id="..." title_id="..."
        cmd_mode="setsetting" cmd_type="videoquality"
        cmd_value="mp4_30p_100mbps_4k" />
  ```

  追加 `cmd_value` 为 77 项词汇表中的隐藏模式即可让菜单出现该项。
- 已知 77 项里 G95 菜单只用了 16 项；隐藏项包括：
  `mov_24p4096x2160`、`mov_59.94p2160`、`mov_50p2160`、
  `mp4_24p4096x2160_lpcm`、`mp4_59.94p2160_lpcm`、
  `120p_80mbps`、`100p_80mbps`、`200mbps` 等。
- ⚠️ 新 item 需要 `title_id` 对应的 OSD 文案；现有 XML 没有这些文案，
  最省事的做法是**改现有 item 的 cmd_value**（标签会不匹配），或只加
  `title_id` 复用现有近似标签。

## 2. 技术障碍：squashfs 是 LZO 压缩的

- rootfs1：squashfs 4.0，compression id 3（LZO），4,194,304 字节。
- 解包已有（纯 Python LZO1X 解压 + PySquashfsImage）。
- **重打包缺工具**：
  - 方案 A：实现 squashfs 4.0 写入器（Python），所有数据块以
    “未压缩”标志写入（内核支持逐块未压缩，即使超级块声明 LZO）。
    元数据块也写成未压缩。工作量：中高（inode/dir/fragment/id 表）。
  - 方案 B：实现 LZO1X 压缩器，原位替换文件块 + 更新 inode/元数据。
    工作量：高（压缩器 + 元数据重写）。
  - 方案 C：找 Windows 版 `mksquashfs`（静态二进制）。当前网络下载
    受限，未验证可得。
- 结论：需要先做**离线 squashfs 写入器**，这一步不需要相机。

## 3. 刷写与回退

- 刷写流程与现有底座相同：本地重建 UPD（只改 rootfs1 组件 + 目录 SHA +
  外层 CRC）→ `arm2` 注入 policy → 拔 USB → 回放键 → 进度条。
- 回退：官方 `MC381.upd`（签名有效）随时可刷回；通道 4 已实测可触发。
- 风险：rootfs1 坏 → Linux 不启动 → 相机黑屏/无法进菜单；靠官方救砖包
  恢复（已验证的救援路径）。
- **任何实机刷写仍需用户明确授权。**

## 4. 建议的最小验证顺序

1. 离线实现 squashfs 写入器，重打包 **未修改** 的 rootfs1，
   与官方镜像逐字节对比（目标：结构等价，不要求字节相同）。
2. 用 QEMU/usr 或自制解析器验证新镜像可被 PySquashfsImage 完整读出。
3. 只改一个现有 item 的 `cmd_value`（如把某个 4K 项改成
   `mov_24p4096x2160`），构建完整 UPD。
4. 用户授权后刷入，检查：菜单是否出现 → 选择后是否切换 → 实拍 30 秒
   → 检查文件分辨率/容器/码率。
5. 失败则官方包回退，记录结果。

## 5. 决策点

- 是否投入方案 A（Python squashfs 写入器）？
- 是否接受一次 rootfs 刷写实验（有官方包回退）？
- 隐藏模式即使菜单可选，也可能被 RTOS 拒绝或只改显示不改编码；
  需要第 4 步的实拍验证才能确认。
## 6. 追加发现（2026-12-08）：共享词汇表里的可试模式

psm 的 `videoformat` 值表（描述表项 93，9 个值）：
`avchd, mp4, **mov**, mp4_lpcm, mp4_4k, mp4_24p, mp4ed, mp4hevc, …`
→ **MOV 容器和 mp4hevc 在词汇表里存在**，G95 菜单只露出 avchd/mp4。

`videoquality` 的多套上下文值表里还有大量共享模式（多数属于 GH5/G9
等更高机型，G95 硬件不一定支持）：
- MOV 4K 100Mbps：`mov_30p_100mbps_4k`、`mov_25p_100mbps_4k`、
  `mov_24p_100mbps_4k` —— **与 G95 原生 MP4 4K 100Mbps 同码率/分辨率，
  只是容器不同，是硬件最可能支持的一组**。
- C4K（4096×2160）：`mp4_c24p_100mbps_c4k`、`mov_c24p_100mbps_c4k`。
- 10-bit / 200–400Mbps / 6K / 120p：`mov_*_10bit`、
  `mov_30p_400mbps_4k_10bit`、`mov_24p_200mbps_a6k_10bit`、
  `mp4hevc_30p_72mbps_4k_10bit` 等 —— 大概率超出 G95 硬件能力，
  仅作词汇表证据，不建议先试。

### 已生成的离线补丁样例

`archive/experiments/rootfs_patch/MC381_allmenu.hidden-modes.xml`
（206,925 → 208,024 字节，CRLF 保持，XML 解析通过）：

- videoformat 组新增 `mov`；
- videoquality 组新增 5 项：
  `mov_30p_100mbps_4k`、`mov_25p_100mbps_4k`、`mov_24p_100mbps_4k`、
  `mp4_c24p_100mbps_c4k`、`mov_c24p_100mbps_c4k`；
- 标题复用现有 4K 100Mbps 文案（功能验证够用，正式版需补 OSD 文案）。

**仍缺**：squashfs 重打包工具（见 §2）。补丁 XML 已就绪，工具完成后即可
构建只改 rootfs1 的 UPD。

