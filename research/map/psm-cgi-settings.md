# psm（Linux 侧）设置词汇表与 CGI 接口（2026-12-08）

> 目的：搞清“视频模式/设置 ID”在 Linux 侧的定义，判断隐藏模式（C4K、MOV、
> 120p、LPCM）到底是“没做”还是“做了但没在菜单里露出”。
> 结论：**psm 的设置词汇表里存在全部 77 种视频质量名，G95 的菜单 XML 只用了
> 16 种。** 菜单是数据驱动的（XML item + setsetting），所以隐藏模式是
> “有词汇、无菜单项”。

## 1. psm 基本信息

| 项 | 值 |
|---|---|
| 文件 | `archive/experiments/rootfs2_extract/psm` |
| 类型 | ELF32、小端、ARM（`e_machine=0x28`）、`ET_EXEC` |
| 大小 | 409,220 B |
| 入口 | `0x12C44` |
| 段 | ph3：file 0x0 → VA 0x10000（0x60E84）；ph4：file 0x61000 → VA 0x81000（0x232C） |
| 字符串地址换算 | ph3: `VA = file + 0x10000`；ph4: `VA = file + 0x20000` |

psm 负责菜单/设置的网络接口（`cam.cgi`）与 `NET_DATA_SETTING_TYPE_*`
字符串表；不是 RTOS 侧。

## 2. 菜单 XML 是数据驱动的

`/etc/menuxml/<MODEL>_allmenu.xml`，psm 内置的模型列表：

```
SEMIPRO, WEARABLE, CONVENTIONAL, DC2901, DC2910, MC381,
DC25, DC1802, DC9801, MC282, DC2801
```

G95 用 `MC381_allmenu.xml`。每个菜单项形如：

```xml
<item id="menu_item_id_v_quality_mp4_30p_100mbps_4k"
      title_id="title_v_quality_mp4_30p_100mbps_4k_c"
      cmd_mode="setsetting" cmd_type="videoquality"
      cmd_value="mp4_30p_100mbps_4k" />
```

- 全 XML 共 **336** 个 `cmd_mode="setsetting"` 项。
- `cmd_type` 共 26 种（drivemode 35、exposure 31、iso 27、videoquality 16、…）。
- `cmd_type="videoquality"` 只有 **16** 项（AVCHD 7 + MP4 9）。
- 没有任何 LUT / V-Log / HLG / MOV 菜单项。

**含义**：要加一个菜单项，不需要改代码，只要改 XML；psm 会把
`setsetting type=… value=…` 发给下层。

## 3. psm 的设置描述表（file 0x44C00 / VA 0x54C00）

12 字节一项：`{name_ptr, values_ptr, count}`，共 15 项：

| # | name | 值个数 |
|---|---|---|
| 0 | `videoquality` | 77 |
| 1 | `aspect_pictsize` | 16 |
| 2 | `recmode_pictsize` | 24 |
| 3 | `whitebalance` | 31 |
| 4 | `selftimer` | 6 |
| 5 | `hispeedrec` | 77 |
| 6 | `intervalshot` | 9 |
| 7 | `deskew` | 3 |
| 8 | `correctcamshake` | 3 |
| 9 | `blcompensation` | 3 |
| 10 | `colornightrec` | 3 |
| 11 | `windreduction` | 3 |
| 12 | `ia` | 3 |
| 13 | `media` | 5 |
| 14 | （空名） | 3 |

值数组是**字符串指针数组**。`videoquality` 的 77 个值按顺序如下
（索引 = 数组下标，很可能就是发给 RTOS 的枚举值）：

