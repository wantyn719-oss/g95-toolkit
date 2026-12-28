# 10-bit 4:2:2 二次调查（硬件层推理）——2026-12-19 深夜

> 起因：用户转来小红书帖（“AI逆向解锁松下g85 4k60p420 10bit已完成”）：
> 正文：“4k 30 10bit 422 已完美 无裁切 可是60p只能抗住420 1.1倍裁切 而且码率最高只能测试到50M 在高拍摄1到3秒报错 片门全开加速解锁中 别抱多大希望 硬件上限了”。
> 附图：G85「录制质量」界面显示 `MP4 / 3840×2160,30p / 图像感应器输出 30p / 100Mbps / 4:2:2 10bit / AAC`，右侧档位 `4K 100M 30p / 4K 100M 25p / 4K 100M 24p / FHD 28M 60p`，页码 1/3。
> 用户要求：不要轻易否定，从硬件底层推理；并问 GX9（与 G95 同传感器/同代）有没有可能。
> 性质：离线调查，无实机操作。

## 1. 网上能找到什么

- Exa/Bing/YouTube/B站/GitHub 搜索（中英文，“G85 10bit 422 unlock / 松下g85 10bit / AI逆向解锁松下g85”等）：
  **找不到这条小红书帖或其做法**（小红书搜索后端本机未登录，Exa 也没索引到）。
- 公开资料只找到：2019-07 官方固件 1.3 公告（G85/G95/GX9/G9/GH5 同批更新，只有镜头兼容性）；没有 G85 10-bit 的公开改机项目。
- 本地两个 GX9 改机项目（`third_party/repos/novax9`、`third_party/repos/gx9-nova-menu`）：全网 Grep `10.?bit|422|4:2:2|bit_depth` 无任何相关内容（no prior art，`prior-art-gx9.md` 已记）。
- 结论：**该帖是本调查目前唯一的来源**；方法（“AI 逆向”）无公开细节。

## 2. G95 固件里 10-bit 相关的“痕迹”（本轮新发现加旧结论）

### 2.1 新发现：菜单层（`09_postboot5.bin`，link 基址 `0x053B0000`）里有整套 10-bit 档的菜单项 ID 与名字

- 文件 `0x07C400..0x085xxx` 区域有一大片 `<item id="menu_item_id_v_quality_*_10bit" enable="%s" />` 模板（多语言/多容器）：
  例：`menu_item_id_v_quality_mp4ed_30p_400mbps_c4k_10bit`、`..._mp4ed_c24p_150mbps_4k_10bit`、`..._mp4ed_30p_150mbps_c4k_10bit`、
  `..._mov_c24p_100mbps_10bit`、`..._mp4hevc_30p_72mbps_4k_10bit`、`..._400mbps_a6k_10bit`、`..._mp4ed_60p_200mbps_10bit` 等（含 400M/200M/150M/100M/72M、c4k/4k/a4k/a6k/6k 各种组合，覆盖 30p/25p/24p/60p/50p/c24p/c48p）。
  这些是 GH5/G9 系共享代码里的菜单“启用条件”模板；G95 上这些档当然不会启用。
- 文件 `0x085500..` 有一大片“档位名字符串表”（`mp4ed_30p_400mbps_4k_10bit`、`mov_...`、`mp4hevc_...`…）和它们的指针表（`0x087470..` 附近；同一张大表里还有照片格调/测光等名字）。**没有找到引用这张指针表的代码**（无字面量/无直接指针，可能由别处基址+偏移或跨组件取用，未证）。
- 这些只是资源/字符串；没看到对应的启用逻辑或编码参数。

### 2.2 旧结论（复核仍在）

- 录像规格总表（program `0x045EE49C`，207 行）有 61 行“10-bit 样”档：族 (1,2) 52 行（O*/P*，标 400M/150M/200M/100M，引擎码 `0x2003..0x203A`）、族 (2,1) 9 行（HF*/HD*，200M/72M，引擎码 `0x1002..0x100B`）；字段和 8-bit 族 (0,0) 一样，只是这几个字段没有任何活动代码去读：
  - 读 `+0x10/+0x14`（格式族）、`+0x1C`、`+0x28`、`+0x2C/+0x30`（引擎码）的 getter 在 program 内 0 调用者、无导出指针（加密/间接调用者查不到）。
  - 全部已解密组件里，10-bit 族引擎码 `0x1002..0x100B`/`0x2003..0x203A` 作为 **32 位值**在 postboot2 等录像层里出现次数为 0（或噪声级），而 8-bit 族引擎码在录像层的记录表里到处都是。
- 传感器侧：读出描述头里本来就有 10-bit 读出（如模式 11：**5280×2400，10-bit**；模式 4：5280×3044，10-bit）→ **传感器能输出 10-bit 数据**。

### 2.3 编码器配置结构里的字段（本轮抽查）

- 编码器入口表（program `0x04502E10` / `0x04503130` 起，0x74 B 记录，53+ 条）：字段 = 目标码率/宽高/level_idc(0x33=51)/GOP/max 码率/时间基/几个小枚举（+0x24、+0x28、+0x4C、+0x50/+0x58、+0x70 标志）。
  **没有直接看到“位深”或“色度格式”字段**；也没有 profile_idc（100/122/244）可直接识别。
- postboot2 里与 4:2:2 有关的只有 MP4 元数据的字符串（`420_ / 422_ / 444_ / H264_ / H265_ / Intra`，位于 MP4 元数据写出代码附近）和 `<BitDepth>` 元数据模板——都是封装层文字，不是编码器参数。
- → **还没找到“把位深/色度喂给编码器”的配置点**。

## 3. 硬件层推理

- G85：16MP 那一代，2016 年；G95/GX9/G9：20MP IMX269 系，2018–2019；GH5（2017）原生 10-bit 4:2:2 4K30。
- 如果 G85 的帖子为真 → 那一代（比 G95 还早）的 Venus 引擎就能做 10-bit 4:2:2 编码（只是固件不给），那么 G95/GX9 这一代硬件更没理由不行。**硬件能力大概率在，缺的是让编码器按 10-bit/4:2:2 工作的配置/开关**。
- GX9 与 G95 同传感器同代（GX9 官方规格同样只有 8-bit 4:2:0；两个 GX9 改机项目没碰 10-bit）。“GX9 能不能”没有现成答案；若方法找到，对 GX9/G95 应同样适用。
- 和“G9 工具换规格键”的差别：那条路在 G95 上已证没有活的目标（见 2.2）。G85 的做法（如果是真的）必然不是简单换档，而是**直接构造/改写编码器配置**（“AI 逆向”可能的含义）。

## 4. 还没做、下一步（离线）

1. **找编码器真正的配置入口**：从 postboot2 的录像/编码层入手找 H.264 编码器的开/配置调用（例如按 “H.264 SPS/PPS 生成”、level_idc=0x33 的读者、`0x74` 记录消费者反查；也可从 postboot5 的 `Netmw_wlv_setting_request` 设置通道反查）。
2. 在编码器参数结构里确认有没有 **bit_depth / chroma_format / profile** 字段（8-bit 4:2:0 只是其中一个取值）；若有，就是可改的开关。
3. 查 postboot5 的 10-bit 菜单模板 `enable="%s"` 的求值逻辑（能力位从哪来）——看是否有“机器能力表”把 G95 标成不支持。
4. 对比 G9 工具与 GH5 资料里 10-bit 相比 8-bit 多出的编码器参数（若有公开资料）。
5. 以上任何一步找到实据前，不构建、不写卡（规则 14）。

## 5. 结论（当前）

- 不能因 G95 表里没有现成 10-bit 档就断定“硬件不行”——**本轮确认固件是共享 GH5/G9 代码基，10-bit 的菜单项 ID、档位名字、规格行都还在**（只是没接线）；传感器也支持 10-bit 读出。硬件层看，10-bit 4:2:2 **值得继续查**。
- 但“换档位编号”这条捷径依然不通（上一轮结论不变，范围限于此）。
- 目前缺的关键证据：编码器配置里“位深/色度”落在哪个结构/字段。


## 6. 追加：编码器层的“ProfileIDC”结构（同一晚）

- postboot2 字符串：`ProfileIDC=%u, LevelIDC=%u, ConstraintSetFlag=%u %u %u %u`（file `0x37CC78`，link/common `0x04FACC78`）
  ——被 ARM 代码（file `0x98F38` 处的 literal，函数在 file `0x98E80..0x98F78`）当 printf 参数打印；
  读的是一块 **编码参数结构**（`r7`）：
  - `+0x00` word、`+0x04/+0x06` u16、`+0x0A/+0x0C` u16、`+0x10/+0x12` u16（另一行 `Bitrate=%ubps, Framerate=%ufps`）
  - `+0x14` **ProfileIDC**（u8）、`+0x15` **LevelIDC**（u8）、`+0x16..+0x19` ConstraintSetFlag ×4
  - `+0x1A` u8、`+0x1C` word、`+0x20..` 字符串
- 也就是说：**编码器参数结构里确实有一个 ProfileIDC 字节**（H.264 标准里 100=High（8-bit 4:2:0）、110=High10、122=High422、244=High444）。
  下一步就是找 **谁给这个字节赋值**（从 0x74 入口记录来？还是由分辨率/码率决定写死的常量？）；以及同结构里有没有 chroma/bit-depth 字段。
- 与 10-bit 的关系：若把 ProfileIDC 改成 122（High 4:2:2）并配相应 SPS 参数（bit_depth_luma_minus8=2、chroma_format_idc=2）能成，那正是
  “构造编码器配置”路线；目前只找到“打印它的地方”，没找到“写它的地方”，也未确认编码器硬件接受非 100 的值。

### 6.1 进一步（同一晚）：打印 ProfileIDC 的函数与调用者

