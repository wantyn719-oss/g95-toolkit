# 移植工作手册（照着命令做）

> 这是“干货版”：命令、样例输出、要看的文件、判定标准。
> 先读 [`REVERSE-ENGINEERING-EXPERIENCE.md`](REVERSE-ENGINEERING-EXPERIENCE.md) 了解方法；
> 本页负责把它落成可执行的步骤。
>
> 所有命令都在**项目根目录**执行；目标机型以 G97 为例，但步骤通用。
> 不要直接刷任何未经验证的镜像。

## 0. 先跑通 G95 的例子（确认工具链没坏）

```bat
python g95-tools/lumix_upd.py firmware/official/MC381.upd --json-out %TEMP%\mc381.json
```

实际输出（G95 V1.2）：

```text
MC381: 103,067,136 bytes, 38 components, 29 encrypted, oracle=eep_act_a
  CRC32 0x190b0372 ok=True, clear components verified=8
```

组件表样例（`%TEMP%\mc381.json` 里的 `components[]`）：

| name | offset | size | flags | 说明 |
|---|---:|---:|---:|---|
| loader1 | 4608 | 4096 | 3 | 引导 |
| loader2 | 8704 | 32768 | 3 | 引导 |
| loader3 | 41472 | 40960 | 3 | 引导 |
| program | 82432 | **9,895,936** | 3 | 主程序（钩子都在这里） |
| postboot1 | 9,978,368 | 4,456,448 | 3 | 显示/菜单相关 |
| eep_adj | 24,402,432 | 131072 | 3 | 工厂校准，绝对不要改 |
| eep_act_a | … | 2048 | 3 | 最小的加密组件 → 密钥 oracle |

再看地址模型：

```bat
python g95-tools/g95_addr.py
```

必须有 `g95_addr self-test PASS`。G95 的 program 是 `link + 0x7FE80000 = runtime`；别的机型**不要照抄**这个偏移。

## 1. 目标机型先做三张表

在动任何代码之前，先填这三张表（写进 `research/docs/PORT-<机型>.md`）：

1. **组件表**：目标固件的 `name / offset / size / flags / sha256`；
2. **program 对比表**：目标 `program` 与 G95 `03_program.bin` 的长度、相同字节比例、主要差异区间；
3. **钩子表**：显示 swap、key scan、LUT commit、FS API 的目标地址 + 证据（文件偏移、原指令字、调用者）。

判定：

- 如果目标 `program` 长度/组件表与 G95 差异很大 → 当作一次**新移植**，不要套 G95 补丁；
- 如果只有显示/USB 相关组件不同 → 可能是**小适配**，但仍要逐项验证钩子；
- 任何“看起来一样”的地址都必须有**字节级证据**，不能凭 AI 说。

## 2. 密钥恢复（目标机型）

### 2.1 先确认 G95 的 key 能不能解目标固件

```bat
python g95-tools/g95_keyscan.py --firmware <目标.upd> --known-key <32位hex>
```

如果目标组件的 SHA 对不上，说明 key 不同，进入 2.2。

### 2.2 从目标机 RAM dump 扫 key

```bat
python g95-tools/g95_keyscan.py --firmware <目标.upd> --dump <ram_dump.bin> --hint-offset 0x8D0284
```

- `--hint-offset 0x8D0284` 只是 GX9 公开资料的提示；**不是事实**；
- 没命中就加 `--full`（慢），或换更大的 dump 窗口；
- 命中标准：解出的最小加密组件 SHA-256 == UPD 目录里的 `plaintext_sha256`，并且再用 2–3 个组件复核；
- 输出 `KEY FOUND` 后，把 32 位 hex 写到 `g95-tools/g95_key.txt`（本地，不要提交）。

### 2.3 解密组件

```bat
python - <<"PY"
from lumix_upd import parse, encrypted
from lumix_aes5 import decode_cbc
import hashlib, os
key = bytes.fromhex(open("g95-tools/g95_key.txt").read().strip())
data = open("<目标.upd>","rb").read()
rep = parse(data)
for c in rep["components"]:
    if not c["flags"] & 1:
        continue
    plain = decode_cbc(data[c["offset"]:c["offset"]+c["size"]],
                       bytes.fromhex(c["iv"]), key)
    print(c["name"], len(plain), hashlib.sha256(plain).hexdigest()[:16])
PY
```

先把 `program`、`postboot1` 解出来，和目录 SHA 对上；对不上就停。

## 3. 找钩子：G95 的四个真实例子

> 下面地址都是 G95 的，只用来教“怎么找”，不能直接用在 G97。

### 3.1 显示 swap（冻结/恢复画面）

文件：`research/map/g95-swap-hook-static.md`

- funnel：`0x848DE41E`；
- 补丁点：`0x848DE420`（原字 `3A14B570`，`push`+`subs` 两条 2 字节指令）；
- 续：`0x848DE424`；
- 判定：找到“唯一一个被 UI present 调用的 swap 包装”，而不是随便一个 `eglSwapBuffers` 调用。

目标机型搜索：

```bat
python g95-tools/g95_func_disasm.py <目标_program.bin> 0x<候选地址> 0x40
```

看 prologue、调用者、是否写回 present index；用 `research/map/g95-display-osd-static.md` 的“UI present 包装”描述对照。

### 3.2 按键扫描

文件：`research/map/g95-key-scan-found.md`

- 正常模式 key-scan 调用点：`0x83F78EF6`（只读钩子安全）；
- RTOS 消息：`0xE001` → `0x040F8EEE` → key scan mode 0；
- 键位：MENU `0x10`、DISP `0x40`、AF/AE `0x400`、Playback `0x20`（按机型实测）。

