# G95 UI 动作分发器与只读记录插件（2026-12-11）

> 目标：不再猜物理按键 keycode，直接钩相机自己的 UI 动作分发器，
> 拿到 MENU/菜单动作的事件 ID；同时记录 0x54B 物理状态，映射方向键/
> 拨盘/SET。**只读**：不改 LUT、不写 UI、不刷 flash。

## 1. 为什么放弃 keycode 表

- `0x04270C02` / `0x000EC001` 是物理输入状态扫描（拨杆、转盘、开关、
  电源/卡检测），不是 19 键矩阵；
- `0x045D9010` 19 项表是 **HDMI-CEC 遥控器** key→action 表
  （sender `0x043C3B92`，CEC 回调 `cecsys_SndKeyPressCommand`）；
- `0xE003` 只处理镜头/模式拨盘命令（`0x76/0xA9/.../0xEF`）；
- MENU/SET/DISP/Fn 不在 E003/E004 路径。

## 2. 相机自己的 UI 动作分发器

程序里只有一个调用点：

```
0x0445AF82: bl 0x445A828
  r0 = event id
  r1 = arg
```

调用者 `0x0445AF60` 从消息载体 `r7` 读取：

| 偏移 | 含义 |
|---|---|
| `+0x00` | 状态（=1） |
| `+0x04` | event id → `r0` |
| `+0x08` | arg → `r1` |
| `+0x0C` | 子类型 `0xF000003`（UI 动作） |

`0x445A828` 用 `tbb [pc, r2]` 索引 0x60 项 byte 表
（表基址 `0x0445A84A`，target = `0x0445A84A + 2*byte`）。
**事件 `0x44` 的 target 是 `0x0445A9B0`**，它跳到
`0x0445AD6E` → `0x04444978` → `0x04255990(0,1)` →
`0x0425593C` → `0x041C0FCA` → `0x041C0C30(menu_on=1)`。

代码字节复核：

```
0445AF82: ff f7 51 fc   bl 0x445A828   (原字 0xFC51F7FF)
0445A88E: b3            event 0x44 -> 0x445A9B0
0445A9B0: dd e1         b 0x445AD6E
0445AD6E: ...           pop; r0=0; b.w 0x4444978
```

因此 **不需要知道物理 MENU 键码**：只要钩 `0x0445AF82`，就能在相机
打开菜单时看到事件 `0x44`。菜单里的方向/SET 是否也走这个分发器，
由记录插件确认。

## 3. 只读记录插件

构建：`g95-tools/g95_ui_action_probe_build.py`
输出：`archive/experiments/ui_action_probe/G95LDR.BIN`（0x700 B）

三个 **调用点** 钩子（BL 替换，stub 先记录再调原函数）：

| 钩子（运行时） | 原字 | 记录 |
|---|---|---|
| `0x842DAF82` | `0xFC51F7FF` | `r0`=event id, `r1`=arg |
| `0x840F0CB2` | `0xFEE2F7FE` | `r0`=0x54B 物理状态指针 |
| `0x840F1204` | `0xFC39F7FE` | 同上 |

地址全部由 `g95_addr.program_link_to_runtime()` 从 link
`0x0445AF82` / `0x04270CB2` / `0x04271204` 计算，禁止手写。

RAM 环：`0x847D3000`（选择器 `LOG_BUF` 用过的页，硬件已验证可写；
环尾 `0x847D3790`，低于 toggle `STOCK 0x847D4000`）。**不要用
`0x847E0000`**：没有“小插件也能写”的证据。

```
0x000 'ACT1'  0x004 event_count  0x008 state_count  0x00C total
0x010 events[64]  {u32 id, u32 arg}
0x210 states[16]  {u32 seq, u8 state[0x54]}
end 0x790
```

日志：`A:\G95ACT.BIN`（0x790 B）。stub 只写 RAM + 清 loader guard
`0x847C0E00`；loader 下一次 UI 迭代重载插件，installer 把环写到卡。
stub 不调用 FS、不写 LUT/UI。