- 函数：postboot2 ARM `0x04CC84E0`（file `0x984E0`，长函数到 `0x98F78`）：
  `r0` = 上下文（先 `ldr r0,[r0]` 再当句柄用）；`r1` → `r7` = **编码参数结构指针**；`r2` → `r8`；`r3` → `r6`（0/1 标志）。
  - 前面日志打印的是入参块 `r4`（r0 指向的那块）：`[r4+0x04]` 字节 = `3` 或 `0x90`（模式码类）、`[r4+0x05]` ≤ 0x18、
    `[r4+0x20]/[r4+0x22]` u16、`[r4+0x24]`、`[r4+0x28..0x2c]` 字节、`[r4+0x38..0x42]` 字节组、`[r4+0x44]/[r4+0x48]/[r4+0x4c]`、`[r4+0x54]`…
  - 后段日志打印 `r7`（编码参数）：`+0x14 ProfileIDC`、`+0x15 LevelIDC`、`+0x16..0x19 ConstraintSetFlag`、`+0x1A`、`+0x1C`、`+0x20` 字符串。
- 调用者（ARM `BL` 到 `0x04CC84E0`）：`0x04C791D4`（file `0x491D4`）与 `0x04CE4814`（file `0xE4814`）。
  - `0x04C791D4` 处：`r0=[r4?]`、`r1=[r4+0x14]`、`r2=[r4+0x18]`、`r3=0` —— 编码参数结构的指针来自外层结构的 `+0x14`。
  - 旁边还有同胞函数 `0x04CC8F8C`（`0x04C791BC` 调用，`ldm r1,{r1,r2,r3}` 从 `r4+0x14`）。
- 还没找到：**谁给 `r7+0x14`（ProfileIDC）/`+0x15`（LevelIDC）赋的值**（结构指针经参数传入，写入在别的函数里）；
  也未确认结构里有没有别的“色度/位深”字段（`+0x1A/+0x1C` 或入参块里的某字节是候选）。下一步沿这两个调用者与写者继续。

### 6.2 再进一步：调用点是一个“命令分发器”，参数块是从消息结构里来的

- 调用 0x04CC84E0 的函数是 `0x04C790C0`（file `0x490C0`）：典型命令分发器——
  `ldr r3,[r0,#4]; sub r3,#0x3d; cmp r3,#0x30; ldrls pc,[pc,r3,lsl#2]`（按 0x3D..0x6D 的命令码跳表）。
  `r0`（=r4）是一条**命令/消息结构**：`+0x14` 是编码参数结构指针（r1），`+0x18` 是另一参数（r2）。
  同一分发器里还看到：`0x4C791BC bl 0x04CC8F8C`（兄弟函数，`ldm r1,{r1,r2,r3}` 从 `r4+0x14`）。
- 扫描 postboot2 中所有 `strb rX,[rY,#0x14]`（86 处）：`0x4CC9268/0x4CC9284` 落在兄弟函数 0x4CC8F8C 里，但那是
  **另一个结构**（写的是 0/1 布尔，`[r7+0x14]`/`[r7+0x15]`/`[r7+0x38]`…），不是 ProfileIDC 的那个结构。
  → 编码参数结构（0x4CC84E0 的 r7）是由分发器前方（发命令的一方）填好的，写它的代码不在这个分发器里。
- 下一步：从 `0x4C790C0` 的调用者/发命令方找“谁准备这条命令结构的 +0x14 参数块”，再追那块里 +0x14/+0x15 的写入者。


### 6.3 再往上追一层：分发器的唯一调用者 = 录像层的“消息循环”，以及 Video Encode Plug-in 的名字串

- `0x04C790C0`（命令分发器）的唯一 ARM `BL` 调用者：`0x04C7573C`（file `0x7573C`，函数区从约 `0x04C75640` 起）——
  同一条**消息循环**里并列调用很多命令处理器：`0x4C7A370`、`0x4C790C0`、`0x4C78A04`、`0x4C78920`、`0x4C78794`、
  `0x4C786EC`、`0x4C7852C`……（每个 `add r1, sp, #8; bl <handler>; str r0, [r4, #0x30]`）。
- 附近格式串属同一库（file `0x37A800..0x37D400`，postboot2 的 “Video Encode Plug-in” 日志区）：
  `Video Encode Plug-in`、`ApiSequencer [cmdOpen/cmdStart/cmdStop/...]`、
  `VideoSize=%ux%u, VideoCodec=0x%0.2X, VideoFormat=%u, FrameRate=%u`、`Bitrate=%ubps, Framerate=%ufps`、
  `ProfileIDC=%u, LevelIDC=%u, ConstraintSetFlag=%u %u %u %u`、`IsInterlace=%s, FrameRate=%u, 3DAttr=%s, AspectConvert=%s, AudioType=%s, AudioCh=%s` …
  这些是“视频编码插件 / ApiSequencer”的日志；我们的 ProfileIDC 打印就在这套 API 里。
- 现状判断：
  - 已找到的“编码参数”字段 = VideoSize / VideoCodec / VideoFormat / FrameRate / Bitrate / **ProfileIDC / LevelIDC / ConstraintSetFlag** / Interlace / 3DAttr / AspectConvert …；
    **没有看到单独的“位深”或“色度”字段**（VideoFormat 是别的含义可能性大，待证）。
  - 写 ProfileIDC 的代码还没定位（参数结构的指针从消息结构的 +0x14 传入；上游“发命令的一方”还没追到）。
  - 继续往下需要进入 `Video Encode Plug-in` / `ApiSequencer` 内部的参数构造（0x4CBxxxx–0x4CE**** 一带，量很大）。
- 至此本轮“静态追查”停在这里：没有足以证明“能”或“不能”的实据；下一步要么继续钻 Encode Plug-in 的参数构造，
  要么等有硬件可测时做寄存器/参数级实验（目前没有可构建的方案）。

## 7. 结果：ProfileIDC 的赋值点找到了，结构里没有位深/色度字段

**编码参数结构构造器 = postboot2 ARM 函数 `0x04CC25A0`**（file `0x925A0`；两个调用者：`0x04CC493C`、`0x04CC8EA4`）。
它把输出结构（`[sp+0x28]` 传进来的指针，`r4`）按固定布局填满：

| 偏移 | 写入内容 | 来源 |
|---|---|---|
| +0x00 | word | 入参 r0 |
| +0x04 / +0x06 / +0x08 / +0x0A / +0x0C / +0x0E | u16 常量 `0x1011`、`0x1100`、`0x1200`、`0x0100`、`0x1001`、`0x1012` | 写死在函数里（两次调用都一样） |
| +0x10 / +0x12 | 两个 u16 | 入参 r2 指向的两个 u16（调用者从 `0x4DE64DC` 拿到的值） |
| **+0x14** | **ProfileIDC = 0x64 = 100（High profile）** | **写死**：`0x04CC25F8 mov r3,#0x64 ; 0x04CC25FC strb r3,[r4,#0x14]` |
| **+0x15** | LevelIDC | 调 `0x04CC1F34(flag)`：flag==1 → `0x2A`(42)；否则 (level-1)∈{1,2} 查表、其余 → `0x28`(40) |
| +0x16..+0x19 | 4 个 ConstraintSetFlag 字节 | 全 0（`mov r3,#0; strb r3,…`） |
| +0x1A | byte | 入参 r3 |
| +0x1C | word | 栈参数 |
| +0x20 | 64 B 字符串 | memcpy 自入参 |
| +0x60 | 64 B 字符串 | memcpy 自入参 |

**核对结论**：
1. `ProfileIDC` 的赋值来源 = 构造器里的**立即数 `0x64`（写死）**，不来自任何表/配置/开关。
2. 这个“编码参数”结构里**没有任何“位深”或“色度格式”字段**（字段清单见上表，全部列出）；
   之前在全固件里的字符串扫描也没有 H.264 `High 4:2:2`/`High10`/`profile_idc=122` 之类的常量或枚举。
3. 结合 §2.2（录像规格表里的 10-bit 样行没人读）与 §6（编码参数结构只有 profile/level）：
   **G95 固件里找不到任何“把编码切到 10-bit/4:2:2”的配置项或开关**——静态可查的都查完了。
4. “必须实机”的边界：唯一能做的硬件实验是把 `0x64` 立即数改成 `0x7A`(High 4:2:2) 或 `0x6E`(High10)
   这类代码补丁；但编码器输入/像素格式仍是 8-bit（结构里没有位深字段可改），只能改 SPS 头，产不出真的 10-bit 4:2:2，
   而且改错 profile 可能让编码器报错/卡死。**没有依据、也没有可构建的可行方案去做这种实验。**
5. 因此对这轮的官方结论：**在 G95 固件配置层面，“换/改参数开 10-bit”无路**；要真 10-bit 只有两条：
   (a) 拿到 G85 那位“AI 逆向”的具体做法（他改的肯定不是这个结构——可能是编码器插件/固件内部的另一条路），或
   (b) 从编码器硬件/插件内部（不在已解密的可见参数里）动手——这超出当前静态线索，没有已知可下手的点。

## 8. 更正与细化（同一夜后续）：0x04CC25A0 构造的是“录像描述/封装信息”结构

按 0x4CC84E0 的日志串与字段逐一核对（0x4CC8EDC→`RecDescriptor...`，0x4CC8F04→`VideoPID...`，
0x4CC8F38→`ProfileIDC...`，0x4CC8F50→`PathStr...`）：

| 偏移 | 字段（日志证明） | 写入（0x4CC25A0） |
|---|---|---|
| +0x00 | RecDescriptor | r0 |
| +0x04 / +0x06 / +0x0A / +0x0C | VideoPID / AudioPID / PMTPID / PCRPID | 常量 0x1011 / 0x1100 / 0x0100 / 0x1001（+0x08=0x1200、+0x0E=0x1012 另两 PID/值） |
| +0x10 / +0x12 | MakerID / ModelCode | 入参 r2 的两个 u16 |
| **+0x14** | **ProfileIDC** | **写死 0x64（100, High）** |
| +0x15 | LevelIDC | 0x4CC1F34(flag)：flag==1 → 0x2A；否则查表/0x28 |
| +0x16..+0x19 | ConstraintSetFlag ×4 | 全 0 |
| +0x1A | CC5EnableFlg | r3 入参 |
| +0x1C | CodecCC5InfoSize | 栈参数 |
| +0x20（64 B） | PathStr | memcpy |
| +0x60（64 B） | （另一名字串） | memcpy |

