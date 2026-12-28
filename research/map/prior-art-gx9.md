# 前人资料 ②：GX9 三个破解项目关键节点 → G95 对应索引

> 用途：以后遇到问题，先按“节点”查本文件，找到 GX9 项目（novax9 /
> gx9-nova-menu / gx9-nova）的源码位置、它怎么解决、G95 对应哪个地址/函数、
> 我们做到哪一步。
>
> 三个项目：
> - **A = `hoangphi01/novax9`**（GX9 MC282，firmware 1.5）：policy 解锁 +
>   flash loader shim + 卡上 `GX9LDR.BIN`/`NOVALUTS.BIN`；核心是
>   **LUT 接口规格**。
> - **B = `angelevil-code/gx9-nova-menu`**（官方 1.5）：只刷 4 处/189 B +
>   卡上 243 KB 载荷；核心是**显示接管 + 满屏菜单 + 真写相机设置**。
> - **C = `qfpr/gx9-nova`**（官方 1.5；2026-12-18 新建）：整套 NOVA 移植 +
>   24 项 GX9 独占功能 + QEMU 整机模拟器，默认不刷机（RAM 引导）；
>   核心是**独占功能的做法 + 模拟器**。只读克隆在
>   `third_party/repos/gx9-nova-qfpr/repo`（HEAD `2eef9440…`，2026-12-27），
>   **从不执行其中任何脚本/二进制**。见 **§13**。
>
> 所有 GX9 地址都是 GX9 的，**只当线索**；G95 地址来自本机
> `firmware/decoded/03_program.bin`、`05_postboot1.bin`、`g95_addr.py`
> 和已存证据。
>
> 配套文档：`prior-art-g85-nova.md`、`prior-art-luminol-s5.md`。
>
> **怎么查**：先看 §0 速查表 → 找到节点 → 按章节看源码/报告位置和
> “G95 对应”；需要复查时直接按文件行号打开 `third_party/repos/novax9` 或
> `third_party/repos/gx9-nova-menu`。速查表的“状态”列区分：
> 实机 PASS / 离线 PASS / 未做 / 不能搬。

## 0. 速查表（先看这张）

| 节点 | GX9 的做法 | G95 对应 | 状态 |
|---|---|---|---|
| 一次性刷机 | A：policy `0x03f1801a` 00→01 + loader shim；B：4 处/189 B，语义 5 B | 底座 `68eb2f0a…`（bridge/payload） | 已刷，读回确认 |
| 卡上 loader | A：`GX9LDR.BIN` → `0x04758000`，entry +0x0C；B：→ `0x00A13000`，entry +8 | `G95LDR.BIN`，`G95P` 头，entry +0x20 | 实机 PASS |
| loader 自校验 | B：`GX9S` 40 B trailer（fmt/abi/fw_ver/len/crc/flags） | 无；只有构建审计 | 可借鉴 |
| 显示接管 | B：swap `0x0480A442`，近端 stub `0x03E9F098`，写回 idxp，return 1 | `0x848DE41E` patch `0x848DE420`，续 `0x848DE424` | 实机 PASS（旧版） |
| 表面记录 | B：`0x07F98248+0x2C`；1280×720，stride 0x1400；面板 864×480 | `0x07F9F810+0x2C`；1024×768，stride 4096 | 实机测量 PASS |
| 菜单 | B：9 页 + 相机页 0/9 + 预览 2/3；4 行窗口滚动 | 3 行，d-pad/SET；24 look 未分页 | 第一版实机 PASS |
| 按键 | A：hook `0x041b5c12`；B：键字 `0x062191A8`，MUTEKEY | `0x83F78EF6` + consumer `0x8415114E` | 实机映射 PASS |
| LUT 单漏斗 | A：`0x0403F31E → 0x0403E990`；playback `0x0403F7B6` 不动 | live `0x8405C506` + still `0x8405C99E` → `0x8405BB78` | 实机 PASS |
| LUT flags | `0x07` 全 Y+Cb+Cr；`0x05` 丢 luma | Velvia 7 / Acros 5 / OFF 0 | Velvia 实机；Acros 待重验 |
| LUT 签名 | `sec+0xB70` 8 B，serial 必须变；比较器 `0x0423c628` | `sec+0xB70`；比较器 `0x0437F20C`；已修 serial | 离线/预检 PASS；未上机 |
| 写相机设置 | B：`G_BLOCK 0x0613B0E0` + `p_call 0x04270043` + 回读 + 白名单 | 未做；G95 字段块未定位 | 未做 |
| 安全 | preimage/identity/回读/白名单/SMP/拔电池 | 预检 + 审计 + settle + consumer 拷贝 | 部分 |
| C：4K 码率 >100M | 原地改 entry `+0x14/+0x44`，class `+0x4C` **必须保持 2**（写 3/4 编码器挂死） | 编码器表同布局；我们 v6.0 旁路钳位 125M 实机卡死 | 新线索；per-mode RC 记录未定位 |
| C：片门全开 4:3 30p | 9 处补丁：相机 ID → 原生 Mode 4（LVM 31/32）+ 原生 4:3 ISP 通路 | G95 同款槽 31/32；G95 OG 仅 24p；GX9 站点字节模式 0 命中 | 需重新定位；30p 可能撞 ~300 Mpx/s 上限 |
| C：JPEG 95%/98% | 钩量化表设置调用点，三张 64 B 表 ×50%/×25% | 同一 JPEG 寄存器块 `0x7C064000/0x7C074000`（各 17 处引用）；量化表函数未定位 | 硬件基础已核实；未做 |
| C：高光保护 ETTR | 读硬件 128 段直方图 `0x7C056800` + AE pack 钩子 | 原厂函数 link `0x043E2A00` 从同一地址读 64 字 | 硬件基础已核实；未做 |
| C：原厂菜单“贴合” | 读原厂菜单状态 RAM + OSD 提交钩子换帧 + 最底项吞 ▼ | 路线 A（真菜单项）已证伪；贴合法未试 | 新做法；风险在按键层 |
| C：Wi-Fi/蓝牙共存 | 进 Wi-Fi/休眠前还原补丁，退出后热重载 | 用户实测 2026-12-28：插件开着拍照 + 自动传手机 PASS；手机 App 经 Wi-Fi 遥控拍照 + 发送 PASS（黑白 JPG 生效） | 主场景不需要；远程唤醒/遥控录像未测 |
| C：桌面加载器“开始前清单” | `docs/DESKTOP_LOADER.md`：Before You Start 4 条（文件放卡根 / 关机 / Playback+AF/AE+右键进服务模式 / 插 USB）+ “零刷机·零砖风险”说明 + 各平台命令 | `g95-wizard` 第 3 步“现在做”清单、帮助页“要准备什么” | 机制借用（2026-12-28 界面整理） |
| C：QEMU 整机模拟器 | `pvc02v`（Cortex-A7 + GIC-400 + 虚拟 ISP/JPEG/镜头/NAND），跑原厂固件 | G95 SoC 同为 `pvc02v`；分区/UPD 表一致；显示不同 | 大工程；未做 |

