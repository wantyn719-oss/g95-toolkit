# 控制层入口 prior-art：Luminol（S5）与 GX9 NOVA 菜单

> 日期：2026-12-11。P1.1 记录。只读源码/文档，不碰相机。
> 目的：为 G95 的“入口/菜单”找两条可复制的真实做法，避免再猜按键。

---

## 1. Luminol（S5）——借原厂菜单项，不改 rootfs

来源：`third_party/repos/luminol`（commit `292e96e`）。

### 1.1 入口：复用“在线使用手册”，不是新增 XML 项

- 原厂菜单项：`设置 → 其他 → 在线使用手册`
  （S5 地址：`0x0685942A: bl 0x068A35A6`）。
- Luminol 把这条 `bl` 换成自己的 trampoline：
  - `ui_hook_online_manual(mode, flag)` 调 `s5_ui_open(S5_UI_PAGE_ROOT)`；
  - 返回后走 `0x0685942E`，原厂菜单流程继续，Luminol 的 UI 叠在上面。
- 关键点：**没有改菜单 XML，没有重打包 rootfs，没有改 NAND 里的菜单资源。**
  只是把现成菜单项的动作调用点接走。

来源：
- `sdk/src/s5_ui_mgr.c:2320` `ui_hook_online_manual`
- `docs/guides/core-engineering.md:107`
- `docs/user/install-and-rescue.md:21`

### 1.2 改名：运行时 hook OSD 字符串查询

- 原厂字符串 ID `0x084A` = “在线使用手册 / 線上手冊 / Online Manual”。
- 运行时 hook `05_postboot1` 的：
  - `0x073636F2` `s5_fw_osd_get_str`
  - `0x073636AC` `s5_fw_osd_get_char`
- 当 `str_id == 0x084A` 时返回 UTF-16LE 的 `Luminol`。
- 关键点：**不修改 `20_osdover.bin` / `05_postboot1.bin` 的 NAND 内容**，
  只改 RAM 里的函数入口。

来源：
- `sdk/src/s5_ui_mgr.c:2759` `ui_hook_osd_get_str` / `ui_hook_osd_get_char`
- `docs/guides/core-engineering.md:108`

### 1.3 UI 与按键

- UI：自己画全屏（960×640），OpenVG/EGL；在 `eglSwapBuffers`（`0x064C3CDA`）
  前做 overlay。
- 按键：hook 物理按键 poll ticker `0x06642F5C` + 四路分发
  `0x0663EB5A` / `0x0663E87E` / `0x0663FE34` / `0x0663E3A6`，
  菜单打开时吞掉无关键（防穿透），进入后 200 ms 屏蔽窗吸收残留按键。
- 没有用 key-scan 内部改 `ks` 的做法；它在按键发布/分发层拦截。

来源：
- `sdk/src/s5_ui_mgr.c` 顶部注释与 `ui_hook_soft_key` / `ui_hook_heartbeat`
- `docs/guides/core-engineering.md` §3.2

### 1.4 底座/插件模型

- 一次性底座只改 `[03] program` + `[30] rootfs1`（46/48 分区 0 字节差异）。
- SD 卡：`S5_DK.BIN` + `MODS/LIST.TXT` + `.s5p` 插件；`LIST.TXT` 白名单/顺序；
  连续 2 次异常重启进 safe mode。
- 日常加功能只换 SD 插件，不再刷机。

来源：`README.md`、`docs/guides/plugin-development.md`。

---

## 2. GX9 NOVA 菜单——最接近 G95 的同代样本

来源：`third_party/repos/gx9-nova-menu`（commit 见仓库）。

### 2.1 底座

- 一次性刷机只改 `0x0407D030` 的一条 `bl`：
  - 原：`bl 0x0407C8EE`
  - 改：`bl 0x03E9F000`（152 B stub）
- 整包相对官方 Ver.1.5 只差 4 处 / 189 B；语义改动只有 5 B。
- 卡挂载回调 → stub 读 `GX9LDR.BIN` → 校验 `GXLD` 魔数/自校验尾 → 清缓存 → 跳载荷。
- 任何一步失败尾调用原函数，行为与官方一致。

来源：`README.md` “它是怎么工作的”；`CURRENT.md`。

### 2.2 显示接管

- hook EGL 交换漏斗 `0x0480A442`（原 4 字节 `40 4a 70 b5` = `0xB5704A40`）。
- 冻结原上屏，按自己的内容合成，再写回调用者的 `*out`（索引语义保持）。
- 退出时写回原 4 B + 清 I-cache。
- 这是“自己画菜单”的关键：不需要原厂菜单项，也不改菜单 XML。

来源：
- `port/gx9/hookdraw/sites.h:43` `FUNNEL 0x0480A442`
- `port/gx9/navanav/navanav.c:85`

### 2.3 菜单/按键

- 菜单：9 页 / 47 行 / 147 值；864×480 面板 1:1；中文 UI；值编辑/持久化。
- 按键：读按键发布块；8 键；`MUTEKEY` 静音原厂按键；上下选行、左右翻页、
  改值、退出。