→ 这是 **STC 录像/封装描述结构**（AVCHD/MPEG-TS 的 PID、RecDescriptor、MakerID/ModelCode + H.264 SPS 头字段），
`ProfileIDC=100` 写死在其中；**它同样没有位深/色度字段**。
注：它说明“ProfileIDC 在这条路里是常量 100”，但 H.264 编码器核心的 SPS 生成在编码器（插件/固件）内部，未必读这个结构。

- 6 个 u16 常量已被解释为 PID/其它，不再是“格式常量”；**“VideoFormat” 字段（日志 `VideoSize=... VideoFormat=%u ...`，0x4FACD94）
  出自哪里还没定位**——这是下一个要看的地方（它可能就是“格式/位深”那个字段的所在）。


## 9. “VideoFormat” 日志串是孤立串（无人引用）

- `VideoSize=%ux%u, VideoCodec=0x%0.2X, VideoFormat=%u, FrameRate=%u`（file `0x37CD94`，link `0x04FACD94`）
  在 postboot2 全镜像里**没有任何 32 位字面量/进制池指针指向它**（扫描该地址 ±0xd0 字节范围：0 个 pool word 命中；
  ARM `movw #0xCD94` / Thumb `movw #0xCD94` 也 0 命中）；其它已解密组件里也没有这个字符串。
  → 该日志（及其 `VideoFormat` 字段）在 G95 固件里**没有调用者**（从更高端机型继承的残留/被拿掉的日志）。
- 结合前几节（Encoding 结构里没有位深/色度字段；10-bit 档位行无人读；STC_MovEncInfo/描述结构里 ProfileIDC 写死 100），
  到目前为止**G95 固件里所有能查到的“编码格式/位深/色度”线索都指向同一结论：没有可用的 10-bit 配置入口**。
- 剩下唯一未探的静态面 = 编码器插件内部（更深的模块/硬件驱动层），那里没有可直接定位的字符串线索；
  继续只能盲扫反汇编，收益极低。**至此静态线索穷尽**。
- “必须实机”的边界：现在没有可构建、有依据的实机实验——唯一可能的改动（把 ProfileIDC 常量 0x64 改成 0x7A/0x6E）
  只改 Mux 描述头、编码器输入仍是 8-bit，不会得到 10-bit；且没有可验证的假设支持它。


## 10. 跨机型对照：同代 / 同引擎机型的 10-bit 是怎么存在的（2026-12-19 深夜追加）

用户要求“同硬件的其他机型、以及它们的破解项目全部彻查”。本轮新克隆并阅读了
**GH5S “Yi Peng”**（`d3n3m4/yipeng-gh5s`，只读 `third_party/repos/yipeng-gh5s/repo`，
索引 `prior-art-gh5s-yipeng.md`）；同代/同引擎对照汇总：

| 机型/项目 | 10-bit 状态 | 机制（源码节点） | 对 G95 的意义 |
|---|---|---|---|
| **GH5S**（Yi Peng，V2.5） | **原生** 10-bit 4:2:2（4K/A、C4K、UHD 4K） | `patches/open_gate.py:220-241`：`LookupRecQualityEntry(profile_id,&entry)` → **`[entry+0x14]==2` 即 10-bit 4:2:2**；`patches/open_gate.py:119-131`：10-bit 4K/A 8 个 selector `0x200E..0x2015`，每个带 RCP info（步长 0x74）、chan_ram、**GAIA HW blob**、slice 表；`:560-720` 在录制前按 selector 写 GAIA blob | **关键对照**：G95 规格表 `+0x14` 的值分布同构（见 §11） |
| GH5S 机内“8b/10b 切换” | 只是**已有** 10-bit 质量码之间切换 | `osd_c/osd_cinema.c:1657-1706` `MOVIE_10B_PAIRS`（26 对 10-bit 码，如 MOV UHD 0x8A/0x8B）、`:5051-5062` `SetMovieRecQuality` | 没有任何项目是“8-bit 档改造成 10-bit” |
| **G9**（lumix-g9-ram-unlocker） | **原生** 10-bit 4:2:2 | `payload/script_runner.c:325-420`：把菜单的 8-bit 质量码换成固件里已有的 10-bit 质量码 | 同“换码”思路；G95 没有 10-bit 码可换（旧结论） |
| **GH5**（Abiiscoding/gh5-firmware） | 原生 10-bit | README：GH5 固件 AES + ECDSA 签名，**只能读不能改**（无 10-bit 改动） | 无可用技术 |
| GX9（novax9 / gx9-nova-menu）、GX80（NOVA）、G85 | 无 10-bit 实现 | 搜索无位深/色度处理（旧结论，见三份 prior-art 文档） | 无对应物；G85 小红书帖仍是唯一“8-bit 机上做 10-bit”的来源，无方法 |
| S5（Luminol v_patch） | 原生 10-bit 4:2:2 ALL-I | `plugins/v_patch.c:454`：`desc[+0x24]==1` 判 10-bit；10-bit 档 ID 0x0090..0xB8 | 同为“原生档 + 数据补丁”；不提供从 8-bit 造 10-bit 的方法 |

- 附带观察：GH5S 的 Yi Peng 持久化安装用的是**空闲的 128 KiB postboot3/postboot4 LOAD 分区**
  （`tools/persistent_builder.py:10-13`、`README.md:30,97`）。G95 的 `postboot3/4` 同样是
  空壳（`LOAD` 头 + 0xFF，`postboot2-map.md` §7）——与本轮 10-bit 无关，仅记录同构点。
- 结论：**所有公开的改机项目都只使用原生 10-bit 档位；没有从 8-bit 机型“造出”10-bit 的先例**。

## 11. G95 规格表与 GH5S “10-bit 判定字段”对齐（本轮新证据）

- GH5S 判定 10-bit 4:2:2 的字段：`[RecQualityEntry + 0x14] == 2`（`open_gate.py:221-241`）。
- G95 207 行规格表（`0x045EE49C`，行 0x3C）的同一偏移 `+0x14` 取值：
  - `0`：146 行（(0,0) 族，原厂 8-bit 档）
  - **`2`：52 行**（(1,2) 族；4K 400M/150M、FHD 200M/100M；标签 `O*`/`P*`；selector `0x2003..0x203A`）
  - `1`：9 行（(2,1) 族；`HF*`/`HD*` 200M/72M；selector `0x1002..0x100B`）
  → 按 GH5S 的字段语义，G95 表里 **52 行 `+0x14==2` 就是“10-bit 4:2:2”档**（与上一轮的
  “10-bit 样行”判断互相印证，现在有了同代机型的字段级对照）。
- G95 `program` 里也有 GH5S 同款判定函数：
  - `0x0427E6AC`：读表行 `+0x14`（`ldr r0,[r0,#0x14]`）。
  - `0x0427EAB2`：调 `0x0427E6AC`，`cmp r0,#2` → 是=1 否=0（即 “is 10-bit 4:2:2 quality”）。
  - **全 `program` Thumb 扫描（2,626,372 条指令，含 skipdata；2026-12-19）：`0x0427EAB2`
    没有任何调用者；`0x0427E6AC` 只被 `0x0427EAB2` 调用；读 `+0x10` 的 `0x0427E69E`
    也 0 调用者。**→ 判定函数是**死代码**：G95 的活动流程（菜单/录像）不查询 10-bit 标志。
- 规格表里的 `+0x2C/+0x30`（0x2003..0x203A）与 GH5S 的 10-bit selector（0x200E..0x2015）
  同编号段——说明这张表和 GH5S 的 RecQuality 表同源；但 G95 的 `program`/`postboot1`/
  `postboot2` 里**没有**成簇的 `0x2003..0x203A` 描述符/GAIA blob 数据（32 位扫描；除 207 行表外
  只有零散 ID 表），也没有找到 GH5S 那样“selector → RCP/GAIA blob”的表。

## 12. postboot2 录像层（MovieSoft/Stc/VCL）里的颜色参数（本轮新证据）

- **Stc 参数结构转储**：ARM `0x04E70BB8`（副本 `0x04E71130`）按格式串打印 0x390 字节参数块：
  - file `0x37e7b0`：`ColorDepth = %s, ColorSampling = %s, InputColorDepth = %s,
    InputColorSampling = %s, ColorLevel = %s, IsBitComp = %s`
  - 字段：`+0x88` ColorDepth、`+0x8C` ColorSampling、`+0x90` InputColorDepth、
    `+0x94` InputColorSampling、`+0x98` IsBitComp（0/1 → FALSE/TRUE）、`+0x9C` ColorLevel。
  - 6 个枚举转字符串函数（`0x04E746DC..0x04E74748`）在本固件里全是**返回空串**的桩
    （`0x04FB2A7C`）→ 枚举名称字符串被裁掉，但字段/结构还在。
- **设置变化比较（另一内部结构）**：ARM `0x04D7B550` 比较两个实例的
  `+0x208`（ColorDepth）和 `+0x20C`（YC Format），不同则置位 `0x20000` / `0x40000`；
  等待函数 `0x04D84560` 对 bit `0x20000` 打印 `Color Depth Change!! WaitTime=%u ms`
  （file `0x3816ec`）、对 `0x40000` 打印 `YC Format Change!!`（file `0x3817e0`）。
  说明共享录像代码支持“色深 / YC 格式”作为可变参数。
