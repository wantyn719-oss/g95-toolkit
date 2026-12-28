# 其他机型（G95D / G97）移植参考

> 这份文档只给**其他机型的持有者/开发者**看：G95D、G97、G90/G91 等。
> 普通 G95 用户不需要看，回到 README 的「下载 / 安装」。
>
> **结论先说：本项目只在 Panasonic DC-G95（机型代码 MC381，官方 V1.2）上实机验证。**
> G95D、G97 没有验证；**不要把 G95 的底座/安装包直接刷到其他机型**。

## 1. 已知差异（公开资料）

来自 DPReview 的公开规格（2026-12 查询）：

| 项目 | DC-G95 | DC-G97 |
|---|---|---|
| 传感器 | 20.3MP M4/3 | 20.3MP M4/3 |
| 取景器 | 2.36M 点 | 2.36M 点 |
| 后屏 | 3" **1.24M 点** | 3" **1.84M 点** |
| USB | USB 2.0 hi-speed | USB 2.0 hi-speed（机身口有 USB-C 版本说法，以实物为准） |
| 视频 | 4K30 / 1080p120 | 4K30 / 1080p120 |

**G95D**：公开规格页没有找到可靠对照；按用户说法是取景器升级，但没有实机验证。
G90/G91 可能只是地区销售名，**不能凭名字判断固件相同**。

> “看起来接近”不等于“固件/主板相同”。后屏从 1.24M 换到 1.84M，通常意味着显示初始化、OSD 缩放、甚至主板时序不同。

## 2. 为什么不能直接刷

G95 的底座补丁和插件钩子，是从 **G95 的 program 镜像** 里逐个定位、审计过的：

- 换机型/固件版本，函数地址、结构体偏移、显示/按键/USB 路径都可能变；
- 当前桌面软件只认 G95 官方 SHA `b9a1511d…`，其他固件会被拒绝——这是保护，不是 bug；
- 刷错底座可能变砖，且每台机型的救砖包/通道不保证一样。

## 3. 准备工作

- 自己机型的官方固件（记录文件名、版本、SHA-256）；
- 相机 RAM dump（服务模式/调试接口，按机型方式；只读）；
- 自己恢复的 16 字节 key（**不要用 G95 的 key 硬套**）；
- 官方救砖包、满电、单变量测试计划；
- 仓库源码 + `research/map/` + 本页命令。

## 4. 第一步：解析官方固件（G95 样例）

```bat
python g95-tools/lumix_upd.py firmware/official/MC381.upd --json-out %TEMP%\mc381.json
```

实际输出（G95 V1.2）：

```text
MC381: 103,067,136 bytes, 38 components, 29 encrypted, oracle=eep_act_a
  CRC32 0x190b0372 ok=True, clear components verified=8
```

组件表样例（`%TEMP%\mc381.json` 的 `components[]`）：

| name | offset | size | flags | 说明 |
|---|---:|---:|---:|---|
| loader1 | 4608 | 4096 | 3 | 引导 |
| program | 82432 | **9,895,936** | 3 | 主程序（钩子都在这里） |
| postboot1 | 9,978,368 | 4,456,448 | 3 | 显示/菜单相关 |
| eep_adj | 24,402,432 | 131072 | 3 | 工厂校准，绝对不要改 |
| eep_act_a | … | 2048 | 3 | 最小加密组件 → key oracle |

目标机型先填三张表：

1. 组件表（名称/偏移/大小/flags/SHA）；
2. program 与 G95 `03_program.bin` 的长度、相同字节比例、主要差异区间；
3. 钩子表（显示 swap / key scan / LUT live+still / FS API 的地址 + 证据）。

## 5. 第二步：恢复目标机型的 key

### 5.1 先试 G95 的 key

```bat
python g95-tools/g95_keyscan.py --firmware <目标.upd> --known-key <32位hex>
```

组件 SHA 对不上 → key 不同，进入 5.2。

### 5.2 从目标机 RAM dump 扫 key

```bat
python g95-tools/g95_keyscan.py --firmware <目标.upd> --dump <ram_dump.bin> --hint-offset 0x8D0284
```

- `0x8D0284` 只是 GX9 公开资料的提示，不是事实；没命中就加 `--full`；
- 命中标准：解密最小加密组件的 SHA == UPD 目录 `plaintext_sha256`，并用 2–3 个组件复核；
- 输出 `KEY FOUND` 后，把 32 位 hex 写到 `g95-tools/g95_key.txt`（本地，不提交）。

### 5.3 解密并核对

```bat
python - <<"PY"
from lumix_upd import parse
from lumix_aes5 import decode_cbc
import hashlib
key = bytes.fromhex(open("g95-tools/g95_key.txt").read().strip())
data = open("<目标.upd>","rb").read()
for c in parse(data)["components"]:
    if not c["flags"] & 1: continue
    plain = decode_cbc(data[c["offset"]:c["offset"]+c["size"]],
                       bytes.fromhex(c["iv"]), key)
    print(c["name"], len(plain), hashlib.sha256(plain).hexdigest()[:16])
PY
```

