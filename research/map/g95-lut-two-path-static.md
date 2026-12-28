# G95 LUT 双路径静态报告（2026-12-10）

## 结论

保存照片（JPEG）和实时取景调用 **同一个 LUT commit 函数 `0x041DBB78`**，但走**两个不同的调用点**：

| 路径 | 调用点 | 指令 | 是否被现有 site1 钩子覆盖 |
|---|---|---|---|
| 实时取景 | `0x041DC506` | `bl 0x041DBB78`（原字 `FB37F7FF`） | ✅ 是（site1 钩子） |
| 保存照片 | `0x041DC99E` | `b.w 0x041DBB78`（原字 `B8EBF7FF`） | ❌ 否（尾跳，不是 BL） |

- 实时取景路径所在的函数从 `0x041DC4A4` 开始，由 `0x041403CC` 调用；
- 保存照片路径所在的函数从 `0x041DC594` 开始，由 `0x043C91C2` 调用；
- `0x041DC594` 在结尾先 `bl 0x041DDE9C`，然后
  `movw r0,#0x14E4; add r0,r4; pop {r4,r5,r6,lr}; b.w 0x041DBB78`
  （`0x041DC994..0x041DC99E`）。

因此：**现有 site1 钩子只改了实时取景的 BL，保存照片的尾跳完全绕过它，照片一直用原厂 LUT。** 这解释了“实时黑白、照片彩色”。

## 字节证据

从 `firmware/decoded/03_program.bin` 直接读取（link base `0x04000000`）：

```
0x041DC506: ff f7 37 fb   -> bl   #0x041DBB78
0x041DC99E: ff f7 eb b8   -> b.w  #0x041DBB78
```

call_sites 交叉检查：

- `0x041DBB78` 的调用者只有 `0x041DC506`（BL）；
- `0x041DC99E` 是 `0x041DC594` 的尾跳，不在 BL 调用图里，所以之前的 xref/调用图扫描不会把它列为“调用者”；
- `0x041DC594` 的调用者是 `0x043C91C2`。

## 为什么 5 槽写法是错的

- 默认基址下的 5 槽数组在 `0x07556AC4`，stride `0xB64`；但实机活动段是动态的
  （日志见过 `0x073F4B98`、`0x073FAEBC`），`section+0xC28` 不是稳定的 LUT 槽数组；
- 往那里写 5×2916 B 会命中相机别的缓冲（很可能包括卡/FS 缓冲），实机因此报“卡不可用”；
- **结论：5 槽写入不是保存照片的修法，已禁用。**

## 正确修法（已构建/审计）

1. 保留 site1 钩子（实时取景，`0x041DC506`，原指令是 `bl`）。
2. **新增第二个钩子**：`0x041DC99E` 的 `b.w 0x041DBB78` 改成 **`b.w` 到第二个
   trampoline（`0x847C0F40`）**，**不能改成 `bl`**。
   - 原指令是尾跳，LR 里是调用者的返回地址；用 `bl` 会把 LR 改成钩子后地址，
     返回路径就断了（2026-12-10 实机死机，见
     `incident_2026-12-10_still_hook_bl_freeze.json`）。
3. 第二个 trampoline 与 site1 相同：保存 r0-r3/**原 LR** → 用 `blx` 调同一个
   LUT stub → 恢复 r0-r3/原 LR → `b.w 0x041DBB78`。
4. LUT stub 只写 `r0` 指向的 section（flags/mode/table/trailer），**不写 5 槽、不写固定偏移**。
5. 如果要做 OFF/还原：live 和 still 的 section 可能不同，需要**每条路径各自的 stock 备份**；
   只做“始终 ON”的单表验证时不需要 stock。
6. 同步/审计：
   - site1 trampoline 复制到 `0x847C0F00`；
   - still trampoline 复制到 `0x847C0F40`；
   - 两个 hook 都检查原字/同目标，强制刷新 trampoline；
   - **审计必须验证 still 钩子字是 `b.w`，不是 `bl`**；
   - **仿真必须从钩子地址执行**（带真实调用者 LR），验证能返回调用者，
     不能只直接调用 trampoline；
   - 缓存 flush 覆盖两个 trampoline + 两个 hook 页。

## 审核清单（必须全 PASS）

- [ ] `03_program.bin` 在 `0x1DC99E` 的 4 字节为 `ff f7 eb b8`，capstone 解码为 `b.w 0x041DBB78`；
- [ ] `0x041DC594` 函数在 `0x041DC99E` 尾跳，`r0 = r4+0x14E4`；
- [ ] 插件 header/CRC/entry 正确；
- [ ] site1 和 still 两个 hook 的 BL 目标分别指向 `0x847C0F00` / `0x847C0F40`；
- [ ] 两个 trampoline 都调用同一个 stub，并 `b.w 0x8405BB78`；
- [ ] stub 只写 r0 section（无 5 槽、无固定偏移）；
- [ ] Unicorn：site1 用 live section、still 用 still section，两边都套上同一张表，r0-r3 保持；
- [ ] 不写卡、不实测，直到以上全 PASS 并由用户审核。

## 当前风险状态

- 相机 flash 未动；卡在 PC 上 exFAT Healthy，测试照片已备份；
- 卡上已回退安全 selector `7df4e71a…`；
- 5 槽实验停止，不再写固定偏移大块。
