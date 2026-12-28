# g95-tools 工具索引（2026-12-09）

> 规则：核心工具先行；历史探针只作记录，不要盲跑。所有地址换算走
> `g95_addr.py`；所有镜像构建走审计门禁。

## 1. 强制门禁

| 工具 | 作用 | 用法 |
|---|---|---|
| `g95_addr.py` | 唯一地址模型 + 自测 | `python g95_addr.py`（必须 PASS） |
| `g95_addr_audit.py` | 镜像地址审计 | `python g95_addr_audit.py <image>` |

## 2. 构建（离线）

| 工具 | 作用 | 输出 |
|---|---|---|
| `g95_postboot1_probe_build.py` | **当前工作底座**（hook+bridge+payload，自动审计） | `artifacts/base/postboot1_probe/G95__V13.bin` |
| `g95_ui_loader_plugin_build.py` | 测试插件（写 UILOAD） | `archive/experiments/ui_loader_probe/G95LDR.BIN` |
| `g95_build_base.py` | 通用底座（guard/拒绝 *e.upd） | 指定 `--out` |
| `g95_loader_v2_build.py` | 服务模式 loader v2（已实机） | 供其他 builder 引用 |
| `g95_lut_probe_build.py` | LUT 探针（待按新流程审计） | `archive/experiments/lut_probe/G95LDR.BIN` |
| `lumix_aes5.py` / `lumix_upd.py` | 固件解密/加密/UPD 容器 | 库 |

## 3. 相机 / SD 卡

| 工具 | 读/写 | 作用 |
|---|---|---|
| `g95_native.py` | 只读 | 服务模式 USB 读（`--enable` 门禁） |
| `g95_page_table.py` | 只读 | 读页表 VA→PA |
| `g95_policy_probe.py` | RAM 写 | `arm2/disarm2` policy/版本门 |
| `g95_sdcard.py` | 写卡 | 安全读写（REMOVABLE + SHA） |
| `g95_rescue_card.py` | 写卡 | 只写官方救砖包 |
| `g95_rescue_preflight.py` | 只读 | 救砖卡检查 |
| `g95_usb_probe.py` | 只读 | 被动枚举 |

## 4. 分析 / 仿真

| 工具 | 作用 |
|---|---|
| `g95_fwmap.py` | 生成 `research/map/*.json` |
| `g95_callgraph.py` | 调用图分析 |
| `g95_addr_alias_probe.py` | 地址别名/映射探测 |
| `g95_loader_v2_sim.py` | loader v2 Unicorn 仿真 |
| `g95_postboot1_ui_sim.py` | postboot1 payload 仿真 |
| `g95_mini_emu.py` / `g95_emulator_check.py` | 小型仿真/检查 |
| `g95_hunt.py` / `g95_keyscan*.py` / `g95_prefilter.py` | 密钥扫描（已完成使命） |

## 5. 历史探针（仅记录）

`g95_probe2_build.py` … `g95_probe31_build.py`、`g95_probe3_check.py`、
`g95_probe31_check.py`、`g95_mount_probe.py`、`g95_sdinit_probe.py`、
`g95_e003_probe.py`、`g95_ram_*`、`g95_stub_v2.py`、`g95_recover_hook.py`。

对应结论看 `archive/probes/probe*/`、`research/evidence/incident_*.json`、
`research/evidence/session_*.json`；不要用它们重新试已排除的挂点。

## 6. SDK / 安装器

| 路径 | 作用 |
|---|---|
| `g95-sdk/build_plugin.py` | G95P v1 打包 |
| `g95-sdk/example_plugin.py` | 示例 |
| `g95-installer/` | Windows 单文件安装器 |