---

## 1. 三个项目的定位

### 1.1 A = novax9：LUT 规格最完整

- 公开的是**文档和规格**，不是完整源码：`README.md`、`docs/DEVELOPER.md`、
  `docs/CAPTURE-LUT-SPEC.md`。
- 重点：单漏斗、apply caller、section 布局、flags、签名、HOT 函数、
  preimage/identity。
- 也给了 loader 映射（policy、loader shim、payload 地址），但 key/signing
  key/模拟器/构建工具不公开。

### 1.2 B = gx9-nova-menu：显示/菜单/写设置最完整

- 开源载荷 + 工具 + 报告；`README.md`、`CURRENT.md`、`reports/`、
  `port/gx9/`。
- 重点：EGL swap 冻结、满屏菜单、9 页/47 行/147 值、写相机设置
  （Color Space 真写 + 回读）、白名单/侧写审计、SMP 缓存广播。
- 只写 RAM，不写 flash；卡出即原厂。

### 1.3 C = qfpr/gx9-nova：独占功能做法 + 模拟器（详见 §13）

- 上游 NOVA（`nova-zh-cn/`，不在该仓库）+ 平台层 `src/gx9_plat.c`（192 KB C）
  + `src/gx9_natmenu.inc` 等 + 构建/检查脚本 + `emulator/`（610 KB C）
  + `perm_installer/`（可选永久底座）+ `android_loader/`、`desktop_loader/`。
- 默认不刷机：拔电池后用手机 OTG 或电脑把 NOVA 写进 RAM；不拔电池时靠
  DRAM 浅休眠保留。许可 MIT + Commons Clause（禁止商业售卖）。

---

## 2. 入口 / 加载

### 2.1 A（novax9）：policy + loader shim

- policy 字节 `0x03f1801a` 由 `00` 改 `01`，让固件接受自建包。
- `0x0407d06a` 的一条 `bl` 指向 `0x047e0000` 的约 352 B loader。
- `GX9LDR.BIN` 装到 `0x04758000`，入口 +0x0C；头是 `GXLD`
  （magic + size + entry）。
- loader 另读键位图 `0x062191a8`，并预检 capture 站点
  `0x0403f31e` 仍为 `0xfb37f7ff`。
- 所有功能逻辑在卡上 payload；不写 flash。

### 2.2 B（gx9-nova-menu）：最小 flash 改动

- 相对官方 1.5 整包只改 **4 处 / 189 B**，语义改动只有 **5 B**：
  `0x0407D030` 的 `bl 0x0407C8EE` → `bl 0x03E9F000`（4 B）+
  1 B 版本字；另外 184 B 写在官方本来就是 `FF` 的空洞。
- `0x03E9F000` 是 loader stub（源码/当前版约 288 B；早期 README 写
  152 B）：`fs_open → fs_read → 校验 GXLD → 清缓存 → blx 载荷`；
  失败尾调用原函数并恢复 r0-r6/lr。
- 载荷装到 `0x00A13000`，入口 base+8（Thumb +9）；`GXLD` 头是
  magic + size + entry；loader 还读键位图 `0x062191a8`，并预检
  capture 站点 `0x0403f31e == 0xfb37f7ff`。
- 载荷末尾 40 B `GX9S` trailer：fmt/abi/fw_ver/payload_len/crc32/flags；
  `PV_OK` 才运行；`PV_NO_TRAILER` 仅在文件恰好止于 size 字时按旧格式
  运行；其余负码直接 return 0 回原厂路径；1 MiB 上限。
- 回滚：卡上放官方 1.51 刷回去；固件版本门被静态证明是空转的。

### 2.3 G95 对应

- 底座 `68eb2f0a…`：postboot1 `0x30` 处 `bl 0x047C0000`；bridge
  写 magic + 原始 icache + 跳 payload；payload 等 FS、读 `G95LDR.BIN`、
  校验 `G95P` 头（entry +0x20）、写 guard `0x600D0001`、跳插件。
- 第一次 Playback（卡挂载完成）加载；无卡/无插件正常开机。
- **差距**：G95 没有 `GX9S` 那样的入口自校验/固件版本门；
  只有构建时的长度/CRC/地址审计。可借鉴“loader 失败尾调用原函数”
  和“payload 自校验失败就回原厂”。

---

## 3. 按键 / 输入

### 3.1 A（novax9）

- key hook `0x041b5c12`。
- 菜单用 **hold DISP 打开**、方向键浏览、SET 应用、Trash 取消。
- 没有在 key-scan 内部改 `ks` 的记录；输入与菜单分离。

### 3.2 B（gx9-nova-menu）

- 键字 `0x062191A8`，u32 按住掩码；实测 UP `0x08`、DOWN `0x10`、
  SET `0x1000`、AFAE `0x400`；BACK `0x80` 为推断，LEFT/RIGHT 未实测。
- 每次被抑制交换只 peek 一次，**只有 0→1 边沿是事件，没有 repeat**。
- 按键发布入口 `0x041B4EE4`。
- `MUTEKEY=0` 关；`1` 把入口改成 `movs r0,#1; bx lr`（全静音）；
  `2` 钩 `0x041B5C2C` 的 BL → 8 B thunk `0x03E9F0E4`，只清发布记录
  `0x062191F8` 中配置的位，保留快门/AE/电源。
- 产品卡默认不开 MUTEKEY，因为静音会影响相机自己的响应。

### 3.3 G95 对应

- G95 key-scan 调用点 `0x83F78EF6`（`0x040F8EEE` 内，mode 0），
  原字 `0xFE84F177`，目标 `0x840F0C02`；先调原扫描，再读
  `ks=0x06258348`。**实机验证**：MENU `0x10`、DISP `0x40`、
  AF/AE `0x400`、Playback word3 `0x20`、左 `0x1`、右 `0x2`、
  上 `0x4`、下 `0x8`、SET `0x20`；拨盘不在 `ks`。
- G95 的键值与 GX9 不同，不能照搬 `0x062191A8` 的位。
- **不能改 `ks`**：G95 在 key-scan 内部改 `ks` 会让半按快门死机
  （sender 点 `0x04270CB2`/`0x04271204` 已永久放弃）。
- G95 替代：consumer `0x8415114E`（原字 `0x41F0E92D`，续
  `0x84151152`）把 0x54 B 状态复制到 scratch `0x847C0D80`，
  只在菜单已打开且已画出时清 word0/1 的 `0x2F`（左/右/上/下/SET）。
- G95 菜单入口：回放 + AF/AE 开门；菜单内 d-pad/SET；AF/AE 不逐项循环。
- **2026-12-19 v10.0-r9 实机负结果**：清 `KEY_STATE` word3 Playback 能让
  NOVA 菜单不退出，但按 Playback 仍闪现上一张照片；共享邮箱
  `0x03EA9000+0x210` 先存后恢复未解决 → 原厂 Playback/照片显示路径另有
  消费者（见 `research/evidence/incident_2026-12-19_v10_0_r9_hw_bug2_bug3.json`）。
  另 r9 的「叠加 LUT 关闭 + 右」修复只覆盖 Peek 双栏，漏掉普通菜单
  Page1 Row4 `k_film` 路径。