- **色度枚举**：MP4 元数据写入（ARM `~0x04D82734`）：`[fp+0x58]` `1→"420_"`、`2→"422_"`、
  `3→"444_"`（file `0x384aec/0x384af4/0x384afc`）。
- **VCL_Open 参数转储**：ARM `0x04DED0B0` 打印 `Common Mode/Std`、`Video Mode/Interlace/ColorLevel`、
  `InputRate/FrameRate/SamplingRate/VSyncRate/TimeUnit/CamYcDelay`、`CHIP`、
  `AvfwWork/GaiaWork/EncStreamBuff/NonVclBuff/CABACBinWork/ShadowWork`、GOP/Rate/Image/OB
  等 → G95 编码器同样是 Avfw/GAIA 这套硬件编码器。
- **编码器参数构造器**：ARM `0x04D32A68`（由 `0x04D7EBF8` 录像 open 调用），把源结构字段
  映射到 VCL 参数：`源+0xf0 → 目标+0x208`、`源+0x80 → 目标+0x20c`、`源+0x9c(byte) → 目标+0x206`、
  `源+0xbc → +0x1e4/+0x1d8`、`源+0x238 → +0x1e8`、`源+0xb0 → +0x1d8`、`源+0xc0 → +0x1d0`。
  **这条路径没有读源结构的 `+0x88/+0x8C`（ColorDepth/ColorSampling 字段）**。
- 评估：录像层确实有完整的“色深/色度/422/444/ColorLevel”通用字段与等待逻辑（GH5 系共享代码），
  但 G95 里**没有找到任何把 ColorDepth/ColorSampling 设为 10-bit/4:2:2 的赋值路径**
  （字段的枚举名字符串也被桩掉；能直接看到的只有通用的结构字段）。

## 13. 综合结论（“彻查”之后）

1. **硬件/传感器**：G95 传感器读出描述里本来就有 10-bit 模式（旧结论，§2.2）；同代 Venus
   引擎的 GH5S/G9 原生 10-bit 4:2:2 交付，说明这一代硬件通路具备 10-bit 能力。
2. **G95 固件**：共享代码里 10-bit 的“零件”很多，但 G95 的活动路径都没接：
   - 207 行规格表有 52 行 `+0x14==2`（=10-bit 4:2:2，GH5S 同字段语义），但读 `+0x14`
     的判定谓词 `0x0427EAB2` **0 调用者**（死代码）；
   - 16 项视频质量菜单/PSM 词汇里没有 10-bit 档项（旧结论）；
   - 录像层有 ColorDepth/ColorSampling 字段与 420/422/444 枚举，但没有设定 10-bit 的代码；
   - 没有找到 GH5S 那套 10-bit selector → RCP/GAIA blob 的描述符数据。
3. **其他机型/项目**：GH5S（Yi Peng）、G9（RAM unlocker）、S5（Luminol）、GH5 的项目全部是
   **使用原生 10-bit 档**（换码/改码率/改几何/改描述符）；没有任何项目把 8-bit 机型改出 10-bit。
   GX9/GX80/G85 没有可用的 10-bit 实现。G85 的小红书帖（“AI 逆向”）是唯一声称
   8-bit 机出 10-bit 4:2:2 的来源，无任何方法/代码公开。
4. **结论（同上一轮，但证据更强）**：目前**没有有依据、可构建、可离线验证的 10-bit 4:2:2 方案**。
   在 G95 上“改质量码/换 selector/改标志”都没有目标可改（10-bit 档数据不在 G95 的活动路径里）；
   要复制 G85 帖子的做法只能直接改编码器/GAIA 配置，但 G95 没有对应的 10-bit 描述符/blob 可参照。
5. **“必须实测”的边界**：若还要往前，只剩 (a) 拿到 G85 帖子的具体补丁/方法（外部信息），或
   (b) 在实机上做无静态依据的盲试（把 VCL/GAIA 参数或 ProfileIDC 改成 10-bit 值）。
   (b) 没有可离线验证的假设、可能让编码器报错/相机异常，按规则 14（不得拿相机做调试、
   无依据不实测）**不做**。

## 14. 本轮方法与证据索引

- 新克隆：`third_party/repos/yipeng-gh5s/repo`（只读参考；`prior-art-gh5s-yipeng.md`）。
- 207 行表 `+0x14` 值分布：`map/data/g95-video-quality-table-045EE49C.txt`（52 行=2、9 行=1、146 行=0）。
- `program` Thumb 扫描（`0x0400001C..0x045EE49C`，capstone `skipdata`，2,626,372 条指令）：
  `q_find 0x0427E5F0` 12 个模块内调用者（正对照）；`0x0427E69E` 0；`0x0427E6AC` 1（`0x0427EAB4`）；
  `0x0427EAB2` 0。
- postboot2 新地址（均已用文件偏移 + `0x04C30000` 基址：读出 VA，未实机）：
  `0x04E70BB8`/`0x04E71130` Stc 参数转储；`0x04D7B550` 比较；`0x04D84560` 等待；
  `0x04DED0B0` VCL_Open 转储；`0x04D32A68` VCL 参数构造器；`0x04D7EBF8` 录像 open。
- GH5S 对照：`third_party/repos/yipeng-gh5s/repo/patches/open_gate.py:117,119-131,220-241,560-720`；
  `osd_c/osd_cinema.c:1657-1706,5051-5062`；`patches/bitrates.py:56-70`。



## 15. G95 的 AVC profile/level 配置点（2026-12-19 深夜追加，postboot2）

- 找到 postboot2 里把“档位选择”写成 H.264 配置字节的函数 **ARM `0x04F03468`**
  （被 `0x04F03814` 的调用链使用；`0x04F03380` 是选路助手）：
  - 20 字节记录（`r8`，`add r8,r8,#0x14`）：
    `+0x0c` time_scale（46980→48000/96000/192000 等）、`+0x10`（0x400/1）、
    **`+0x12` profile_idc、`+0x13` level_idc**。
  - `[r4+0x40]`（0..3）→ profile_idc：case0→**0x64 High**、case1→**0x4d Main**、
    case2→**0x42 Baseline**、case3→**0x02**、其他→0
    （`0x04F03588..0x04F035DC`）。
  - `[r4+0x44]`（值−0xa，0..0x34）→ level_idc 查表输出 10/12/13/20/21/22/30/31/32/40/41/42/50/51/52/60/61/62
    （`0x04F035E0..0x04F037A4`）。
  - `[r4+0x60]`（0x84→0x400 / 0x80→1）、`[r4+0x68]`（2/3/4→time_scale）。
- 源结构字段 `+0x40`/`+0x44` 的来源：`0x04D63068` 处通过对象 `[r5+0xe4]` 的虚表方法
  `+0x20`/`+0x24` 取回后写入 `[r4+0x40]`/`[r4+0x44]`（同处还有 `vtable+0x1c/0x28`、
  `[r5+0x120]==2` 时按半宽/16 对齐 `[r4+0x30]` 等）。
- **没有 10-bit profile 分支**：整个开关没有 110/122/244（High10/High422/High444），
  源码里也没有别处把 0x7a/0x6e/0xf4 写进 profile 的工作路径；这 20 字节记录里也
  **没看到 chroma_format/bit_depth 字段**。
- 下一步：确认这条记录被谁消费（是否真进编码器/只进封装），以及 `[r5+0xe4]` 对象
  是哪一类（它返回 profile/level 的取值由谁决定）。相关：§10–§13。


### 15.1 追到“活跃路径”与记录内容（2026-12-19 继续）

- `0x04F03468` 在本机没有直接调用者/指针（可能是共享代码残留）；**活跃版本是
  `0x04F03814`（被 `0x04EF8DDC`、`0x04EF9948` 调用）里同一套开关的副本**：
  `0x04F03814` 同样读源结构 `[r6+0x40]`（profile 0..3 → 0x64/0x4d/0x42/0x02/0）、
  `[r6+0x44]`（level 表 10..62），写入 `[fp+0x12]`/`[fp+0x13]`。
- 20 字节记录（fp）实为 H.264 **SPS/VUI 时钟+头字段记录**：
  `+0x08` u32 / `+0x0c` u32 由 `0x04F1CCCC` 按源 `[r6+0x34]/[r6+0x50]` 填
  （例如 12000/1001、12000/1000、3600/1001、90000/1000、154560/1001… 时间基），
  `+0x10` u16 = 0x400 或 1（源 `[r6+0x60]` 0x84/0x80），**`+0x12` profile_idc、
  `+0x13` level_idc**。记录里**没有 chroma_format_idc / bit_depth_luma_minus8 字段**。
- 源结构（0x198 B，含 `+0x40/+0x44`）由 `0x04EF8BB4` 从控制器对象的每路“流记录”
  `(obj + 0x224*idx + 0x58)` memcpy 得到；它的字段由更上层 Stc 层填充（未继续）。
- 结论（这条线）：G95 的活跃 AVC 配置构建器**只支持 High/Main/Baseline 三种标准 profile，
  没有 High10/High422/High444 分支**；记录里也没有 10-bit/4:2:2 的输入格式字段。想靠
  “改 profile”得到 10-bit 4:2:2，在这个配置点没有依据。


## 16. 芯片/硬件层排查（2026-12-19 继续）

- Linux 侧：`30_dtb.bin`（4 KB，board = `panasonic,pvc02v-brb`）只有 GIC/uart/sdio/timer 节点；
  `31_zimage.bin` 解压出 4,998,688 B vmlinux（gzip @0x406f），**无任何 video codec/encoder 驱动串**
  （venus/avc/h264/hevc/v4l2 均 0）；rootfs1/2 同样没有编码器驱动/固件文件（只有 Wi-Fi/音频等）。
  → 编码器不归 Linux 管，完全由 RTOS 侧 postboot2 控制。