目标机型要重新找：

- 先找 `0xE001`/`0xE002` 消息分支；
- 再找它调用的扫描函数；
- 用只读探针确认“每次按键只来一次”，不要在扫描内部改状态。

### 3.3 LUT live / still 两条路径

文件：`research/map/g95-lut-two-path-static.md`

| 路径 | 调用点 | 原指令 |
|---|---|---|
| 实时 | `0x041DC506` | `bl 0x041DBB78`（原字 `FB37F7FF`） |
| 保存 JPEG | `0x041DC99E` | `b.w 0x041DBB78`（原字 `B8EBF7FF`） |

- 保存路径是**尾跳**，不是 `bl`；把它改成 `bl` 会覆盖 LR → 死机（事故记录）。
- 目标机型先找 `bl/b.w` 到同一个 commit 函数的两个调用点；只改 BL 会“实时变色、JPEG 不变”。

### 3.4 FS API

`g95-tools/g95_addr.py` 里已给出 G95 的链接地址（parse/open/read/gets/close）；目标机型要重新从调用链/字符串交叉引用定位。FS 读缓冲必须 `< 0x10000000`（G95 的经验；目标机型要验证）。

## 4. 构建目标机型专用底座/插件

### 4.1 底座

```bat
python g95-tools/g95_build_base.py --verify
```

G95 的 verify 输出（样例）：

```text
official: MC381, 103,067,136 bytes, 38 components
baseline: 37 component plaintexts verified (SHA-256 + decoded/ files)
zero-change round trip: byte-identical to official (builder sane)
verify mode: no image written
```

目标机型：

1. 复制 `g95-tools/g95_build_base.py` 为 `g95_build_base_<机型>.py`（不要原地改）；
2. 把 `OFFICIAL`、`DECODED`、`SAFETY`、patch 字节改成目标机型；
3. 先跑 `--verify`，必须 byte-identical；
4. 再跑 `--build`，输出必须过 `g95_addr_audit.py`；
5. 与 G95 的 `68eb2f0a…` 对比是**参考**，不是要求相同。

### 4.2 插件

当前构建入口：

```bat
python g95-tools/g95_nova_v13_17_zh_fontfit_build.py
python g95-tools/g95_nova_v13_17_zh_fontfit_verify.py
```

输出：

- `artifacts/plugins/nova_v13_17_zh_fontfit/G95LDR.BIN` `22d0f073…`
- `artifacts/plugins/nova_v13_17_zh_fontfit/G95FONT.BIN` `53d6ffe3…`

目标机型：复制 builder（新文件），改 `PLUGIN_LOAD`、钩子地址、section 偏移、状态结构；每一步都要跑：

```bat
python g95-tools/g95_addr_audit.py <目标镜像>
python g95-tools/g95_addr_lint.py <builder>
python g95-tools/<target>_verify.py
```

## 5. 真机测试与救砖

顺序不能反：

1. 只读探针（不写、不钩）确认地址/消息/键值；
2. 底座（先 verify、再 build、审计 PASS）；
3. 插件（先仿真、再最小功能）；
4. 单变量：一次只改一个钩子；
5. 每次刷写前：满电、官方救砖包在手、刷写中不断电；
6. 卡根绝对不能放 `MC381e.upd`（永久抹工厂校准）。

## 6. 给 AI Agent 的提示词（可直接用）

```text
你是逆向助手。仓库里已有 G95 的经验文档和工具，但我现在要适配 <机型>。
请只做分析和计划，不要生成可刷镜像：
1) 用 g95-tools/lumix_upd.py 解析我提供的官方固件，列出组件表（名称/偏移/大小/flags/SHA）；
2) 判断 G95 的 key 是否能解密；不能就按 docs/REVERSE-ENGINEERING-EXPERIENCE.md 的 oracle 方法给我扫 key 的命令；
3) 对比目标 program 与 G95 的 03_program.bin，列出相同/差异区间；
4) 为显示 swap、key scan、LUT live/still、FS API 各给出候选地址，并附证据（文件偏移、原指令字、调用者）；
5) 给出一份构建/审计/仿真/真机测试计划。
任何地址没有字节级证据就标“未证实”。不要假设 G95 地址可复用。
```

## 7. 常见坑（都是我们踩过的）

- 把 `b.w` 尾跳改成 `bl` → LR 被覆盖 → 死机；
- 只在 key-scan 内部改按键状态 → 半按快门死机；
- 在 UI 钩子里直接写 LUT 大段 → 与成像管线并发 → 死机/卡错误；
- 用动态 section + 固定偏移写 LUT 槽 → 命中相机缓冲 → 卡错误；
- 换插件不还原旧钩子 → 旧跳板覆盖新插件 → 半按死机；
- 只看“实时画面变色”不做 still 路径 → JPEG 不变；
- 以为 G95 的 `+0x7FE80000` 适用于别的机型 → 地址全错。

## 8. 验收清单

- [ ] 目标 UPD 解析出的组件表和 SHA 能复现；
- [ ] key 用 ≥2 个组件确认；
- [ ] program/postboot 解密后 SHA == 目录；
- [ ] 每个钩子有文件偏移 + 原指令字 + 调用者；
- [ ] `g95_addr_audit` / `g95_addr_lint` PASS；
- [ ] 预检 JSON + Unicorn 仿真 PASS；
- [ ] 只读探针在真机 PASS；
- [ ] 救砖包、满电、单变量；
- [ ] 失败能按 incident 模板写复盘。