---

## 4. 显示接管

### 4.1 B（gx9-nova-menu）：swap 冻结 + 合成

- swap 漏斗 `0x0480A442`（`40 4a 70 b5` 在 4,456,448 B postboot1 中唯一）；
  近端 stub `0x03E9F098`（距 9.87 MB < 16 MiB）。
- 抑制时：`*idxp=当前 idx`、调 `eglWaitClient 0x047F83AE`、`return 1`；
  放行时重放两条被位移指令再跳 `0x0480A446`。
- surface 记录：`SCR_LCD 0x07F98248 +0x2C → record`；`+0x04` surface、
  `+0x08` w=`0x0500`（1280）、`+0x0A` h=`0x02D0`（720）、
  `+0x0C` stride=`0x1400`（5120）、`+0x0E` front idx、
  `+0x10/+0x14` 双缓冲；实测 `0x09DB0800/0x09A2C800`，span `0x384000`；
  面板 864×480，渲染面 1280×720×4。
- OSD：相机网格/箭头在第四块 OSD 平面（`0x05EE5DE4+0x1CC` bit0）；
  可见性 applier `0x0407F9AA`；hook 后仅对 LCD(`out==0`) 清 `v[8]`，
  **绝不碰 `v[7]`（UI 平面）**；28 B 跳板在 `0x03E9F0C8`；
  `v[9]` 与 `v[4..6]` 不动。
- 菜单：基础 4 页；产品版 9 页 + 相机页 0（32 行，真读真写）+
  相机页 9（22 行）+ 预览页 2/3；可见 4 行、窗口滚动；右上角显示
  page/total；按 48 行 band 渲染，`g_present=(c<<8)|a`。
- 关键点：先冻结、后绘制、再回写索引；不是直接改 GPU/OSD 地址。

### 4.2 G95 对应

- 回放 swap 漏斗 `0x848DE41E`（patch `0x848DE420`，原字
  `0x3A14B570`，续 `0x848DE424`），与 GX9 `0x0480A442` 是**同一段
  代码签名**。
- surface 记录 `S=[0x07F9F810+0x2C]`；实测 `S=0x07F9F760`、
  `surface=0x097AA200`、1024×768、stride 4096、32 bpp、
  bufA=`0x19D5C800`、bufB=`0x19A5C800`。
- 冻结 swap 时写当前 idx、drain GPU、返回 1；两个 scanout 缓冲都画。
- **教训**：不能显示/GPU 未就绪就冻结。G95 加 60 帧 settle：
  前 60 次 swap 原样放行，不调 EGL；第 61 帧起才冻结/绘制。
- 等待函数必须是 `eglWaitClient 0x0490F872`（导出表
  name→`0x0490F873`），不是 `eglWaitGL 0x04911103`；调错会死机。
- G95 还没有“交还整帧/释放”的路径；回放退出由原厂接管。

---

## 5. 菜单

### 5.1 B（gx9-nova-menu）：9 页 / 47 行 / 147 值

- 菜单有页注册表（11 页，state=4 的 6 页有表指针）；页 0 相机 32 行，
  页 9 22 行；离线模型与真机逐项对上（行数、`sub==0` 的 9 行、
  `0x0007` state=2、每行值个数 `nv`）。
- 读：`p_peek16/8/32(mirror+off)`；写：填 `G_BLOCK 0x0613B0E0` →
  `p_call(0x04270043)` level=2 → 固件自己的 case 体 → **回读同一字段**
  校验。没有一处直接写字段；位域由固件 `bfi` 读-改-写。
- 写失败显示回读真值，不假装成功；`0x1A` ISO Limit 有单调闸门。
- `navv18` 起 38 条实测写路径只开放 13 条白名单（页 0 六条、页 9 七条）；
  非白名单按 SET 不写 `G_BLOCK`、不调 dispatcher，日志记
  `ok=0 why=notwhitelisted`。
- 每次提交前后快照 664 B（`0x03EAF000..+0x664` 与其 RAM 镜像
  `0x0613B518..+0x664`）做侧写审计；非 0 提示 “Other rows changed: reboot”。
- UI 任务队列：`ui_wake` 投 `{0xC1,0xE8,0xE8004,0,0}`（固件 `0x03F6D638`
  合成的块），1500 ms 超时；失败显示回读真值。
- 菜单渲染：可见 4 行、窗口滚动；48 行 band；`g_present=(c<<8)|a`。

### 5.2 G95 对应

- 当前 3 行（LUT OFF / VELVIA 50 / ACROS），32 位标签位图约 72 KB；
  d-pad 上下选，SET 关，AF/AE 只开门。
- 24 look 需要：8 位标签掩码（省约 58 KB）→ 3 行窗口滚动/分页；
  数据驱动，不写 24 段分支。
- G95 是整幅双缓冲直写（1024×768×4×2），没有 band 缓冲；
  这比 GX9 的 48 行 band 更省插件内存。
- G95 **还没有写相机设置**的菜单；LUT 只写 staging section。
  要扩展到视频规格/相机设置，必须先找 G95 自己的“字段块 +
  dispatcher + 回读”路径，不能照搬 `0x0613B0E0`/`0x04270043`。

---

## 6. LUT（本文件最重要的一节）

### 6.1 A（novax9）：单漏斗 + apply caller

- 单漏斗：`HW 3D-LUT MMIO <- 0x04040d18/0x04046828 <- 0x0403e87e
  <- 0x0403e990 (LUT3D_PUSH) <- callers`。
- apply caller：`0x0403f31e`（`bl 0x0403e990`，原字 `0xfb37f7ff`）
  覆盖 **live view + still capture**。
- playback：`0x0403f7b6`（`b.w`，LR=`0x0403e07a`）是
  playback/auto-review，**不要钩**，否则回放会二次上色。
- section：`image+0x14e4`；`+0x00` unit（0 live / 1 still，别动）、
  `+0x04` flags、`+0x06` 零、`+0x08` mode=7、`+0x0C` 729 节点、
  `+0xB70` 8 B 签名。
- flags：`0x05` 只走 chroma，**luma 被丢掉**；`0x07` 全 Y+Cb+Cr。
  纯 luma LUT（Y 反相、Cb/Cr 恒等）可做决定性 A/B：0x05 看不出，
  0x07 是负片。
- HOT（禁止 trampoline）：`0x04230a02` ISP commit（约 1236 次/秒）、
  `0x041c7e80` stills section builder（每帧）。规则：每秒多次的函数、
  capture/ISP commit 路径都不要包；apply caller 是低 cadence 的
  call-site patch，安全。