- APU (`34_apu_boot`/`35_apu_inst`)、postboot3/4（空壳）、postboot1/2 均未见独立编码器固件 blob；
  postboot2 代码区约 0..0x350000，0x350000 之后是 rodata（字符串/表），0x3A0000 之后为 0/0xFF 填充。
  → 没有可改的编码器微码/固件镜像；编码器配置只走 postboot2 的 VCL/AVFW/Stc 参数链。
- postboot2 里少数 MMIO 块（`0x7c060000/0x7c070000` 的 `+0x7a` 位操作、`0x7c156000`、
  `0x7c064000/0x7c074000`、`0x7c015000` 等）是外设/传感器类寄存器，不是编码器配置入口。
- 外部硬件资料：Panasonic GH5 开发访谈（Imaging Resource 2017-03）—— Venus Engine 工程师称
  动态视频内部用 10-bit 4:2:2 处理、4K Photo 用 4:2:0；G95 的 HDMI 也能输出 4:2:2 10-bit。
  → 芯片/引擎层面的 ISP 具备 10-bit 4:2:2 通路；G95 缺的是**把内录编码器按 10-bit/422 配置的
  固件参数**，而固件里这组配置只有 High/Main/Baseline（§15）。
- 硬件层结论：静态能看到的固件里**没有编码器 10-bit/4:2:2 的配置字段**；再往前只能做寄存器级
  黑盒实验（没有静态依据，风险高，按规则 14 不做）。


## 17. 芯片/硬件层第二轮：Venus 编码栈与硬件寄存器（2026-12-19 继续）

- **确认真实软件栈**：postboot2 里带有编译路径字符串
  `...\MovieSoft\Mid\Codec\venus\avfw\av_fw_plugin\pl_aso\csrc\CAvpiAsoAudioSource.cpp`
  与 `...\pl_vso\csrc\CAvpiVsoVideoSource.cpp` → G95 的录像编码栈就是松下 **Venus 引擎的
  MovieSoft/Codec/venus/avfw（AV Framework）插件架构**；VCL 接口类 `StcCodecIfEncMovVcl`
  （`VCL_Open/VCL_Write/VCL_CtrlRP/VCL_CtrlWP/VCL_Close`，字符串 0x04FB53C4..0x04FB57E8）
  与 `AvfwWork/GaiaWork` 工作缓冲（dump 0x04DED0B0）都属于这套栈。
- **VCL 打开/初始化的硬件访问**：`0x04DEBB64` VCL_Open 之前的复位函数 `0x04DEBBB4` 是
  全栈里唯一直接读写的编码器寄存器组：基址 `0x7C342000`（movw/movt），对
  `0x7C342600` 清 bit 0x200/0x1/0x1000、对 `0x7C342640` 清 bit 0x2/0x10；随后
  `0x04D33C24` 把 `0x08506D54` 的 0x130 字节（38 项 × 8 字节回调表，写入者 `0x04D3362C`）
  清空，并以 0x91/0x94/0x96/0xE7..0xF2 等号调公共例程 `0x040B6794`。
  全 postboot2 的 ARM movw/movt 扫描只找到这一处 0x7C34xxxx 引用；没有找到按位深/色度
  写编码器寄存器的代码（编码器参数都是经 VCL_Open 的 0x214 字节结构体传入）。
- **VCL 参数里没有位深/色度字段**：0x04D32A68 构造器与“Std 表”（0x04FA18F0/1A50/1BB0/1D10/
  1E70/1FD0/2130/2290，8×0x160 的时间/速率类小表）只涉及模式/时基/码率/切片参数，未读
  StcParam 的 `+0x88/+0x8C`（ColorDepth/ColorSampling）。
- **结论（硬件层）**：G95 的录像编码由 Venus 引擎软件栈（postboot2）独占控制，Linux/DTB/
  rootfs/APU 里没有编码器驱动或微码；可见固件里编码器只有“复位/中断清位”两处寄存器操作，
  没有任何“10-bit/4:2:2 模式”的硬件编程点。芯片本代（GH5 同代 Venus）在公开访谈里确认
  视频通路支持 10-bit 4:2:2，但 G95 固件没把这条通路接到内录编码器上。再往前只剩无静态
  依据的寄存器盲试——按规则 14 不做。


## 18. GH5 官方固件下载（加密）+ G9 固件解密对照（2026-12-19 继续）

用户要求“下载 GH5 官方固件，从 GH5 固件里找 10-bit 做法”。

### 18.1 GH5 V2.8 固件：能下载，但读不了

- 官方包：`GH5__V28.zip`（67,977,777 B，SHA-256 `2094102b0f059af85e083c6c8b38dd60ae3d19fd6b3125ff85b528eca0e3dcee`），
  解压 `GH5__V28.bin`（68,246,016 B），`lumix_upd.py` 解析：model **MC561**，
  40 个组件，36 个加密（flags=3），外层 CRC 正确。
- 加密是每机型独立的 AES-128-CBC（5 轮），**钥匙不在固件文件里**（GH5 开源研究
  `Abiiscoding/gh5-firmware` README 明确写：key 在芯片内，需要 GH5 实机 RAM dump
  或芯片提取；无公开解密镜像）。本机 G95/G9 两把已知钥匙对 GH5 oracle
  （eep_act_a，明文 SHA `59aa79d1…` 与 G95/G9 相同）都解不出来。
- GH5 的 3 个明文组件（avchd_info、eep_net_a/b）与 G95 的完全同 SHA（通用网络/AVCHD
  数据，无有用内容）。
- 组件清单对比：GH5（和 G9）比 G95 多出 `apu0_*`、`ipu_code/ipu_data`、`rc_code/rc_data`、
  `nr_code/nr_data`、`hm_*`/`hr_*` 等组件；G9 已解密可看：`ipu_code` 近空、`rc_code/nr_code`
  有代码，`hm_*/hr_*` 是人体/人脸检测模型（不是 10-bit 相关）。G95 另有 apu_boot/apu_inst。

### 18.2 改用 G9 明文对照（已全部解密）

- 本机已有 `firmware/extracted/G9___V27.bin`（官方 MC471），用公开 G9 钥匙、
  numpy 版 5 轮 AES 把全部 49 个组件（48 个非空）解出，逐个目录 SHA-256 校验通过；
  明文存到临时目录 `%TEMP%/g9_fw/decoded/`（未进仓库）。解密脚本思路同 `g95_keyscan_fast.py`
  的 `batch_decode`，分块 1 MB。
- **G9 的 program 地址约定**：file offset + `0x060A0000` = 运行地址（由 G9 质量表查找函数
  `0x04250240` 的 literal `0x0674BD70`（=表基址−0x3C，表在 file `0x6ABD70`）验证）；
  与 G95 的“common = link−0x180000”不同，别照搬。

### 18.3 G9 vs G95 逐表对比（初步）

| 项 | G9 | G95 |
|---|---|---|
| 207 行质量表（0x3C/行） | file `0x6ABD70` 起，同结构；O*/P* 行（如 0x27A OEL：fam(1,2)、400M、eng 0x2039/0x203A）与 G95 相同 | link `0x045EE49C`；同左 |
| 0x74 步长编码器/RCP 表 | file `0x5B2844` 起 104 条；4K100M 记录与 G95 **逐字节相同**；无 400M/150M | link `0x04502E10` 起 104 条，同左 |
| “是否 10-bit” 谓词 | `0x04250702`（调 `0x042502FC` 读 +0x14，==2），**program 内 0 调用者**（与 G95 `0x0427EAB2` 相同） | `0x0427EAB2`，0 调用者 |
| 16 位“质量码”成对表 (x,x\|0x8000) | file `0x7C0360..0x7C04xx`：码 0x89/0x8A/0x8C/0x8E/0x8D/0x9F/0xA0/0xA2/0xA3… | 只有小表 file `0x723BD0..`：码 0x00..0x28（对应其 16 个菜单项，**无 10-bit 码**） |
| G9 解锁工具改的点 | 0x68603C4→file 0x7C03C4 等（解锁工具 RAM 地址 − 0x060A0000 = file）；另外 `0x0637E76A` 等代码里 `movs r0,#0x8c` 等质量码检查 | — |

- 推论：G9 的 10-bit 是接在**菜单“质量码”命名空间**上（G9 有一整套含 10-bit 的质量码表/
  检查逻辑），G95 的同一层只剩 16 个菜单项的小码表（0x00..0x28），根本没有 10-bit 码。
  两边共享的 207 行表、0x74 表数据相同；差别在 G95 少了质量码这一层的 10-bit 条目和
  （GH5/G9 才有的）一部分额外组件。下一步可继续沿 G9 的“质量码 → 编码器参数（RCP/GAIA）”
  链路找 G95 是否只缺数据、还是缺整段代码。


## 19. G9 vs G95 对照第二轮：GAIA 编码器 plug-in 与质量码体系（2026-12-19 继续）

- **构建差异**：G9 postboot2 的编译路径是 `V_605R101`/`V_605R100`（`C:/jenkins/workspace/...`），
  G95 是 `V_580R102`（`C:/GCC4_r003/ARM/V_580R102/...`）→ G9 是更新的 MovieSoft 版本。
- **G9 postboot2 独有（G95 全解码组件里 0 次，大小写敏感）**：
  - `Video Encode GAIA Plug-in`、`Video Decode GAIA Plug-in`（plug-in 名表比 G95 多这两个）；
  - 23 条 `GAIACTRL` 消息/日志：`ID_DTQ_GAIACTRL_ENC_VLC/USC/GME/NVE/TMP/REQ/STR/PRESET/STE_REQ/NVE_REQ/VLC_RSLT/STE_RSLT`、
    `ID_DTQ_GAIACTRL_DEC_*`、`ID_MPF_GAIACTRL_*`、`ID_MPF_GAIAIF_REQ/STATE`、
    `[GAIA] ERR! EncError(%d)`、`Video Encode/Decode GAIA Plug-in`；
  - 广播/专业 class 字符串：`AVC-LongG(4:2:2)`、`AVC-LongG(4:2:0)`、`AVC-Intra 2K/4K/LT`、`ProRes`、
    `[class4:2:2]`、`[class4:4:4]`、`[4444]`、`[422HQ]`、`[400Mbps]/[200Mbps]/[150Mbps]` 等；
  - G95 postboot2 里 `GAIA` 大写 0 次（只有 VCL dump 里的 `GaiaWork` 字符串，`Gaia` 1 次）。
  → G9 的 RTOS 里多出整套 **GAIA 编码器控制 plug-in（含 4:2:2/4:4:4 类别）**；G95 的 postboot2
  是裁过的旧版本（只有通用 `Video Encode Plug-in` + VCL/Stc 骨架）。