| idx | 名称 | idx | 名称 |
|---|---|---|---|
| 0 | `avchd_60p` | 39 | `mov_50p2160` |
| 1 | `avchd_ph` | 40 | `mov_29.97p2160` |
| 2 | `avchd_ha` | 41 | `mov_25p2160` |
| 3 | `avchd_hg` | 42 | `mov_23.98p2160` |
| 4 | `avchd_he` | 43 | `mov_59.94p1080_200mbps` |
| 5 | `mp4_iframe` | 44 | `mov_50p1080_200mbps` |
| 6 | `avchd_3d` | 45 | `mov_59.94p1080_150mbps` |
| 7 | `avchd_sbs` | 46 | `mov_50p1080_150mbps` |
| 8 | `mp4_60p1080` | 47 | `mov_59.94p1080_50mbps` |
| 9 | `mp4_30p1080` | 48 | `mov_50p1080_50mbps` |
| 10 | `mp4_60p720` | 49 | `mov_29.97p1080` |
| 11 | `mp4_30p720` | 50 | `mov_25p1080` |
| 12 | `mp4_30p360` | 51 | `mov_23.98p1080` |
| 13 | `mp4_30p848x480` | 52 | `mov_59.94i1080` |
| 14 | （空） | 53 | `mov_50i1080` |
| 15 | （空） | 54 | `mp4_24p4096x2160_lpcm` |
| 16 | `avchd_50p` | 55 | `mp4_59.94p2160_lpcm` |
| 17 | `mp4_50p1080` | 56 | `mp4_50p2160_lpcm` |
| 18 | `mp4_25p1080` | 57 | `mp4_29.97p2160_lpcm` |
| 19 | `mp4_50p720` | 58 | `mp4_25p2160_lpcm` |
| 20 | `mp4_25p720` | 59 | `mp4_23.98p2160_lpcm` |
| 21 | `mp4_25p360` | 60 | `mp4_59.94p1080_200mbps_lpcm` |
| 22 | `mp4_25p848x480` | 61 | `mp4_50p1080_200mbps_lpcm` |
| 23 | `mp4_30p2160` | 62 | `mp4_59.94p1080_150mbps_lpcm` |
| 24 | `mp4_15p2160` | 63 | `mp4_50p1080_150mbps_lpcm` |
| 25 | `mp4_25p2160` | 64 | `mp4_59.94p1080_50mbps_lpcm` |
| 26 | `mp4_13p2160` | 65 | `mp4_50p1080_50mbps_lpcm` |
| 27 | `60fps1080` | 66 | `mp4_29.97p1080_lpcm` |
| 28 | `120fps720` | 67 | `mp4_25p1080_lpcm` |
| 29 | `240fps360` | 68 | `mp4_23.98p1080_lpcm` |
| 30 | `240fps848x480` | 69 | `mp4_59.94i1080_lpcm` |
| 31 | （空） | 70 | `mp4_50i1080_lpcm` |
| 32 | `50fps1080` | 71 | `mp4_59.94p2160` |
| 33 | `100fps720` | 72 | `mp4_50p2160` |
| 34 | `200fps360` | 73 | `mp4_29.97p2160` |
| 35 | `200fps848x480` | 74 | `mp4_59.94p1080_50mbps` |
| 36 | `avchd_pm` | 75 | `mp4_50p1080_50mbps` |
| 37 | `mov_24p4096x2160` | 76 | （空） |
| 38 | `mov_59.94p2160` | | |

### G95 菜单实际露出的 16 项（XML）

AVCHD：`60p_28mbps`、`50p_28mbps`、`60i_17mbps`、`50i_17mbps`、
`60i_24mbps`、`50i_24mbps`、`24p_24mbps`；
MP4：`30p_100mbps_4k`、`25p_100mbps_4k`、`24p_100mbps_4k`、
`60p_28mbps`、`50p_28mbps`、`30p_20mbps`、`25p_20mbps`、
`30p_10mbps`、`25p_10mbps`。

→ **77 项词汇、16 项菜单**。C4K(4096)、MOV、LPCM、120p/100p、200Mbps
都只在词汇表里，没有菜单项。

注意：G95 的 4K 100Mbps 是**原生已有**的（XML 里就有），不需要解锁；
真正额外的是 4096×2160、MOV 容器、LPCM 音频、120/100fps。

## 4. CGI 接口（Wi-Fi / 网络控制）

psm 内可见的协议字符串：

| 字符串 | 位置（file） |
|---|---|
| `getsetting` / `setsetting` / `startstream` / `stopstream` / `getstate` | 0x45688 起 |
| `cam.cgi?mode=setsetting&type=…&value=…` | 0x53830 起 |
| `/tmp/unix_sockstream_ptpip` | 0x604E4 |
| `/tmp/unix_sockstream_psm_picmate` / `_cgi` / `_lvdp` / `_dlna` / `_overnat` / `_nwa` / `_nws_psm` / `_lldpd` | 0x60390–0x604C8 |
| `/dev/mem` | 0x604EC |

**双路径可能**：
1. **Wi-Fi CGI（无需刷机）**：手机/PC 连相机 Wi-Fi，向 `cam.cgi` 发
   `mode=setsetting&type=videoquality&value=mov_24p4096x2160`。
   前提：G95 的 HTTP 服务确实暴露这个接口，且 RTOS 接受该值。
2. **rootfs 改 XML（需刷机）**：在 `MC381_allmenu.xml` 的
   `menu_item_id_v_quality` group 里追加 item，重建 rootfs 后刷入。
   菜单立刻可见；RTOS 是否接受仍需实测。

psm 的 `setsetting` 底层通过 Unix socket（`unix_sockstream_ptpip` 等）
交给网络/PTP 层，再由 RTOS 执行；具体 socket 报文格式尚未解析。

## 5. 复现