## 6. 第三步：找关键函数（G95 例子，地址不可照搬）

| 角色 | G95 位置 / 原指令 | 换机型怎么找 |
|---|---|---|
| 显示 swap | `0x848DE41E`，补丁点 `0x848DE420`，原字 `3A14B570`，续 `0x848DE424` | 找唯一一个被 UI present 调用的 swap 包装；看 prologue、调用者、present index |
| key scan | `0x83F78EF6`（只读）；RTOS `0xE001` → `0x040F8EEE` | 先找 `0xE001/0xE002` 分支，再找它调用的扫描函数；不要在扫描内部改状态 |
| LUT live | `0x041DC506`，`bl 0x041DBB78`，原字 `FB37F7FF` | 找 `bl` 到 commit 的调用点 |
| LUT still | `0x041DC99E`，`b.w 0x041DBB78`，原字 `B8EBF7FF` | 找**尾跳**；改成 `bl` 会覆盖 LR → 死机 |
| FS | parse `0x041FF534`、open `0x04168268`、read `0x04168490`、close `0x0416839E` | 从字符串/调用链重新定位；缓冲必须 `<0x10000000`（G95 经验，目标机型要验证） |

搜索方法：

- ARM + Thumb 双模式字节扫描（不要只扫一种）；
- 先找字符串/错误串，再找交叉引用；
- 调用图缩小范围，再用字节模式确认；
- 每个地址必须有文件偏移 + 原指令字 + 调用者；没有证据就标“未证实”。

## 7. 第四步：构建、仿真、测试

### 7.1 先验证底座构建器（G95 样例）

```bat
python g95-tools/g95_build_base.py --verify
```

输出：

```text
official: MC381, 103,067,136 bytes, 38 components
baseline: 37 component plaintexts verified (SHA-256 + decoded/ files)
zero-change round trip: byte-identical to official (builder sane)
verify mode: no image written
```

目标机型：复制 builder 为 `g95_build_base_<机型>.py`，改 `OFFICIAL/DECODED/SAFETY/patch`，先 `--verify`，再 `--build`，必须过 `g95_addr_audit.py`。

### 7.2 插件构建

```bat
python g95-tools/g95_nova_v13_17_zh_fontfit_build.py
python g95-tools/g95_nova_v13_17_zh_fontfit_verify.py
```

G95 输出：`G95LDR.BIN 22d0f073…`、`G95FONT.BIN 53d6ffe3…`。
目标机型复制 builder（新文件），改 `PLUGIN_LOAD`、钩子地址、section 偏移、状态结构，跑 audit/lint/verify。

### 7.3 真机顺序

1. 只读探针（不写、不钩）；
2. 底座（verify → build → audit PASS）；
3. 插件（仿真 → 最小功能）；
4. 单变量，一次只改一个钩子；
5. 官方救砖包、满电、刷写中不断电；
6. 卡根**绝对不能**放 `MC381e.upd`。

## 8. 给 AI Agent 的提示词

```text
你是逆向助手。仓库里有 G95 的经验、工具和代码，但我要适配 <机型>。
只做分析和计划，不要生成可刷镜像：
1) 解析我提供的官方固件，列出组件表（名称/偏移/大小/flags/SHA）；
2) 判断 G95 的 key 是否能解密；不能就按本文件第 5 节的 oracle 方法给我扫 key 的命令；
3) 对比目标 program 与 G95 的 03_program.bin，列出相同/差异区间；
4) 为显示 swap、key scan、LUT live/still、FS API 各给出候选地址，附证据（文件偏移、原指令字、调用者）；
5) 给出构建/审计/仿真/真机测试计划。
任何地址没有字节级证据就标“未证实”，不要假设 G95 地址可复用。
```

AI 能帮：读代码、对比固件、写扫描脚本、整理测试计划。
AI 不能：替你拿固件/密钥、保证地址正确、替代真机测试和救砖准备。

## 9. 常见坑

- 把 `b.w` 尾跳改成 `bl` → LR 被覆盖 → 死机；
- 在 key-scan 内部改按键状态 → 半按快门死机；
- UI 钩子里直接写 LUT 大段 → 与成像管线并发 → 死机/卡错误；
- 动态 section + 固定偏移写 LUT 槽 → 命中相机缓冲 → 卡错误；
- 换插件不还原旧钩子 → 旧跳板覆盖新插件 → 半按死机；
- 只看实时画面变色、不做 still 路径 → JPEG 不变；
- 以为 G95 的 `+0x7FE80000` 适用于别的机型 → 地址全错。

## 10. 验收清单

- [ ] 目标 UPD 组件表和 SHA 能复现；
- [ ] key 用 ≥2 个组件确认；
- [ ] program/postboot 解密后 SHA == 目录；
- [ ] 每个钩子有文件偏移 + 原指令字 + 调用者；
- [ ] `g95_addr_audit` / `g95_addr_lint` PASS；
- [ ] 预检 JSON + Unicorn 仿真 PASS；
- [ ] 只读探针在真机 PASS；
- [ ] 救砖包、满电、单变量；
- [ ] 失败按 incident 模板写复盘。
