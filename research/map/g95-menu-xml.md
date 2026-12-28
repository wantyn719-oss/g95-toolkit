# G95 菜单 XML 提取与检查（2026-12-10）

> 目的：从 rootfs1 的 `/etc/menuxml/MC381_allmenu.xml` 找“物理键 → 动作”
> 表，作为正常模式 key scan 的替代入口。
>
> 结论：**菜单 XML 只有菜单树/处理器，没有按键表**；key scan 仍不在
> rootfs1/PSM 的 XML 里。

## 1. 提取方法

rootfs1 是 squashfs + LZO；本机没有 `lzo` 模块。用纯 Python LZO1X
解码器（按 Linux `lzo1x_decompress_safe.c` 的状态机移植）喂给
`PySquashfsImage`，避开第三方二进制。

```bash
python g95-tools/g95_rootfs1_extract.py
# -> archive/analysis_tmp/MC381_allmenu.xml
```

- 输入：`firmware/decoded/32_rootfs1.bin`（squashfs, block 128 KiB, LZO）
- 输出：206,925 B，SHA-256
  `33583d2a4455ccad4c3513b413edd33f167e9104cbbffe4051799ad53643b5e7`
- LZO 解码器：`g95-tools/lzo1x_py.py`（safe bounds；最后一块不强制
  block_size）

## 2. XML 内容

- 根：`<camrply><menuset model="G90" version="2.0" date="20190220">`
- 结构：`<mainmenu>` / `<photosettings>` / `<item id title_id
  func_type cmd_mode cmd_type cmd_value>` / `<group>` / `<language>`。
- 统计（2026-12-10）：
  - `func_type="..."` 67 处，值如 `submenu`、`select`、
    `sp_embeded_connection_settings`、`sp_embeded_playview_settings`；
  - `<button` 0、`<key` 0、`key="` 0、`code="` 只有 `<language code=...>`、
    `assign` 0、`KEY_PLAY`/`KEY_Q_MENU`/`KEY_WB` 0。

## 3. 结论

- 这份 XML 是**菜单树**，不是按键映射；`func_type` 是菜单处理器名，
  不是物理键码。
- PSM 里的 XML 也是 DLNA/UPnP action，不含 `KEY_*`。
- 所以 rootfs1/PSM 的 XML 不能直接给出正常模式 key scan 的按键表。
- key-name 字符串表仍在 program `0x048F60E8`；它的消费者/索引表仍未找到。
- 下一步静态方向：program 里 key-name 表的消费者，或 `focus_selec` 的
  加载基址/资源表；不能把菜单 `func_type` 或 `0x6D10x` 当按键。

## 4. 复现

```bash
python g95-tools/g95_rootfs1_extract.py --path /etc/hostname \
  --out archive/analysis_tmp/hostname
```

工具只读 squashfs；不碰相机/SD 卡。