- preimage：每个 patch 前核对原字节（如 `0x0403f31e == 0xfb37f7ff`）
  和 identity（model `"DC-GX9"` @ `0x03f1c020`，version `0x0151`
  @ `0x03f60002`）；不匹配 fail-closed。

### 6.2 B（gx9-nova-menu）：同样的 LUT 站点

- 唯一 live+capture 调用点 `0x0403F31E` `bl 0x0403E990`；另一条
  `0x0403F7B6` 是 playback 的 `b.w`。
- sec=`image+0x14E4`；flags `0x07` 完整，`0x05` 丢 Y 仅色度；
  签名在 `+0xB70`。
- 8 B 跳板 `0x03E9F0EC` → relay 写 2916 B 表后调固件 apply。
- saved-JPEG 修法（0.1.3）：单一硬件漏斗同时给 live view 和 still；
  每胶片变化签名 + 完成屏障 + 无锁双缓冲 + SMP cache + playback guard；
  已排除 Photo Style `0x0c`、slot 表 `0x05f7eb5c`、直接写 `0x074f2544`。

### 6.3 签名 `sec+0xB70`（为什么“选了 Acros 还是彩色”）

GX9 规格（`CAPTURE-LUT-SPEC.md` §5）：

```
byte 0..2 = serial[23:0]              (比较)
byte 3    = 'L'                        (不比较，别放计数器)
byte 4..5 = 0x5800 | serial[31:24]    (比较)
byte 6..7 = 0x4c33                    (比较，防碰撞魔数)
```

- 比较器 `0x0423c628` 只比较 byte0..2 和 `+0x04`/`+0x06` 两个 u16，
  忽略 byte3；对照 per-unit cache `0x06359738[unit]`。签名不同才重新
  上传该 unit 的表。
- **固定签名会把 saved JPEG 冻结在本次开机的第一个 film**：live view
  还在变，但 capture 一直用第一张表。GX9 0.1.3 的 saved-JPEG bug 就是
  这么修的。
- 验证方法：把某个 look 做成“纯 luma 负片”这种不可能看错的变换，
  切换后拍一张、在电脑上看 JPEG；再切走切回，确认每次都重新应用。

### 6.4 G95 对应

- G95 live `0x8405C506` BL + still `0x8405C99E` 尾跳都到 `0x8405BB78`；
  section 布局与 GX9 同构。
- **still 尾跳必须用 `b.w` 分支**，不能改 BL（会覆盖 LR，已死机）。
- G95 commit `0x041DBB78`（运行时 `0x8405BB78`）调 `0x041DBA66`（运行时 `0x8405BA66`）；后者读 `sec+0xB70`、
  调比较器 `0x0437F20C`、用 per-unit 8 B cache；不同就 memcpy 并置
  changed=1。**G95 也有同一套签名规则**。
- 旧 G95 LUT stub 固定写 `0x4C000001/0x4C335800`（serial=1），
  所以第一次 look 之后 still 可能不重传——这解释了 Velvia→Acros
  仍是彩色，不一定是 flags 的错。
- **已修**：菜单构建 `S_SERIAL=0x80`；installer 每次加载 +1，
  key stub 每次上下选 look +1；LUT stub 写
  `(serial & 0xFFFFFF)|0x4C000000` 和 `(serial>>24)|0x4C335800`。
  新构建 `3114f44b…`，审计/仿真/预检 34 项 PASS，未上机。
- **待办**：`lut_multilook2`、toggle、selector 等旧构建仍固定签名；
  24 look 测试前必须移植 serial。

---

## 7. 写相机设置（B 的独门）

- 读：`p_peek16/8/32(mirror+off)`。
- 写：填 `G_BLOCK 0x0613B0E0` → `p_call(0x04270043)` level=2 →
  固件自己的 case 体 → 回读同一字段校验。
- 位域由固件 `bfi` 读-改-写，不直接写字段。
- 侧写审计：每次前后快照 664 B（`0x03EAF000..+0x664` 与
  `0x0613B518..+0x664`），日志 `p9side=<计数> <地址:旧:新;…>`；
  非 0 提示 “Other rows changed: reboot”。
- 白名单：38 条实测写路径只开放 13 条（页 0 六条 / 页 9 七条）；
  非白名单不写 `G_BLOCK`、不调 dispatcher。
- `0x1A` ISO Limit 有单调闸门；单发按设计不写。
- UI 任务队列：`ui_wake` 投 `{0xC1,0xE8,0xE8004,0,0}`；1500 ms 超时。

**G95 现状**：未做。G95 目前只写 LUT staging section；要写相机设置，
必须先定位 G95 的字段块/dispatcher/回读路径，不能照搬 GX9 地址。
这是 P4 之后的事。

---

## 8. 安全 / 恢复

| 项目 | 措施 |
|---|---|
| A novax9 | 每个 patch 前 preimage + identity（model/version）；不匹配 fail-closed；不钩 HOT 函数；playback 路径不套 LUT；1 MiB 上限；`GX9S` 40 B 自校验 |
| B gx9-nova-menu | 152/288 B loader 失败尾调用原函数；`GX9S` 自校验；写路径白名单 + 664 B 侧写审计 + 回读；`0x1A` 单调闸门；SMP 全核 I-cache 广播；一张卡只改一个变量；拔电池 ≥2 分钟清 RAM |
| G95 当前 | 地址审计 + 预检（hook 原字/模式/prologue/ABI/首帧）+ 60 帧 settle + drawn gate + hold cap 1200 + consumer 只改拷贝；卡上保持 no-op；不写 flash |

**恢复差异**：

- GX9 关机是软开关，RAM 会活到拔电池；所以“关机”不等于回滚。
- B 的退出：Fn2/AFAE/HOLD 超时/关机；黑屏用拔电池 ≥2 min + 卡内回滚包
  + 按住 Playback+Q.MENU 上电；三键 Playback+AF/AE LOCK+UP（mask 0x508）；
  刷官方 1.51 卸载。
- G95 已经用“拔电池 5–10 s”恢复过两次死机；flash 未动。

---

## 9. G95 映射/移植结论

1. **可直接用的机制**：单漏斗 + call-site patch；swap 冻结 + 回写 idx；
   `sec+0xB70` 签名；flags 0x07/0x05；preimage/identity；事件驱动按键；
   `MUTEKEY=2` 的选择性吞键思路。
2. **必须重测的常量**：所有 GX9 地址、surface 尺寸/stride、键字/位、
   OSD 可见性、LUT section 偏移、comparator。
3. **不能搬的**：243 KB 完整菜单、48 行 band、canister 纹理、
   GX9 的 `0x0613B0E0`/`0x04270043` 写设置路径。
4. **G95 已经做到的**：swap 冻结/双缓冲绘制、三行文字菜单、Velvia
   live+JPEG、键位映射、LUT 双路径、serial 修复（离线）。
