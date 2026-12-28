# G95 事件-only UI 动作记录插件 v2（2026-12-11）

> 两次半按死机后的收敛版。只钩 UI 动作分发器，不在 key-scan 里做
> 0x54 B 拷贝；顺序按 NOVA：**先调原函数，再记录**。

## 1. 为什么去掉物理状态钩子

NOVA 的 key-scan 钩子 `key_tramp`：

```
调原扫描 0x164f83 -> key_after(ks)
key_after: 藏 MENU 位 / 推一个小事件给 NOVA 任务
菜单逻辑在常驻任务（24 KiB 栈），不在 key-scan 上下文
```

我们 v1 的两个物理状态钩子（`0x840F0CB2`/`0x840F1204`）在 key-scan
里**先**拷贝 0x54 B + 写环，**再**调原函数；半按快门死机。v2 只保留
UI 动作分发器调用点：

```
0x842DAF82: bl 0x842DA828
  r0 = event id, r1 = arg
  事件 0x44 = 打开菜单
```

stub 顺序：

```
push {r0-r3,r4,lr}
bl 0x842DA828          ; 先让相机自己的 UI 动作发生
; 再把保存的 (r0,r1) 追加到环
; 清 loader guard
pop {r0-r3,r4,lr}
bx lr
```

## 2. 记录环与日志

- 环：`0x847D3000`（选择器 LOG_BUF 已验证页），144 B：
  ```
  +0x00 'ACT4'  +0x04 count  +0x08 total  +0x0C reserved
  +0x10 16 x {u32 event_id, u32 arg}
  ```
- 日志：`A:\G95ACT.BIN`，144 B。
- **首次加载就写**（count=0 的标记）：如果卡上没有这个文件，说明
  插件根本没装（通常是换卡没拔电池，guard 还是 `0x600D0001`，
  loader 跳过加载）。
- 安装器仍先还原 24 合 1 的 live `0x8405C506`、still
  `0x8405C99E`、UI `0x847F0034`，并识别上一版 probe 的旧 event
  钩子字 `0xF28DF0F5`。

## 3. 构建与验证

```bash
python g95-tools/g95_addr.py
python g95-tools/g95_ui_action_probe2_build.py
python g95-tools/g95_ui_action_probe2_audit.py
python g95-tools/g95_ui_action_probe2_sim.py
python g95-tools/g95_ui_action_probe2_loader_sim.py
```

当前 SHA-256：
`0570db4b2241fe06196ed73520d12637e5dc3f4feebb7a33fc7aad276a80eec6`
（0x680 B）

验证覆盖：
- stub sim 断言原函数被调用时环 count=0（先原函数后记录）；
- 环满/魔数错不写、原函数仍调用；
- 全链路：真实 `68eb2f0a` payload 还原旧钩子、首次写 144 B 标记、
  事件 0x44 记录、第二次加载 flush；
- 审计：原字、新 BL、旧字、还原字、环页、路径。

## 4. 实机顺序（先只验半按）

1. **拔电池 10 秒**（不是关机；否则旧 guard/旧钩子还在，新插件可能
   根本没装）；
2. 插卡，正常开机；按一次回放，等 2 s；
3. **只做半按快门**，松开。

- 半按不再死机 → 继续 `MENU` → 后拨盘右 2/左 2 → `MENU/SET` →
  `DISP` → `AF/AE LOCK` → `回放`，等 3 s，关机；
- 仍死机 → 拔电池，卡插电脑；至少 `A:\G95ACT.BIN` 是否存在能区分
  “没装”还是“装了但 UI 钩子本身不安全”。

## 5. 事故记录

- `research/evidence/incident_2026-12-11_state_ring_unmapped_freeze.json`
  （第一次：24 合 1 live 钩子未还原 + 环地址）
- `research/evidence/incident_2026-12-11_state_hook_second_freeze.json`
  （第二次：key-scan 里的重活/顺序；改为事件-only）