```bash
# 列出 77 个视频质量名（file 0x44C00 表 -> values 数组 -> 字符串）
python - <<'PY'
import struct
d=open('archive/experiments/rootfs2_extract/psm','rb').read()
segs=[(0x0,0x10000,0x60e84),(0x61000,0x81000,0x232c)]
def v2f(va):
    for o,b,s in segs:
        if b<=va<b+s: return o+(va-b)
def cstr(va):
    o=v2f(va); return d[o:d.find(b'\0',o)].decode('latin1')
name,vp,cnt=struct.unpack_from('<III',d,0x44c00)
print(cstr(name),cnt)
ptrs=struct.unpack_from(f'<{cnt}I',d,v2f(vp))
for i,p in enumerate(ptrs): print(i,cstr(p))
PY
```

## 6. 下一步（离线）

- 解析 psm 的 `setsetting` 报文格式：找到写 `unix_sockstream_ptpip` 的
  发送函数（socket path 的引用点），看 type/value 如何编码。
- 找 RTOS 侧接收端：socket 另一端是哪个进程/哪个 RTOS 邮箱。
- 若 CGI 可取：写一个 PC 小工具，通过 Wi-Fi 直接试 `setsetting`。
  这是**无需刷机**的验证路径，优先级高于 rootfs 重打包。

---

## 7. setsetting 报文编码（2026-12-08 补充，静态解析）

### 7.1 菜单设置描述表其实是 220 项

0x54C00（VA）不是 15 项，而是 **0xDC = 220 项**、每项 12 字节：

```
struct setting_desc {           // 12 bytes
    u32 name_ptr;               // "videoquality" 等
    u32 values_ptr;             // 字符串指针数组
    u32 value_count;
};
```

其中 **160 项有有效名字**。`videoquality` 出现 7 次（不同上下文的
不同值表）：

| 表内索引 | values 数组 | 值个数 | 用途（推断） |
|---|---|---|---|
| 0 | 0x082964 | 77 | 全量词汇（AVCHD+MOV+MP4） |
| 94 | 0x082658 | 22 | MP4 上下文 |
| 95 | 0x082594 | 49 | MOV 上下文 |
| 140 | 0x082188 | 3 | 特殊（4K photo?） |
| 161 | 0x081B10 | 103 | 最大集合（MOV LPCM 等） |
| 162 | 0x081998 | 94 | 次大集合 |
| 211 | 0x081988 | 4 | 特殊 |

`mot_conv`（视频转码）镜像同样四张表（103/22/49/94）。
其余关键项：`pictsize`(55)、`iso`(43)、`focal`(44)、`exposure`(38)、
`creativectrl`(24)、`sceneguide`(25)、`burst_speed`(22)、
`4k_photo`(13)、`6k4k_photo`(13)、`photo_format`(4)、`4kcrop`(4)、
`video_loop_rec`(3)、`hrs_*`。

**ID 链**：`type_id` = 该表项索引（0..219）；`value_id` = 值名在
`values_ptr` 数组中的下标。这是菜单命令最终发给下层的数值对。

### 7.2 CGI 侧的 type 转换

`PsmCom_CgiQuery2NetType`（0x29EB4）：
- 从 query 字符串取出 `type=`（`PsmCgi_GetQueryString` 0x2FF5C）。
- 倒序扫描 0x54C00 的 220 项名字，命中返回该项索引（r5）。
- 特例：索引 5（`hispeedrec`）返回 0（与 `videoquality` 共用网络类型）。

`PsmCom_CgiQuery2NetTypeValue`（0x2A018）：
- 先取 `type=`，再取 `value=`（0x80 字节缓冲）。
- 用同一张 220 项表定位 type；value 交给值编码函数。

### 7.3 value 的混淆编码（已确认，可逆）

两个函数：
- **Encrypt**：0x2A430（日志 `PSM:%08u Encrypt Base/Work/Finish: %s`）
- **Decrypt**：0x2A4xx（日志 `PSM:%08u Decrypt Work: `、`PSM:%08u %02X `）

算法（4 字节一块）：

```
加密：y = reverse4(x);  z[k] = y[k] ^ keyE[k];  输出 z 的 %02X 大写十六进制
      keyE = 2C 78 32 90
解密：y = reverse4(z);  x[k] = y[k] ^ keyD[k];  keyD = 90 32 78 2C
```

（加密与解密都是“先反转 4 字节块，再异或”，只是密钥顺序相反；
由逐指令映射可验证 D(E(x))=x。）

逐指令核对：
- 加密：`dst[3]=src[0]^0x90, dst[2]=src[1]^0x32, dst[1]=src[2]^0x78, dst[0]=src[3]^0x2C`
- 解密：`dst[3]=src[0]^0x2C, dst[2]=src[1]^0x78, dst[1]=src[2]^0x32, dst[0]=~(src[3]^0x6F)`（= `src[3]^0x90`）