5. **下一步**：先把 `3114f44b…` 的 settle/drawn/serial 版本做一次
   最小实机（回放→菜单→上下→SET→拍照），通过后再做 24 look
   标签压缩/分页；任何一步都不写 flash、不动 `0x40000000`。

---

## 10. 源码/文档索引

### A novax9（`third_party/repos/novax9`）

| 主题 | 文件 |
|---|---|
| 总览/安装 | `README.md` |
| loader/按键/LUT 调用点 | `docs/DEVELOPER.md` |
| 单漏斗/section/flags/签名/HOT | `docs/CAPTURE-LUT-SPEC.md` |

### B gx9-nova-menu（`third_party/repos/gx9-nova-menu`）

| 主题 | 文件 |
|---|---|
| 总览/操作 | `README.md` |
| 真机状态/10 项验证 | `CURRENT.md`、`reports/hw-verified-2026-12-11.md` |
| loader | `port/gx9/loader_gx9.S:58-152`、`reports/loader-hook.md:225-250` |
| 自校验 | `port/gx9/common/payload_verify.h:44-81`、`navv18/navanav.c:2320-2350` |
| 显示 | `port/gx9/hookdraw/sites.h:24-108`、`stub.S:28-49`、`reports/surface-hunt.md` |
| OSD | `navv18/osd_off.c:132-157`、`reports/osd-deep-2026-12-08.md:236-297` |
| 菜单 | `navv18/ui.c:99-136,625-633`、`navlib/nav_pages.c:151-165` |
| 按键 | `navv18/navanav.c:290-308,1424-1447`、`reports/key-input-gx9.md:15,39-44` |
| MUTEKEY | `navv18/mute_key.h:58-79`、`mute_key2.h:58-87` |
| LUT | `navv18/lut_hook.h:38-57`、`lut3d_lite.c:52-90`、`reports/lut-debug-2026-12-09.md:107-160` |
| 写设置 | `navv18/navanav.c:1546-1645`、`reports/sidebar-whitelist`、`abort8` |
| 安全 | `navv18/smp_sync.S:63-85`、`idgate.c:17-65`、`docs/SAFE_RULE.md:84-108` |
| 恢复 | `reports/recovery.md`、`install.html:218-225` |

### C qfpr/gx9-nova（`third_party/repos/gx9-nova-qfpr/repo`，HEAD `2eef9440…`）

| 主题 | 文件 |
|---|---|
| 总览/功能清单 | `README_CN.md:219-288`、`docs/zh/FEATURES_AND_CHANGES.md`、`docs/zh/ROADMAP.md` |
| 平台层（钩子/码率/片门全开/JPEG/ETTR/图像推送） | `src/gx9_plat.c:68-84,842-905,1641-1802,3642-3970` |
| 原厂菜单贴合 | `src/gx9_natmenu.inc:14-27,1966-2200`、`docs/zh/NATIVE_MENU_1.0.2A.md` |
| 数字 ND | `src/gx9_nd_*.inc`、`docs/zh/DIGITAL_ND.md:96-131` |
| 永久底座 / RAM 引导 | `perm_installer/docs/ARCHITECTURE_AND_SAFETY.md`、`src/stub/loader_stub.c`、`tools/gx9_ram_inject.py` |
| Wi-Fi/蓝牙共存 | `src/stub/wifi_guard.c:1-40` |
| 模拟器 | `emulator/pvc02v.c` + `pvc02v_*.inc`、`emulator/scripts/mk_gx9_flash_full.py`、`docs/zh/EMULATOR.md` |

## 11. 本机证据/对应文档

- `research/map/g95-swap-hook-static.md` — G95 swap
- `research/map/g95-key-bits.md` — G95 键位
- `research/map/g95-lut-two-path-static.md` — G95 live/still
- `research/evidence/lut_signature_gx9_finding_2026-12-12.json` — 签名规则 + 修复
- `research/docs/STATUS-2026-12-12.md` — 总状态

## 12. GX9 的 4K 全宽（`c24` full width）移植状态（2026-12-19 补记）

> GX9 与 G95 同为 IMX269 传感器，是"同传感器同代"的最近前人。以下为读
> 源码/报告所得；地址是 GX9 的，只当线索，G95 对应物必须在本机重新定位。
> NOVA 原始机制见 `prior-art-g85-nova.md` §12。

| 项目 | 内容 | 对 G95 的意义 |
|---|---|---|
| 菜单 | `port/gx9/navv24/nav_pages_v8.c:156-157,307`：`V_C24[] = {"OFF","24.00p (crop)","23.98p full width","24.00p full width"}`（navv10–navv24 的 `nav_pages_v8.c:157` 均有） | 只有选项文案；实现沿用 NOVA `expo.c` |
| PFW 是死组 | `reports/config-fixes.md` §2.1–2.3：GX80 的 12 站点里 `0x00280a00`、`0x006b5a28/2c` 未搬（addrmap REFUSE），`0x04682a3c/44` 期望值仍是 GX80 的 → `c24_set()` 全组校验必先失败（`C24E_PFW`），**一个字节都不写** | 安全失败设计的实例；G95 同样先全组校验再写 |
| 槽位教训 | GX80 把新 LVM 放空槽 35；GX9 的 35 是**活槽**（mode 0x0a、29.97、driver id `0x4000000a`，读表 row29/row46 都指向它）→ 覆写会毁 stock 4K30p；`port/gx9/patches/42-lvm-slot33-gx9.patch` 改用空槽 33（五张表同时为空才算空） | G95 必须先证明目标 LVM 槽五表全空、且无读表行引用 |
| 五张 per-LVM 表布局 | `config-fixes.md` §2.2：mode `0x0467d1c0+4i`、nominal `0x0467d2dc+2i`、fps×100 `0x0467d36a+2i`、pair `0x0467d3f8+8i`、driver `0x0467d630+4i`（i=0..70）；读表 72×20 B `{lvm, nominal, ptr, a, b}`；GX9 空槽写法 `0x0000ffff` | **扫描方法可借**（并行的 0xffff 终结小表 + driver id 表）；地址不能搬 |
| 剩余工作 | `config-fixes.md` §5(3)：PFW 的 5 个未搬站点 + `mode 9→4`（GX9 读出模式号与 GX80 不同）= "4K 24p 全幅在 GX9 能否成立的全部剩余工作"，其中 4 条为 medium 证据 | GX9 上**未完成**；G95 v8.8 实验用的也是模式 4，方向一致 |
| 10-bit / 4:2:2 | `third_party/repos/novax9`、`third_party/repos/gx9-nova-menu` 无位深/色度格式处理（搜索词同 g85 文档 §12） | no prior art；2026-12-19 追加：同代 GH5S/G9 的 10-bit 都靠原生 10-bit 档（GH5S `[RecQ_entry+0x14]==2`），G95 表里也有 52 行 `+0x14==2` 但判定谓词 0 调用者（`g95-10bit-hardware-recheck.md` §11、`prior-art-gh5s-yipeng.md`） |