- **G9 的“质量码”体系**（菜单选档用）：
  - 16 位成对表在 G9 program file `0x7C0360..0x7C04xx`（码 `0x89/0x8A/0x8C/0x8E/0x8D/0x9F/0xA0/0xA2/0xA3`…；
    解锁工具改的 0x8C→0x8B 就在这里，RAM 地址 = file + 0x060A0000）；
  - 按质量码查的 0x28 步长“质量定义表”：查找函数 G9 `0x063E6A68`（RAM 基址 `0x081C0CA4`，
    哨兵 0x80CB，file 里 0x80CB 出现在 0x7C086C/0x7C087C 等）；字段如 +0x04 标志、+0x08/+0x0C 类别；
  - 菜单列举函数 G9 `0x0637E740`（调 `0x0649A212(code)` 判可用性、`0x063A3976` 加入列表，
    码 0x89/0x8C/0x8A/0x8E/0x8D/0x9F/0xA0/0xA2/0xA3…）；类别分类器 `0x064B1238`。
  - G95 program 的对应成对表 file `0x723BD0..0x723C30` 只有小码 `0x00..0x28`（对应 16 个菜单档）；
    G95 全 program 里没有 0x80CB 哨兵表。
- **结论（第二轮）**：G9 比 G95 多的是**两层**：①选档层：带 10-bit 码的质量码/质量定义表（G9 独有）；
  ②编码器控制层：GAIA plug-in + GAIACTRL（G9 独有，含 4:2:2/4:4:4 类别）。G95 保留的只是两边共享的
  207 行表 / 0x74 表 / VCL/Stc 骨架。10-bit 4:2:2 在 G95 上缺的是整套链路，不是单个开关。


### 19.1 GAIA plug-in 注册/调用链逐项对照（2026-12-19 继续）

- **类 ID 枚举**（ARM 扫 `movw r0,#lo; movt r0,#0x103; bx lr`）：
  - G95 postboot2：10 个 plug-in 类 ID — `0x1030001,2,3,4,5,6,0xc,0xd,0xe,0xf`；
  - G9 postboot2：同样 10 个 + **`0x1030010`**（`Video Encode GAIA Plug-in`，id getter `0x071A6000`、
    name getter `0x071A600C`）与 **`0x1030011`**（`Video Decode GAIA Plug-in`，id getter `0x071976D0`、
    name getter `0x071976DC`）。
- **按格式选 plug-in ID 的表**（两边逐字节相同）：
  - G95 file `0x36ADD0`（decode 表：`0x1030003`×6、**`0x1030011`**、`0x1030003`、`0x1030003`）与
    file `0x36AE10`（encode 表：`0x1030001`×6、**`0x1030010`**、`0x1030001`、`0x1030001`）；
    G9 对应 file `0x3FDD30` / `0x3FDD70`，内容一致。
  - 选择函数：G95 `0x04D48878`（decode，默认 0x1030003）/`0x04D4A5E8`（encode，默认 0x1030001），
    `sub r3,r0,#1; cmp #8; ldr table[r3]` → **索引 7 返回 0x1030011 / 0x1030010**；
    调用者 `0x04D3068C`（decode）/`0x04D31058`（encode）拿它调 plug-in 管理器 `0x04D44158`。
  - G95 的 plug-in 类只有 plain 版（0x1030001 encode / 0x1030003 decode），其 vtable 与 G9 plain 版
    逐槽同构（例：G9 plain encode 槽 7 = `0x070AEC18` ↔ G95 = `0x04C97808`，代码逻辑一致；
    槽 12 = `0x070AD5E0` ↔ `0x04C96180` 一致）。
- **G9 GAIA 版与 plain 版的差异**（vtable 对照）：GAIA encode 槽 7 = `0x0721BC94`（直接返回 0）、
  槽 12 = `0x071A6018`；GAIA decode 槽 7 = `0x0719A3A8` 等 → GAIA 版是另一组实现（子类覆盖若干槽）。
- **GAIACTRL 日志/消息层**：G9 有 23 条 `ID_DTQ_GAIACTRL_*`/`ID_MPF_GAIACTRL_*`/`GAIAIF_*` 字符串
  （file 0x3EFDC0..0x3F02xx，引用点如 0x0706AAxx 一长串 `blx 0x631045C` 日志调用）；G95 postboot2
  全部 `ID_*` 字符串 0 条、`GAIACTRL` 0 条、`GAIA` 大写 0 条。
- **结论**：G95 是**整段 GAIA plug-in（encode+decode 两个类 + GAIACTRL 消息/日志层）被裁掉**，
  不是“同一路径指到别的编码器”：选择表仍把索引 7 指向 0x1030010/0x1030011，但 G95 没有任何
  返回这两个 ID 的类（也无 GAIA 名字/日志）→ 这个格子指到不存在的 plug-in。G95 的 postboot2 是
  “共享骨架（VCL/Stc/plug-in 管理器/ID 表全同）+ 裁掉 GAIA plug-in 与其日志层”的版本。

---

## 20. 换模型二次复核（2026-12-20）：主程序里的编码器寄存器驱动 + G9 对照；HDMI 更正

> 起因：用户问“需求1（4K 10-bit 4:2:2）还有别的办法吗”，换模型复核。
> 本节全部离线、只读；没有构建、没有写卡、没有实机。

```
prior-art:
  library:      g9-ram-unlocker（research/map/prior-art-g9-ram-unlocker.md）+ gh5s-yipeng
  file/func:    G9 解密明文 %TEMP%/g9_fw/decoded/（program.bin / postboot2.bin，只读对照）；
                G9 工具的“换质量码”机制（payload/script_runner.c:325–420）
  what:         前人只在 G9 原生 10-bit 档位之间换码；本节不换码，而是比较 G9/G95
                主程序里直接写编码器寄存器的底层驱动（前人项目没碰这一层）
  g95_counter:  program 的编码器寄存器块基址 0x7C342000（G9 为 0x7C30A000）
  same:         两边驱动同源：同一张寄存器顺序表、同一组命令包装、同一套位域打包
  differ:       寄存器块基址、参数结构布局、G9 多一个命令实现和若干真实现（G95 为空操作）
  verify:       g95_10bit_recheck_probe.py（常量/movw-movt/xref/string 扫描）、
                g95_func_disasm.py、g95_codec_driver_diff.py、g95_codec_fn_diff.py（见 §20.8）
```

### 20.1 更正：G95 的 HDMI 输出是 4:2:2 **8-bit**，不是 10-bit

- 官方规格（Panasonic DC-G95 规格页 / 新闻稿，经网络检索核对）：HDMI 输出 `4:2:2 8bit`，
  机内 `4:2:0 8bit`。§16 里“G95 的 HDMI 也能输出 4:2:2 10-bit”一句**撤回**；2026-12-20
  之前给用户的“接外录机能录到 10-bit”说法**作废**（外录只能得到 8-bit 4:2:2）。
- 旧依据复核：“共享 UI 有 `4K/60p Bit Mode → 4:2:2 10bit / 4:2:0 8bit` 文案”**不能复现**：
  对 `firmware/decoded/` 全部 29 个组件做 ASCII 搜索，`4:2:2 10bit`、`4:2:0 8bit`、`Bit Mode`、
  `BitMode` 均 **0 命中**；`10bit` 只在 `09_postboot5.bin` 的菜单 XML 模板里（8 行，
  `menu_item_id_v_quality_mp4ed_*_10bit`，即 §2.1 已记录的共享菜单项 ID）。

### 20.2 新发现：编码器寄存器驱动在 **program**（之前只扫了 postboot2）

- §17 的“全栈唯一直接读写编码器寄存器的地方 = postboot2 复位函数 0x04DEBBB4”只在 postboot2 内成立。
  **program 里有一整套直接写编码器寄存器的驱动**（Thumb-2，字面量池）：
  - 基址 `0x7C342000` 在 program 里出现 5 次：link `0x04266914`、`0x04266D64`、`0x042671A0`、
    `0x0426764C`、`0x044D8DAC`；
  - `0x7C342000..0x7C342FFF` 共 101 处引用 / 90 个不同值；其中 **78 项寄存器顺序表**
    在 link `0x044D8DAC..0x044D8EE0`（+0x000/040/080/0C0/100/140/230…25C/300…31C/098/340…35C/
    0D8/380…39C/118/3C0…3DC/158/440…464/118/400…424/158/290…2A4）；
  - 命令包装表 link `0x04264D3C..0x04264E18`（`push {r4,lr}; bl <实现>; movw r0,#0x708; pop`）。
- G9 完全同源：基址 `0x7C30A000`（G9 RAM 地址 = file + 0x060A0000），寄存器顺序表
  `0x065AE088..0x065AE1BC`（78 项，**顺序逐项相同**），命令包装表 `0x062C443C..0x062C44D2`，
  后面紧跟命令分发器 `0x062C44D4`（`cmp r0,#0x1000; cmp r0,#0xa2; …; lsls r3,r0,#2; add r3,pc;
  ldr r3,[r3,#4]; add pc,r3` 跳转表）。
- **结论：G95 与 G9 的编码器硬件寄存器块是同一布局（整体差 +0x8000），由同源的主程序驱动编程。**
  这是此前各轮没有看到的一层。