- 不写 flash；载荷 ≤1 MiB RAM。

来源：`README.md` “现在能做什么”、`CURRENT.md`、`port/gx9/keyprobe.py`。

### 2.4 对 G95 的意义

GX9 与 G95 同代（同 IMX269 世代、相近固件架构），它的“显示漏斗 + 按键块 + 自绘菜单”
比 G85/NOVA 的 720×480 OSD 更接近 G95 的实际显示路径。G95 已定位：

- UI present 包装 `0x048F1AD0`，`eglSwapBuffers` impl `0x049111AA`；
- OSD/GFX plane：`SetOsdDisplaySource` PA `0x04048CFA`、
  `SetGfxDisplaySource` PA `0x04048FCC`；
- visibility `0x041CFD62` / applier `0x041CFB8A`；
- plane 描述符表 `0x07F9F920`；UI 显示状态 `0x07E67C84`；
- surface 1024×768，YUV semiplanar；不要直接写 EGL/DMP surface，
  用 OSD/GFX plane 自己的 buffer。

来源：`research/map/g95-display-osd-static.md`。

---

## 3. G95 的事实与差距

### 3.1 菜单 XML 是数据，动作不在已解 RTOS 组件里

- rootfs1 有 `/etc/menuxml/MC381_allmenu.xml`（206,925 B），
  结构是 `submenu` / `select` / `setsetting` / `title`。
- “帮助”项：`menu_item_id_help` / `title_id="title_help"`（英文 `Help`）/
  `func_type="sp_embeded_help"`。
- 但在 `03_program`、`05_postboot1`、`06_postboot2`、`09_postboot5` 里
  **找不到** `menu_item_id_help` / `sp_embeded_help` / `title_help`；
  只有 rootfs1 的 XML 本身含这些字符串。
- `09_postboot5` 里的 `menu_item_id_*` 是设置项 ID 表（996 条，含
  `menu_item_id_crtv_ctrl` 等），**不是** XML 菜单树；其中的 `setsetting`
  是网络消息，不是菜单动作。
- 结论：G95 的菜单树解析/动作分派**很可能在 Linux/rootfs 或 APU 侧**，
  不在当前 128 KB SD 插件能直接 `bl` 钩的 program/postboot 代码里。
  这与之前 program 级 MENU 候选全部失败互相印证。

### 3.2 按键事实

- 正常模式 key-scan 调用点 `0x83F78EF6`，只读钩子安全；
  MENU = `ks[0]/ks[1]` 的 `0x10`。
- key 事件 ring writer `0x04332762`；消费者未在 program/postboot 找到，
  很可能在 GUI/APU 侧。
- **禁止**在 key-scan 内部改 `ks`（sender 点会半按死机）。

来源：`research/map/g95-key-scan-found.md`、`research/map/g95-ui-key-path.md`。

---

## 4. prior-art 对照表

| 项 | Luminol（S5） | GX9 NOVA 菜单 | G95 对应/差距 |
|---|---|---|---|
| 入口 | 复用“在线使用手册”菜单项 `bl` | 卡挂载 + 显示接管，无菜单项 | 菜单 XML 在 rootfs1，动作不在已解 RTOS 组件 |
| 改名 | hook OSD `get_str/get_char`，str_id `0x084A` | 不需要（自绘） | OSD 字符串函数未定位到同型 |
| 显示 | OpenVG overlay @ `eglSwapBuffers` | 冻结/替换 swap funnel `0x0480A442` | present `0x048F1AD0` / `0x049111AA`；OSD/GFX plane 已定位 |
| 按键 | poll ticker + 四路分发，吞键 | 按键发布块 + `MUTEKEY` | key-scan 只读钩子 `0x83F78EF6`；ring `0x04332762` |
| 底座 | `program` + `rootfs1` 一次性 | `program` 一条 `bl` + 152 B stub | 已有 `68eb2f0a` 底座 + SD 插件 |
| 日常加功能 | SD `.s5p` + `LIST.TXT` | 换 `GX9LDR.BIN` | 换 `G95LDR.BIN`（已可用） |

## 5. 结论

1. Luminol 的“原厂菜单入口”**不是加 XML 项**，而是借现成菜单项 + 运行时改名；
   所以“必须重打包 rootfs1”这个前提不成立。
2. 但 G95 的菜单动作不在已解 RTOS 组件里，A 线（借原厂菜单项）目前**找不到可钩的调用点**；
   要继续 A 线，必须进入 Linux/APU 侧的逆向，成本和不确定性都高。
3. GX9 的“卡载荷 + 显示接管 + 自绘菜单 + 读按键”是 G95 最近的同代样本，
   且 G95 的显示/按键地址已经定位到函数级；B 线有可复制的蓝图。
4. 因此 P1.2 的可行性结论应为：**B 线优先**；A 线保留为后备，不在没有新证据时硬撞。