**2026-12-19 回写**：`reports/lvm-4k.md` 的表结构（per-LVM 五表、12 B 时序行、0x3C 记录 H/L/VD、0x154 子表窗口宽高、81 MHz 帧率公式、哨兵行）在 G95 上**全部成立**，已按它解码 G95 固件：槽位分配与 GX9 的 24 个已分配槽逐一对上（模式编号 6/7/8/9/0xA → G95 7/8/9/10/11，哨兵 0x0B → 0x0C），G95 另有 4 个独有槽 63–66（模式 6，驱动 `0x40000022`）。见 `g95-4k-readout-tables.md`。

---

## 13. C = `qfpr/gx9-nova`：独占功能做法 + 模拟器（2026-12-28 补记）

> 仓库 <https://github.com/qfpr/gx9-nova>（GX9 MC282 / 固件 V1.5）。只读克隆
> `third_party/repos/gx9-nova-qfpr/repo`，HEAD `2eef94401958a44a0379f2a26072dbcde067f3a7`
> （2026-12-27，24 个提交）。以下行号都指这个提交。所有 GX9 地址**只当线索**。
> 本节只做读源码 + G95 固件只读静态核对；**没有实机操作、没有写卡、没有刷机**。

### 13.1 定位与验证程度

- **和 A/B 的区别**：A 只有规格文档，B 是自绘菜单；C 是把整套 NOVA 在 GX9 上跑通，
  再加 24 项独占功能（`README_CN.md:231-256`）、原厂菜单"贴合"（v1.0.2A）、
  数字 ND（v1.0.1）、Wi-Fi/蓝牙共存（`wifi_guard.c`）和 QEMU 整机模拟器。
- **真机验证程度**：源码里标 `Real-HW` 的节点在
  `gx9_plat.c:790,900,1150,1178,1288,1363,1467,1509,1547,1641,1680,1728,1858,1899,2116,2598,2757,3670,3838,3888,3927,4425`；
  README 的界面截图**全部来自 QEMU 仿真机**；4K 码率 125–200M 标"实验性"
  （`docs/zh/FEATURES_AND_CHANGES.md:43`）。引用 C 的结论时要分清这两类。

### 13.2 prior-art 表（节点 → 做法 → G95 对应 → 异同 → 本机验证）