### 20.3 “G9 多碰的寄存器”逐项核对

初扫 G9 比 G95 多出 `+0x548 / +0x60C / +0xB20 / +0xB28 / +0xB30 / +0xBAC`，逐个反汇编后：

| G9 偏移 | G9 使用处（RAM 地址） | 核对结果 |
|---|---|---|
| `+0x60C`、`+0xBAC` | 函数 `0x064AAEFC`（0x064AAFAC/0x064AAFB0） | 与 G95 函数 link `0x044A563C`（用 `+0x608`、`+0xB80`）是**同一段逻辑**（mode 0/1/2 分支、`|=0x100`/`&=~0x100`、写 0xF80）→ 同功能寄存器换了位置，不是新开关 |
| `+0x60C` | `0x06198F12` | G95 对应 `0x040F88EE` 用 `+0x608` → 同上 |
| `+0x548` | 写：`0x062CE4D4`（命令 2 实现末尾，`[sp,#4] | 4`）；读：`0x062CE60C`、`0x062CEB7C` | **G95 没有任何对应物**（全 program/postboot2 0 次）→ 真正的 G9 独有寄存器 |
| `+0xB28` | `0x0649FC52/0x0649FC60` | G95 对应函数（link `0x04485942/50` 用 `+0xB08`）里没有这一处 → 未进一步定性 |
| `+0xB30` | `0x064AA09A` | G95 对应（link `0x0449FE2A` 只用 `+0xB10`）没有 → 未定性 |
| `+0xB20`、`+0x1170` | 无 ldr 引用（表数据） | 噪声/数据，未定性 |
| API 6/7（G95 link `0x04266C60/0x04266CBA` ↔ G9 `0x062CE6D6/0x062CE72E`） | — | 同一对函数里 G95 读 `+0x220`，G9 读 `+0x200` |

### 20.4 命令包装表对照

- G95：link `0x04264D3C..0x04264E18` 共 **28 项**，其中 **10 项是空操作**（只回 `0x708`）：
  `0x04264D54..D6C` 5 项、`0x04264DD2..DEA` 5 项。
- G9：`0x062C443C..0x062C44D2` 共 **17 项，0 项空操作**；另有 **1 个 G95 没有的实现**
  `0x062CE7FC`（包装 `0x062C449C`）：按参数 `+4` 的类型 0..6，经指针表 `0x065AE0D0`
  （即顺序表第 18 项起 → 寄存器 `+0x300..+0x458`）逐项写入，并对 `+0x11C/+0x15C` 做
  `bic #1; orr #0x10`、`+0x440` bit4、`+0x418/+0x458` 写 `+0x20`。**推断**为按类型的码率/QP 类参数，
  不是位深/色度字段。
- 两表排列顺序不同，且靠跳转表按命令号分发；哪些命令号在 G95 是空操作、G95 的 MovieSoft
  会不会发这些命令，**未做**。

### 20.5 命令 1（参数函数）逐行对照：G95 link `0x04266740` ↔ G9 `0x062CE1EC`

两边写同一组寄存器：`+0x208/20C/210/220/224/230/234/250/260/290/2B0..2C4(条件)/200`。差异在“源字段”：

| 目标位域 | G95 来源 | G9 来源 |
|---|---|---|
| `+0x200` bits 8–9 | `param+0x0C` 低 2 位 | `param+0x04` |
| `+0x200` bits 10–11 | `param+0x0C` 低 2 位（**与上一行同源**） | `param+0x08`（**独立来源**） |
| `+0x200` bit 5 | “写了 0x2B0 块”标志 | 同 |
| `+0x210` bits 0–3 | `param+0x1C` 低半字节 | `param+0x14` 低半字节 |
| `+0x210` bit 13 | `param+0x18` bit0 | `param+0x14` bit0（与上一行同源） |
| `+0x210` bit 14 | `param+0x14` bit0 | `param+0x0C` bit0 |
| `+0x210` bits 4–5 / 6–7 / 8–10 / 15 | 01 / 0 / 0 / 0 | 同 |
| `+0x224` bits 4–7 | `param+0x1E` 低半字节 | `(param+0x20)>>28` |
| `+0x234` | `(param+0x20 & 0xF)<<4` | `((param+0x24)>>28)<<4` |
| `+0x290` bits 0–12 / bit14 / bit13 | `param+0x22` 半字 / `param+8` bit0 / 1 | `param+0x16` 半字 / `param+0` bit0 / 1 |
| G95 独有 | 入口处 `(param+0x1E & 0xF) < 5` 时调 link `0x04332F9E`（r0=7，r1=0 或 0xC00）；若干日志调用 | — |

- 评估：`+0x200` 的两个 2 位域在 G9 是两个独立来源、在 G95 被并成一个来源 —— 与
  “G9 能让输入/输出格式取不同值、G95 只有一种取值”相符，但**位域含义没有文档**，
  G9 录 10-bit 时这两个域写什么值**未查到**（数值来自 postboot2 的 MovieSoft/GAIA 层，未追）。
- 另查：G95、G9 的 postboot2 里都**没有**同一函数内把 StcParam 的
  `+0x88/+0x8C/+0x90/+0x94`（ColorDepth/ColorSampling/InputColorDepth/InputColorSampling）
  四个字段一起读出来的代码（ARM `ldr [rX,#imm]` 扫描：G95 3 处、G9 6 处，无成组）→
  **G9 的 10-bit 也不走 plain VCL 的这四个字段**，与 §12 的“无赋值路径”一致。
- 字符串：G9 postboot2 同样没有 `10bit`/`8bit`；`4:2:2` 只出现在 GAIA/广播类名字里。

### 20.6 postboot2 侧外设常量对照（ARM movw/movt + 4 字节对齐字面量，范围 0x7C00_0000–0x7D00_0000）

| | G95 postboot2 | G9 postboot2 |
|---|---|---|
| movw/movt 命中 | 234 | 489 |
| 0x7C06/0x7C07 块 | `0x7C060000`×84、`0x7C070000`×81、`…64000/74000`×4 | 同四个值 ×7 / ×7 / ×4 / ×4 |
| 0x7C156 块 | 18 个不同值（52 次） | 同样 18 个不同值（52 次） |
| 0x7C015000 | ×8 | — |
| 0x7C34 块 | `0x7C342000`×1（复位函数） | — |
| **0x7C0A 块** | **0** | **178 个不同值 / 421 次**（`0x7C0A2000`×75、`0x7C0A4000`×62、`0x7C0A8800..8A14` 密集、`0x7C0A9600..9FEC` 等距表…） |
| 其它 | — | `0x7C30A000`×1、`0x7C0B0000`×1 |

- G9 的 0x7C0A 块是寄存器还是共享内存**未证**；从“G95 在 0x7C06/0x7C07 用得很多、G9 在同一软件里
  改用 0x7C0A2000/0x7C0A4000”看，更像**同一外设换了地址**，不能据此说 G9 多一块硬件。

### 20.7 评估（本节结论）

1. **硬件层面比上一轮乐观一点**：编码器寄存器块和它的底层驱动在 G95/G9 同源同布局，
   G95 不是“没有编码器驱动”，此前“只有复位一处寄存器操作”的说法要修正为“postboot2 内只有复位，
   真正的寄存器编程在 program”。
2. **但仍然没有可改的“10-bit 开关”**：位域含义未知、G9 录 10-bit 时写的数值未追到、G9 多出的
   控制层（GAIA plug-in，约 `0x071976D0..0x0721BC94` 一带，量级 100 KB 以上代码 + 23 个 G95 没有的
   RTOS 消息对象）不在 G95 里。整层搬运 = 需要刷新底座的大工程；只在现有驱动里“照 G9 的数值填”
   则先要拿到数值，并且还依赖前面的图像通路按 10-bit 4:2:2 送帧（未证）。
3. **不盲试**：在没拿到 G9 的具体数值和帧格式模型前，往这些位域里试值 = 拿相机发现硬件行为，
   违反规则 14。若将来静态模型齐了，也必须用户明确同意才做单变量实测。
4. 现实选项不变：机内 10-bit 4:2:2 目前**没有有依据的可构建方案**；HDMI 外录也不是 10-bit（§20.1）。

### 20.8 方法与复现（新工具，均在 `g95-tools/`，只读）

- `g95_10bit_recheck_probe.py`：`strings`（固定模式串上下文）/ `mmio`（字面量 + ARM A32 与 Thumb-2
  movw/movt 常量直方图，按 64 KB 块）/ `xrefs`（`ldr rX,[pc,#imm]` 引用者）/ `tags`（XML item 列表）。
- `g95_func_disasm.py`：按 BL 目标定函数起点反汇编，`--skip` 跳字面量池，`--to` 线性扫到指定地址。
- `g95_codec_driver_diff.py`：整镜像向量化扫 BL 目标 → 区域内函数清单与配对（`--list`）。
- `g95_codec_fn_diff.py`：两个镜像里同一函数的归一化逐行 diff（寄存器→`R+off`，分支→相对位移）。

```bash
python g95-tools/g95_10bit_recheck_probe.py mmio firmware/decoded/06_postboot2.bin --kinds movA
python g95-tools/g95_10bit_recheck_probe.py mmio "$TEMP/g9_fw/decoded/postboot2.bin" --kinds movA
python g95-tools/g95_10bit_recheck_probe.py xrefs firmware/decoded/03_program.bin --base 0x04000000 0x04266914 0x04266D54
python g95-tools/g95_func_disasm.py firmware/decoded/03_program.bin 0x04000000 --at 0x04266518 --start 0x042664F4 --to 0x04266918
python g95-tools/g95_codec_fn_diff.py firmware/decoded/03_program.bin 0x04000000 0x04266740 0x0426691C \
    "$TEMP/g9_fw/decoded/program.bin" 0x060A0000 0x062CE1EC 0x062CE3D8
python g95-tools/g95_codec_driver_diff.py firmware/decoded/03_program.bin 0x04000000 0x04266400 0x04267800 \
    "$TEMP/g9_fw/decoded/program.bin" 0x060A0000 0x062CDD00 0x062CF300 --list
```