即：**反转每 4 字节块 → 与 `2C 78 32 90` 逐字节异或 → 大写十六进制**。
该编码用于字符串型设置值；枚举型（如 videoquality）通常直接用 value_id，
不一定走加密。

### 7.4 报文与发送路径

`PsmCmd_Setsetting`（0x235C4）：
1. 调用 0x3BF0C 构造 **0x3E0 字节事件包**：
   - `0x000..0x1E7`：0x1E8 字节请求头（从调用者的请求结构 memcpy 而来）
   - `0x1E8..0x3CF`：0x1E8 字节负载（命令参数）
   - `0x3D0/0x3D4/0x3D8/0x3DC`：尾字段（回调/序号/链表指针）
2. 填充包内 `+0x1F8`、`+0x1FC`（命令参数）。
3. 调用 `PsmReq_EvtpackSend`（0x3BC48）→ `PsmReq_EvtSend`（0x3BAA0）
   → 0x3BFA0 入队；`PsmReq_ActiveEvtpackAdd`（0x3BB94）把包挂到
   活动链表（`[node+0x3DC]`）。
4. 最终由 Unix socket 发送函数（`PsmCom_UnixSocketSend`，0x1Cxxx 区域）
   写到 `/tmp/unix_sockstream_ptpip`（字符串 VA 0x704E4）。

**0x1E8 头的来源与负载字段（2026-12-08 追加）**：

- 0x1E8 头由 `0x3BF0C` 从调用者提供的**上下文/模板指针**（CGI 调度器的
  r4）整体 memcpy 而来；本次未追溯到该模板的构造点，字段语义待补。
- 负载（buf+0x1E8 起）已确认：
  - `+0x1E8` = 1（命令类，0x3BF0C 的 arg1）
  - `+0x1EC` = 0
  - `+0x1F8` = **type_id**（CGI 调度器 0x3298C：`str r4,[sp,#0x200]`）
  - `+0x1FC` = **value_id**（`str r5,[sp,#0x204]`）
  - `+0x230` 起 = 内联字符串（`PsmCmd_Setsetting_DeviceName`：strlen+memcpy，
    最大 0x3C+1 字节）
  - 尾 `+0x3D8` = 常量字面量
- `PsmCmd_Setsetting_ColorMode` 同样写 `+0x1F8/+0x1FC`，并在 0x121A4 解析
  7 字节字符串、按 0x12 边界查表（颜色模式范围检查）。

**未完成**：0x1E8 头的逐字段语义；socket 对端进程未定位。但
type_id/value_id/加密编码/负载布局已足够构造一次实验性请求。

### 7.5 对“Wi-Fi 改隐藏模式”的结论

- CGI 的 213 项 type 表（VA 0x5EE38）里**没有 `videoquality`**；
  CGI 用的是 `recmode`（拍摄模式 P/A/S/M…）、`videorectime` 等。
- 因此 `cam.cgi?mode=setsetting&type=videoquality&value=mov_24p4096x2160`
  **不会**被 psm 接受（GetType 查不到）。
- `videoquality` 的 220 项描述表属于**菜单命令通道**（XML `cmd_type`），
  不是 CGI 通道。隐藏模式只能走 rootfs/XML 或直接调 RTOS。

## 8. 复现命令（220 项表 / 编码）

```bash
# 枚举 220 项设置描述表
python - <<'PY'
import struct
d=open('archive/experiments/rootfs2_extract/psm','rb').read()
def v2f(va):
    segs=[(0,0x10000,0x60e84),(0x61000,0x81000,0x232c)]
    for o,b,s in segs:
        if b<=va<b+s: return o+(va-b)
def cstr(va):
    o=v2f(va); e=d.find(b'\0',o); return d[o:e].decode('latin1','replace')
for i in range(0xdc):
    o=0x44c00+i*12
    n,vp,c=struct.unpack_from('<III',d,o)
    s=cstr(n) if 0x10000<=n<0x71000 else ''
    if s and all(32<=ord(x)<127 for x in s): print(i,s,hex(vp),c)
PY

# value 混淆的往返验证
python - <<'PY'
KE=(0x2c,0x78,0x32,0x90)
KD=(0x90,0x32,0x78,0x2c)
def enc(s):
    b=s.encode(); out=bytearray()
    for i in range(0,len(b),4):
        blk=(b[i:i+4]+b'\0'*4)[:4]
        out += bytes(blk[3-j]^KE[j] for j in range(4))
    return out.hex().upper()
def dec(h):
    z=bytes.fromhex(h); out=bytearray()
    for i in range(0,len(z),4):
        blk=(z[i:i+4]+b'\0'*4)[:4]
        out += bytes(blk[3-j]^KD[j] for j in range(4))
    return bytes(out).rstrip(b'\0').decode()
t='mov_24p4096x2160'
print(enc(t)); print(dec(enc(t))==t)
PY
```