| 节点 | C 的做法（文件:行） | G95 对应物 | 相同 / 不同 | 状态 / 本机验证方法 |
|---|---|---|---|---|
| 4K 码率 >100M | `gx9_plat.c:1641-1679`：不换 engine，原地改 6 条 4K entry 的 `+0x14`（峰值）、`+0x44`（目标 = 峰值×0.96）；`+0x4C` class **保持 2**。注释：写 3/4 会让编码器挂死、录完停不下来/关不了机 | 编码器 entry 表 `0x04502E10..`，步长 0x74，字段偏移相同（`g95-video-format-survey.md` §1.2）；我们 v6.0 只旁路 96M 钳位 → 125M 实机编码器卡死（`incident_2026-12-15_v60_125m_encoder_stall.json`） | 机制**相同**（同表同字段）；我们缺 per-mode 码率控制记录（`prior-art-g85-nova.md:522`） | C 印证了"档位不能 >2"的怀疑，但没给出 per-mode 记录 → **线索，未解** |
| 片门全开 4:3 30p | `gx9_plat.c:1728-1802`：9 处补丁 —— movie key f8/engine_mode、相机 ID（PAL `0x2d→0x33`、NTSC `0x0b→0x11`）选 Table#1[14] **LVM 31 Mode 4**、原生 4:3 ISP 判定、采集窗口 16:9→4:3；不动传感器表、不动宽高比覆盖（避开 `0x040A747A` 死锁） | G95 有同款槽 31/32（模式 4，驱动 id `0x40000024/25`，`g95-4k-readout-tables.md` §1）；G95 OG 4:3 `3328×2496` 仅 **24p**（v9.3 实机 PASS）；1.12X 25p 已在用槽 32（`g95_nova_v12_3_zh_build.py:5-13`） | 机制**相同**（同 LVM 表）；站点**不同**：GX9 的 cam_id / ISP 判定 / movie key 三组字节模式在 G95 program **0 命中**（§13.3） | 9 处都要在 G95 重新定位。G95 模式 4 窗口 4204×2984 @29.97 ≈ 376 Mpx/s，高于实测 ~300 Mpx/s 上限（`g95_nova_v12_3_zh_build.py:5-9`）→ **30p 版很可能撞天花板（推断，未测）** |
| JPEG 95%/98% | `gx9_plat.c:3838-3886`：钩 `0x0408C344`（`bl 0x04095ECC`）；desc 6 字 `{通道, 型, 3 张 64 B 量化表指针}`；宽 ≥1600 且高 ≥1200 时三张表 ×50% / ×25%，缩略图不动 | JPEG 编码器寄存器块**相同**：`0x7C064000/0x7C074000`（G95 各 17 处引用）、`0x7C060000/0x7C070000`（各 19）、`0x7C068000/0x7C078000`（各 6）；函数族在 link `0x04236xxx..0x0423Axxx` | 硬件**相同**；量化表设置函数在 G95 **未定位** | 硬件基础已核实；下一步 = 在该函数族里找"写 3×64 B 表"的函数 → 未做 |
| 高光保护 ETTR | `gx9_plat.c:3888-3953`：读 `0x7C056800` 128 段硬件直方图（≥114 段算高光、≥122 段算溢出），在 AE pack 钩子（`0x04225C1E`）里把 `ae_ctx[0x30]` 曝光指数减 2/3/4（1/3 EV 步） | 原厂读取函数 link `0x043E2A00`：从 `0x7C056800` 一次拷 64 个 u32 = 128 个 u16 段（§13.3 [3]） | 硬件**相同**；AE pack 站点未定位 | 直方图读取可直接照原厂函数做（只读）；未做 |
| 有机画质 | `gx9_plat.c:3642-3661`：image `+0x99A..+0x9A8` 8×u16 锐化频段按比例缩；`+0x85C` u16 / `+0x1462` u8 降噪 | image 结构同构（0x210C、LUT `+0x14E4`，`g95-image-engine-lut.md` §1.1）；这三个偏移在 G95 未核对 | 机制相同，偏移待核对 | 未做 |
| 锁定色温 / WB 字段 | `gx9_plat.c:3679-3699`：`image+0x4C` → `image+0x10`，4 通道增益 `[B,Gb,Gr,R]`，合法范围 128..8192 | G95 `+0x4C..+0x52` 4×u16、`+0x10..` 候选增益（`g95-standard-wb-fields.md`，"WB 未证实"） | 同构；C 是真机证据 | 可作 G95 WB 字段语义的**旁证**（不是本机验证）；未做 |
| 硬件胶片颗粒 | `gx9_plat.c:1178-1187,1194-1219`：原厂每次半按快门都把非单色风格的颗粒字节清零；C 钩拍照准备函数（`0x041D443A`，`bl 0x041D4D52`，`r0 = shot_desc`），没开创意滤镜时写 `shot_desc+0x71C = 1`（kind=9）、`+0x720 = 档位 1..3` → 原生 Box-Muller 高斯 + 硬件缩放器给**所有**彩色/LUT 风格的照片加"只含亮度"的颗粒；另按 ISO 自动减弱（`gx9_effective_grain_level`）。取景端是否同步显示真颗粒，文档前后说法不一致，**未确认** | G95 同一引擎已字节级确认：颗粒 Worker `0x041D3C9E`、与 GX80 `g9grain.c` 同构的 BL 钩点 `0x041D4126`、权重表（`g95-film-finetune-static.md` §1.2）；当时缺的正是"给普通彩色照片开颗粒"的开关 | 机制**相同**（同引擎）；`shot_desc` 偏移在 G95 未核对 | 线索变具体：待核对 G95 的拍照准备函数与 `shot_desc +0x71C/+0x720`；未做 |
| 原厂菜单"贴合" | `gx9_natmenu.inc:14-27`：原厂菜单状态 RAM（tab id / 光标是否在左栏 / 菜单是否打开），**硬件 RAM diff** 得到；`:1966-2200`：按键 tick 里在左栏最底项吞 ▼/拨轮并做跨帧握手；`gx9_plat.c:2641`：AVIO 提交钩子同一 VBlank 换成 NOVA 预渲染帧；另在原厂 OSD 上"盖"一个 ✨ 图标 | 路线 A（真菜单项）已证伪（`g95-native-menu-entry-survey.md`）；G95 原厂菜单状态变量未找；按键层有 bug2 教训 | 机制**不同**：不是真往原厂菜单加项，是"贴"上去接管画面 | 新做法。第一步用现成 RAM 快照工具找状态变量；未做 |
| 60 Hz VBlank 切屏 | `0x0405F1BA`（写暂存槽）→ `0x0408D25C/68`（置 VBlank 锁存）→ `0x0406122E(2)`（唤醒 AVIO 任务）；原厂菜单默认 7.04 Hz 定时刷屏 | G95 `SetOsdDisplaySource 0x04048CFA` / `SetGfx 0x04048FCC`（`g95-display-osd-static.md`） | 同类；地址不同 | 仅当 G95 菜单有刷新滞后时才值得做 |
| Wi-Fi/蓝牙共存 | `src/stub/wifi_guard.c:1-40`：NOVA 动态内存搬离 Core-3 Linux 区（GX9 `0x00120000..0x03DFFFFF`）；钩最早 Wi-Fi 驱动入口 + 3 个会话初始化点 + Core-3 载入点 → 进 Wi-Fi/休眠/远程唤醒前**还原全部补丁**，退出且 Linux 就绪后热重载 | G95 **用户实测 2026-12-28**：插件开着拍照 + 实时传手机 PASS，手机上也是黑白（`evidence/wifi_bt_plugin_coexist_user_2026-12-28.json`，口头、单次、无日志）；遥控取景拍摄、休眠后远程唤醒、传完后插件状态**未测**；G95 的 Linux/APU 内存区未定位 | 主场景**不冲突**（与 GX9-nova 当初的情况不同：G95 插件不在那块内存里） | **不需要做**；其余场景实际用到且出异常再查 |
| 免刷机 RAM 引导 | `tools/gx9_ram_inject.py`、`desktop_loader/`、`android_loader/`：工程模式 USB（`04DA:2370`）写 RAM + 逐字节回读 | G95 服务模式 loader v2 实机成功过（`loader_v2_hw_success.json`），现为历史版本 | 同类 | 可选：给不敢刷机的用户一条零风险试用路径 |
| 永久底座 | `perm_installer/docs/ARCHITECTURE_AND_SAFETY.md:21-47`：program 只改 3 处（按键扫描 `bl` 重定向、换 ECDSA 公钥、尾部 0xFF 区放 1,016 B 桩）；五重防崩（软浮点、DMA 缓存、六重取景稳态门控、NCRS 热重启熔断、驻留头自检） | 底座 `68eb2f0a…`（已刷，读回确认） | 机制不同（我们走 postboot1 + policy） | 我们首次回放才加载、不在开机时自动加载，无开机死循环风险；暂不需要 |
| QEMU 整机模拟器 | `emulator/pvc02v.c` + 7 个 `.inc`（610 KB）：Cortex-A7 + GIC-400，loader1→2→3→program 原厂固件全程启动；虚拟传感器/ISP、M43 镜头协议、JPEG 编解码、触摸/拨盘、NAND/SD 持久化。`mk_gx9_flash_full.py:31-47` 解析官方 UPD 组件表（内层头 `@0x200`，36×92 B 表 `@0x2EC`）生成 NAND 镜像 | G95 SoC 同为 `pvc02v`（DTB `panasonic,pvc02v-brb`，`STATUS-2026-12-20.md:167`）；G95 解密组件 `00_loader1…10_dram_sleep` 与它要的输入一致；UPD 表结构相同 | 硬件**同族**；显示（G95 1024×768 32 bpp + EVF）、按键矩阵、分区参数不同 | 大工程（独立立项）；未做 |
| 数字 ND ND2–ND8 | `docs/zh/DIGITAL_ND.md:96-131`：Venus `M5` 硬件多帧合成（SCN 17 引擎），N+1 拍丢首帧，线性等权，12 分区运动向量对齐，1/1 光圈保持 | G95 Live ND4–ND64 走原厂**多重曝光引擎**（实机 PASS，`evidence/nova_v13_0_2_hw_uat_2026-12-21.json`），无对齐 | **不同引擎**；对齐代码不能搬 | 可借鉴"丢首帧"思路；不立项 |

### 13.3 本机核对结果（只读静态，2026-12-28）

证据目录：`research/evidence/gx9qfpr_crosscheck_static_2026-12-28/`
（`scripts/` 4 个只读脚本，均过 `g95_addr_lint.py` PASS；`outputs.txt` 原始输出）。
输入：`firmware/program_full.bin` SHA-256 `0673c7a127d4a228446bc7764ccf8cb20fe2435f5c3a8433218479dc7d772ce9`。

1. **GX9 常量在 G95 program 的引用**（`outputs.txt` [1][2]；link = `0x04000000` + 文件偏移；
   4 字节对齐字面量计数）：`0x7C056800` 1 处（池 `0x043E2AD8`）；
   `0x7C064000`/`0x7C074000` 各 17；`0x7C060000`/`0x7C070000` 各 19；
   `0x7C068000`/`0x7C078000` 各 6；`0x7F030014` 2 处（`0x0490EA24`、`0x04913700`，
   **上下文未反汇编确认**；`lit_search.py` 的 lit 计数上限 12，以 `range_scan.py` 为准）。
   GX9 的 RAM 地址（`0x06138210` ISO、`0x0613B76F` EV、`0x06138152` 风格、
   `0x0612E740/0x0612E764` 原厂菜单状态、`0x03EB5A04` 快门数）在 G95 **0 命中**
   → 两机 RAM 布局不同，RAM 类常量一律不能搬。