- G9 明文仍在 `%TEMP%/g9_fw/decoded/`（临时目录，未进仓库；来源见 §18.2）。

---

## 21. 终审离线实证（2026-12-20）：硅片代数差异、双编码核硬件分工与 §20 误判纠正

> 起因：用户要求核查“4K 10-bit 4:2:2 是不是真的没法推进了、还有没有遗漏办法”。
> 本节全部离线只读，基于 G95 已解密组件与本地 G9 V2.7 明文（`%TEMP%/g9_fw/decoded/`）；无构建、无写卡、无实机。

```
prior-art:
  library:      g9-ram-unlocker + gh5s-yipeng + luminol-s5（hardware-and-fw.md / s5netd.c:608）
  file/func:    G9 dtb.bin / postboot2.bin（base 0x07020000）/ program.bin（base 0x060A0000）；
                G95 30_dtb.bin / 06_postboot2.bin（base 0x04C30000）/ 03_program.bin（link 0x04000000）
  what:         核实 G95 与 G9 的芯片代数（pvc02v vs pvc03v）、普通编码核 0x1030001 与 GAIA 编码核
                0x1030010 各自驱动的真实 MMIO 硬件块，以及 §20 的 0x7C342000/0x7C30A000 真实身份
  g95_counter:  0x7C064000/0x7C074000（普通双通道 H.264 编码核）、0x7C342000（MPEG-TS 封包器）、
                0x04C820C0 → 0x04236A52（普通核 4 档 8-bit 4:2:0 profile 开关）
  same:         两机共有普通编码核 0x1030001（0x7C064000/0x7C074000）与 MPEG-TS 封包器（0x7C342/0x7C30A）
  differ:       G95 为 pvc02v，全 29 组件 0 次引用 0x7C0Axxxx、无 GAIA Plug-in、无 rc_code/rc_data；
                G9 为 pvc03v（MN2WS0310），额外具备 0x7C0A0000..0x7C0A9FEC GAIA 硬件引擎（413 次 movt）
  verify:       双镜像 ARM/Thumb 反汇编 + 全 29 组件字节/指令扫描（见 §21.5）
```

### 21.1 硅片代数不同（DTB 实证）

- **G95**（`firmware/decoded/30_dtb.bin`）：`panasonic,pvc02v-brb`
- **G9**（`%TEMP%/g9_fw/decoded/dtb.bin`）：`panasonic,pvc03v`（同 GH5 / GH5S / S5 的 Venus Engine 10，`MN2WS0310`，见 `third_party/repos/luminol/linux/s5netd.c:608`）
- 此前“G95 与 G9/GH5S 属同代 Venus 硬件、仅固件隐藏开关”的隐含前提**不成立**。

### 21.2 两套完全独立的视频编码核：普通核 `0x1030001` vs GAIA 核 `0x1030010`

- `VCL_Open` 参数转储（G95 `0x04DED1E8` / G9 `0x072116A4`）与编码插件选择表（G95 `0x04D4A5E8` → `0x04F9AE10`；G9 `0x0717C8A0` → `0x073FDD70`）实证：
  - **`[vcl_param + 0x174] != 7`** → **`0x1030001`（`Video Encode Plug-in`）**：分配 `AvfwWork + DummyFrameWork + CABACBinWork + ShadowWork`；
  - **`[vcl_param + 0x174] == 7`** → **`0x1030010`（`Video Encode GAIA Plug-in`）**：分配 `AvfwWork + GaiaWork + EncStreamBuff + NonVclBuff`（在 `0x0730A340` 中由 `[stc_param + 0x124] != 0` 触发返回 `7`，为 `0` 返回 `1`）。
- 两机 `postboot2` 全量 `0x7Cxx0000` ARM `movt` 分布对照：
  - **G95**（`pvc02v`）：`0x7C06`×88、`0x7C07`×85、`0x7C15`×52、`0x7C01`×8、`0x7C34`×1；**`0x7C0A` = 0**（扫全部 29 个解密组件：ARM `movt`=0、Thumb-2 `movt`=0、`03_program.bin` 仅 7 处巧合撞码的 Thumb-2 `ldrb` 指令）。
  - **G9**（`pvc03v`）：**`0x7C0A`×413（170 个独立寄存器 `0x7C0A0000..0x7C0A9FEC`）**、`0x7C15`×52、`0x7C06`×11、`0x7C07`×11、`0x7C30`×1、`0x7C0B`×1。
- **推翻 §20.6 的“同外设换基址猜测”**：G9 中 **`0x7C06`/`0x7C07` 与 `0x7C0A` 同时存在**，并非换地址；`0x7C0A` 是 `pvc03v` 新增的整块 GAIA 10-bit 4:2:2 / ALL-I / H.265 硬件编码核心（同时 G9 独有 `rc_code.bin` / `rc_data.bin` / `nr_code.bin` / `apu0_code_*.bin` 分区）。

### 21.3 普通核 `0x1030001`（`0x7C064000`/`0x7C074000`）硬性锁死在 8-bit 4:2:0（连 8-bit 4:2:2 都不支持）

- 在 **G95**（`0x04C820C0..0x04C82124` → `blx 0x040B6A52` [link `0x04236A52`]）与 **G9**（`0x07083620..0x07083684` → `blx 0x062AB48E`）中，普通 H.264 编码核的 profile 开关完全一致，仅支持 **4 档（2-bit 硬件位域）**：
  - `0x42`（66, Baseline, 8-bit 4:2:0）
  - `0x4D`（77, Main, 8-bit 4:2:0）
  - `0x64`（100, High, 8-bit 4:2:0）
  - `0x80`（128, Stereo High / 3D MVC, 8-bit 4:2:0）
- 随后 `0x04236A52`（G95）/ `0x062AB48E`（G9）直接把 2-bit 值写入双通道寄存器 **`0x7C064000`**（ch0）与 **`0x7C074000`**（ch1）的 `bits 13..14`（`bic #0x6000; orr r1, lsl #13`）。
- 全 `postboot2` 中所有 H.264 profile 开关（G95 `0x04C820F4`/`0x04F035A8`/`0x04F03D58`；G9 `0x07083654`/`0x0733FEC4`/`0x07340674`）均无 `0x6E`（High10）、`0x7A`（High422）、`0xF4`（High444）。
- **结论**：即便在原生 10-bit 的 G9 身上，G95 所拥有的这块 `0x7C06/0x7C07` 普通编码核也只服务于 8-bit 4:2:0；不存在“在老编码核里藏着 10-bit 或 4:2:2 开关”的可能。

### 21.4 纠正 §20 误判：`0x7C342000`（G95）/ `0x7C30A000`（G9）是 MPEG-TS 封包器，不是 H.264 编码器

- §20 曾将 `program` 内的 `0x7C342000`（G95 `0x04266740`）/ `0x7C30A000`（G9 `0x062CE1EC`）误判为“同源编码器寄存器驱动”，并推测 `+0x200` 的两个 2-bit 位域可能与 10-bit 有关。
- 本轮定位到 `postboot2` 中调用 `cmd1` 的**唯一调用者**：G95 **`0x04F6BD20`**（所属函数 `0x04F6B7FC`，虚表 `0x04FA8978`）与 G9 **`0x073A6CB8`**（所属函数 `0x073A67CC`，虚表 `0x0740E4B8`）：
  1. 两者均按 **`0xB8 = 184` 字节**（MPEG-TS 有效载荷长度，常数 `0xB21642C9 >> 7 = 1/184`）对齐数据长度；
  2. 虚表 `0x04FA8978` 紧后（`0x04FA8984`）即为标准 **MPEG-2 TS CRC-32 多项式查表**（`0x04C11DB7`, `0x09823B6E`, `0x0D4326D9`, ...）；
  3. 两机在 `cmd1` 前的 5 路 switch（G95 `0x04F6BC30..0x04F6BCD8`；G9 `0x073A6BC8..0x073A6C70`）传入的格式参数与包头字节数**完全一致**：`(0,0)/0B`、`(1,0)/4B`（M2TS/AVCHD）、`(2,0)/8B`、`(2,1)/8B`、`(2,2)/8B`。
- **结论**：`0x7C342000` / `0x7C30A000` 是 **MPEG-TS / AVCHD 流封包硬件**，与 H.264 视频编码及位深/色度无关；§20 留下的“继续追 G9 `+0x200` 寄存器 10-bit 数值”路线**正式作废**。

### 21.5 最终结案结论（4K 10-bit 4:2:2 硬件边界）

1. **物理硬件边界已查清**：G95（`pvc02v`）只有双通道 8-bit 4:2:0 普通编码核（`0x7C06/0x7C07`），不具备 `pvc03v`（G9/GH5/GH5S/S5）用于 10-bit 4:2:2 / ALL-I 的 GAIA 硬件编码引擎（`0x7C0A` + `GAIA Plug-in` + `rc_code/rc_data`）；且 G95 HDMI 也为 8-bit 4:2:2（§20.1）。
2. **绕开编码器的 RAW 录像也不成立**：4K 24p 10-bit 未压缩 RAW 需约 `249 MB/s`，远超 G95 单槽 UHS-I SD 卡（~70–85 MB/s）；GH5S Yi Peng 的 75 MB/s 压缩 RAW 同样依赖 GAIA 10-bit ALL-I 硬件编码器。
3. **正式结论**：**G95 机内 4K 10-bit 4:2:2 属于芯片级硬件不可行（且连机内 8-bit 4:2:2 在普通编码核 `0x7C06/0x7C07` 上亦无硬件 profile 支持）**。本课题静态/硬件层面至此**正式结案**，不再投入额外时间。