## 4. 验证

```bash
python g95-tools/g95_addr.py
python g95-tools/g95_ui_action_probe_build.py
python g95-tools/g95_ui_action_probe_audit.py
python g95-tools/g95_ui_action_probe_sim.py
python g95-tools/g95_ui_action_probe_loader_sim.py
```

- 静态审计：hook 地址由地址模型计算、三个原字匹配 `03_program.bin`、
  三个新 BL 精确落在 stub、stub 形状、installer 原字/新字检查、
  FS BL、日志路径全部 PASS；
- 插件 sim：事件/状态记录、参数保持、环满/魔数错、guard 清 0 PASS；
- 全链路 sim：真实 `68eb2f0a` payload 加载插件 → installer 打三个钩子
  → 事件/状态 stub → 第二次 payload 把 0x790 B 环写成
  `A:\G95ACT.BIN` PASS。

当前构建 SHA-256：`2d0d940cb72f8901123bab390a314f566fd97586cf1571e10e5bb0439b2756ce`

**2026-12-11 第一次实机失败**：`5c0a1fb9…` 回放加载正常，但半按
快门死机（拔电池恢复，flash 未动）。根因是**两层**：
1. 24 合 1 留在程序里的 live LUT 钩子 `0x8405C506 = bl 0x847C0F00`
   没有还原；半按快门启动实时取景 → 旧跳板 → 旧共享 stub
   `0x847D0600`（已被 0x700 B 新插件覆盖）→ 死机。回放不走 live
   钩子，所以回放正常。
2. 记录环 `0x847E0000` 不是小插件已验证可写地址。
修复：安装器先还原 live `0x8405C506`、still `0x8405C99E`、UI
`0x847F0034` 到原厂字；同时识别**上一版记录插件**的旧 stub BL 字
（`0xF28DF0F5` / `0xF445F2DF` / `0xF19CF2DF`）并替换为新 stub；
环移到 `0x847D3000`。审计检查还原字/旧字/新字，loader sim 预置
24 合 1 旧字与上一版插件旧字并断言被替换。见
`research/evidence/incident_2026-12-11_state_ring_unmapped_freeze.json`。

## 5. 实机步骤（一次，只读）

1. 卡在电脑：用 `g95_sdcard.py` 把 `archive/experiments/ui_action_probe/G95LDR.BIN`
   写到卡根 `G95LDR.BIN`（卡上不要放旧 `G95LUT.BIN` 也行，不影响）；
2. 拔电池 10 s → 插卡 → 正常开机；
3. 按一次 **回放** 加载插件，等 2 s；
4. 按 **MENU** 一次（原厂菜单应打开），等 1 s；
5. 转 **后拨盘** 右 2 格、左 2 格；
6. 按 **MENU/SET** 一次；
7. 按 **DISP** 一次；按 **AF/AE LOCK** 一次；
8. 按 **回放** 一次；等 3 s；
9. 关机 → 卡插电脑 → 解析 `A:\G95ACT.BIN`：

```bash
python g95-tools/g95_ui_action_log.py <卡路径>/G95ACT.BIN
```

预期：至少看到 `id=0x44`（MENU 打开）；拨盘/按键会在 state 记录里
产生字节差异。若方向键事件也走 `0x445A828`，会看到相邻的 event id；
若没有，则菜单导航在另一条队列，state diff 用来定位物理位。

## 6. 下一步

- 用日志确定：MENU（`0x44`）、关闭事件、方向/SET 的事件 ID 或
  state 位；
- 写最小独立菜单：MENU 打开/关闭，方向选 look，SET 确认，
  LUT 套表复用 `0x041DBB78` 双路径；
- 菜单渲染先用最小 OSD（AVIO SetOsd/SetGfx + visibility），
  不碰 EGL/DMP UI surface。