2. **JPEG 寄存器块**：G95 引用 `0x7C060000/0x7C064000/0x7C068000` 及通道 1 的
   `0x7C070000/0x7C074000/0x7C078000`（`outputs.txt` [2]），与 GX9 同一块硬件。
3. **硬件直方图**：`outputs.txt` [3]。link `0x043E2A00` 的原厂函数在
   `0x043E2A18..0x043E2A24` 用 `ldr.w r3,[r2,r1,lsl #2]` → `str.w r3,[r0,r1,lsl #2]`、
   `cmp r1,#0x40` 循环 64 次，`r2` = 池里的 `0x7C056800` → 一次读 64 个 u32 = 128 个 u16 段。
4. **片门全开站点**：`outputs.txt` [4]。GX9 的 `cmp r7,#0x2d … cmp r7,#0x0b`、
   `cmp r0,#0x34 … cmp r0,#0x13`、movie key `8 … 32,33` 三组模式在 G95 **0 命中**
   （`u32 32, u32 33` 相邻 10 命中、`cbz r0,#0xE0` 74 命中，都是通用模式，无意义）。

### 13.4 与 G95 v13.17 的功能对照（2026-12-28 盘点）

G95 插件是 Python 构建器直接拼出的 Thumb-2（无 C 源码），`131,024 / 131,072 B`，
窗口已满 —— 所以"移植"只能借**做法**，新功能要么很小，要么先扩窗口。

- **重合（两边都有）**：胶片 3D LUT（G95 24 槽 / GX9 87 款内置）、强度、色调、HSL、
  分色、配方/预设、29:59、FHD 高码率、同步扫描、自动 ISO 上下限、画幅线/安全框、
  录制红框、夜间红屏、快门数、中文自绘菜单、长按 MENU 入口、DISP 预览、永久底座。
- **G95 有、GX9 没有**：Live ND4–ND64（64 张自动连拍）、Cinema 4K、1.12X 4K、
  FHD 200M ALL-I、两层 LUT + 每槽微调、12 个预设槽。
- **GX9 有、G95 没有**：相机内直接读 `.cube`；可编辑 8 通道 HSL / 自由色调曲线 /
  黑白滤镜；硬件胶片颗粒；JPEG 95/98%；ETTR；有机画质；锁定色温；电池 % + 电压；
  原图对比键；取景快捷浮窗；原厂菜单贴合；Wi-Fi/蓝牙共存；片门全开 30p；
  4K 24.00p；免刷机引导器 + 手机端；QEMU 整机模拟器。

### 13.5 可移植清单（按价值 / 难度；均为**建议**，未立项）

| # | 候选 | 价值 | 难度 | 前提 |
|---|---|---|---|---|
| 1 | 高光保护 ETTR | 中高 | 小 | 直方图读取已核实；需定位 AE pack 站点（G95 另找） |
| 2 | JPEG 95%/98% | 高 | 小–中 | 在 `0x04236xxx..0x0423Axxx` 函数族里找量化表设置函数 |
| 2a | 硬件胶片颗粒 | 中高 | 小–中 | 核对 G95 `shot_desc +0x71C/+0x720` 与拍照准备函数；只影响 JPEG、不碰 RAW |
| 3 | 电池 % / 电压 | 低–中 | 小 | `0x7F030014` 上下文确认；DMW-BLC12 曲线重新标定 |
| 4 | 有机画质 | 中低 | 小 | 先核对 image `+0x99A/+0x85C/+0x1462`；原厂锐化 −5 是否已够用要实测 |
| 5 | Wi-Fi/蓝牙共存排查 | — | — | **已划掉**：用户 2026-12-28 实测“插件开着拍照 + 自动传手机”PASS，同日补测“手机 App 经 Wi-Fi 连相机遥控拍照 + 发送”PASS；仅远程唤醒/遥控录像/长时间会话未测，用到再说（`research/evidence/wifi_bt_plugin_coexist_user_2026-12-28.json`） |
| 6 | 原厂菜单"贴合" | 中（体验） | 中–大 | RAM diff 找状态变量；按键层风险 |
| 7 | 4K 码率 >100M | 中 | 中 | 先定位 per-mode 码率记录；不再裸旁路钳位 |
| 8 | 片门全开 30p | 中 | 中 | 先算清 376 Mpx/s 是否可行，再找 9 处站点 |
| 9 | 相机内读 `.cube` | 中 | 中 | 先扩插件窗口 |
| 10 | QEMU 整机模拟器 | 最高（长期） | 大 | 独立立项 |

### 13.6 不能搬 / 负结果

- **所有 GX9 地址、RAM 变量、键值、尺寸**：两机 program 布局不同、RAM 布局不同（§13.3 第 1、4 条）。
- **数字 ND 对齐**：引擎不同（`M5` vs 原厂多重曝光）。
- **触屏内存池修复、波谷快门、手抖提示、Cinelike D/V 隐藏曲线、V-Log 监看还原**：
  G95 原厂已有 Cinelike D / V-Log L；其余为 GX9 特有问题或低价值。
- **C 的 4K >100M 不能直接当作 G95 可行**：G95 自己的 125M 实机卡死记录仍在，
  C 没有提供我们缺的 per-mode 码率记录。

### 13.7 复现

```bash
cd <仓库根>
EV=research/evidence/gx9qfpr_crosscheck_static_2026-12-28
python $EV/scripts/lit_search.py firmware/program_full.bin 0x04000000 0x7C056800 0x7C064000 0x7F030014
python $EV/scripts/range_scan.py firmware/program_full.bin 0x7C060000 0x7C07FFFF 0x04000000
python $EV/scripts/funcwin.py  firmware/program_full.bin 0x043E2AD4 0x600
python $EV/scripts/og_patterns.py firmware/program_full.bin
```

## 14. 桌面加载器文档的可用做法（2026-12-28 补记，界面整理时用到）

- `third_party/repos/gx9-nova-qfpr/repo/docs/DESKTOP_LOADER.md`（中文版 `docs/zh/DESKTOP_LOADER.md`）：
  开头先给“100% RAM-only · Zero Flashing · Zero Brick Risk”三句话，然后
  **Before You Start (All Platforms)** 4 条：文件放卡根 → 关机 → 按键组合进服务模式 → 插 USB；
  之后才是各平台命令与排错。
- 借用：把“开始前必须做完的事”集中成一张清单，并在最前面说清“这一步不会改什么”。
  G95 向导对应：第 3 步四行“现在做”、第 4 步红色高风险框里的“开始前确认”、帮助页“要准备什么”。
- 差异：GX9 加载器是纯命令行、无 GUI、无救砖分支；G95 向导需要图形界面、官方固件校验和
  恢复原厂/救砖两条路径。未借用任何命令、地址或原文。
- G95 侧落地见 `research/stages/WIZARD_UI_2026-12-28.md`。
