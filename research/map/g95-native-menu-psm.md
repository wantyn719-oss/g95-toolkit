# G95 原生菜单组件：rootfs2 `/usr/pvc/bin/psm`（2026-12-12）

> 只读提取/字符串分析；不碰相机、不刷机。
> 目的：验证“在原生菜单里加一项”的可行性，而不是继续猜 program 级 MENU。

## 1. 发现

- rootfs2（`33_rootfs2.bin`，squashfs/LZO）里有一个 ELF：
  `/usr/pvc/bin/psm`
- 大小 409,220 B；SHA-256
  `d8084b9ca8765c86eb5ed26311ee517e4e0f702b9459dcc237669aaf7ca83aff`
- 类型：ELF 32-bit LSB executable, ARM, EABI5, dynamically linked,
  interpreter `/lib/ld-linux.so.3`, for GNU/Linux 3.18.0, **stripped**。
- 已提取到 `archive/analysis_tmp/psm.bin`。

## 2. 关键字符串

| 文件偏移 | 字符串 | 含义 |
|---|---|---|
| `0x410dc` | `PsmCmd_GetinfoAllmenu` | 获取全菜单 |
| `0x411a4` | `/etc/menuxml/MC381_allmenu.xml` | **G95 的菜单 XML 路径** |
| `0x4175c` | `PsmCmd_GetinfoMenulist` | 菜单列表 |
| `0x43808` | `PsmCmd_Setsetting` | **设置命令入口** |
| `0x45694` | `setsetting` | `cmd_mode` 字符串 |
| `0x501b4` | `allmenu` | 菜单类型 |
| `0x53830` | `cam.cgi?mode=setsetting&type=liveviewsize&value=vga` | **HTTP API 形态** |
| `0x55...` | `PsmXml_getMenulistBody*` | 菜单 XML 生成函数名 |
| `0x57b10` | `<item id="menu_item_id_%s_%s" ...>` | 菜单项 XML 模板 |
| `0x5f5b0` | `<closemenu mode="%s" />` | 关闭菜单 XML |

字符串里出现 `cam.cgi?mode=setsetting`，说明 `psm` 至少承担
**手机 App / 网络 API 的菜单服务**：读同一份 `MC381_allmenu.xml`，
把菜单列表以 XML/HTTP 形式暴露给 App，并接收 `setsetting` 命令。

## 3. 尚不能下的结论

- `psm` 是不是**相机屏幕上那个菜单**的解析器，还没证明。
  它可能只是网络菜单服务；屏幕菜单可能是另一个进程/二进制。
- 但它是目前最具体的原生菜单线索：它确实读 `MC381_allmenu.xml`，
  确实有 `PsmCmd_Setsetting`，而且运行在 Linux 用户态（rootfs2）。
- 如果屏幕菜单与 `psm` 共用同一份 XML/动作表，那么在 XML 里加一项
  就可能同时出现在屏幕和 App；如果屏幕菜单是另一个解析器，
  则还要找那个进程。

## 4. 下一步静态工作

1. 在 `psm.bin` 里找 `MC381_allmenu.xml`（`0x411a4`）的 xref：
   确认它用哪个 XML 解析器、`menu_item_id_*` / `func_type` /
   `cmd_mode` / `cmd_type` / `cmd_value` 怎么映射。
2. 找 `PsmCmd_Setsetting` 的分派：`cmd_type` → 哪个 RTOS 命令/IPC；
   这可能是我们能在 program 侧钩的“动作回传点”。
3. 在 rootfs1/rootfs2 里找**屏幕菜单**的进程/二进制：
   如果它也是 `psm`，A 线（原生菜单）可行性大幅提高；
   如果是别的进程，继续找它的 XML 解析器。
4. 只有找到“加一项 → 屏幕显示 → 选择后动作回到 RTOS”的完整链，
   才设计 rootfs 补丁/刷机实验；之前不动相机。

## 5. 对三条路线的影响

- **Delete / Playback 触发**：仍是当前的短期控制层方案；只读按键测试。
- **原生菜单**：从“不知道在哪个组件”变成“有具体候选 `psm`”，
  但还需要证明它就是屏幕菜单解析器，并找到动作回传点。
  这仍是独立的大工程，不是当前 128 KB 插件能直接完成的。
