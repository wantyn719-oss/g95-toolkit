# postboot2 运行时映射与符号表（2026-12-08）

> 方法：离线解析 + **实机只读 RAM 校验**。所有地址都可复现。
> 结论：postboot2 的执行基址是 **VA 0x04C30000 / PA 0x84C30000**，
> 文件按 1:1 原样载入（含 0x1C 字节 LOAD 头）。

---

## 1. LOAD 容器格式（已用 5 个组件交叉验证）

postboot1–5 的文件开头都是 0x1C 字节头，代码从 **+0x1C** 开始：

| 偏移 | 字段 | 含义 |
|---|---|---|
| 0x00 | `'LOAD'` | 魔数（0x44414F4C） |
| 0x04 | u32 a0 | 段1 起始（0x08xxxxxx 空间） |
| 0x08 | u32 a1 | 段1 结束 |
| 0x0C | u32 a2 | 段2 起始 |
| 0x10 | u32 a3 | 段2 结束（= a0，两段在 0x08 空间里连续） |
| 0x14 | u32 a4 | 段3 起始（0x04xxxxxx 空间） |
| 0x18 | u32 a5 | 段3 结束 |

实测数据：

| 组件 | a0..a1 | a2..a3 | a4..a5 | 文件大小 |
|---|---|---|---|---|
| postboot1 | 0x07E682E4..0x07FFA4B4 | 0x07DF0000..0x07E682E4 | 0x04B53AB8..0x04BCBD9C | 0x440000 |
| postboot2 | 0x0833C580..0x089A1790 | 0x08030000..0x0833C580 | 0x04FB815C..0x052C46DC | 0x740000 |
| postboot5 | 0x089B89AC..0x08AB2100 | 0x089B4000..0x089B89AC | 0x05435F7C..0x0543A928 | 0x1C0000 |

规律（postboot2/5 上精确成立）：
- `a1 - a0 == a5 - a4 == a3 - a2` 中的后两者相等（段2 与段3 同尺寸）；
- `a0 == a3`（0x08 空间两段连续）。

**注意**：LOAD 头里的 a4..a5 **不是**实际载入基址（见 §2 实机结果）。
头字段更像引导 ROM 的搬运/清零描述；真正执行地址由实际载入位置决定。
代码/数据中的绝对指针才是判定基址的依据。

## 2. 实机校验（只读，服务模式 USB）

相机在服务模式（04da:2370，`0x80208000 == 0x2BFE`）下直接读 RAM：

| 读取地址 | 期望（文件偏移） | 结果 |
|---|---|---|
| 0x84C30000 | file[0x0] | `4c4f4144 80c53308…` 1024/1024 字节一致 |
| 0x84C3001C | file[0x1C]（代码起点） | 1024/1024 一致 |
| 0x84C30400 / 0x84C31000 / 0x84D30000 | file 对应偏移 | 1024/1024 一致 |
| 0x84C30000+0x100000 / +0x200000 / +0x300000 | 同上 | 1024/1024 一致 |
| 0x84C30000+0x38815C / +0x400000 | 同上（零区） | 1024/1024 一致 |

→ postboot2 文件**整体 1:1 载入 0x84C30000**，没有压缩/重定位。
→ 执行 VA = `0x04C30000 + file_offset`（PA = VA + 0x80000000）。

指针自洽性：文件内落在 `0x04C30000..0x06000000` 的 44,229 个 dword 中，
39,834 个（**90.1%**）映射回文件范围内 —— 基址 0x04C30000 成立。

早期用 `0x04D0C000`、`0x04FB815C` 当基址的推断均作废。

## 3. 符号表：log/assert 字符串 → 方法地址

postboot2 的 .rodata（file 0x34xxxx–0x38xxxx）里有 **139 条完整 C++ 签名字符串**
（`virtual void StcCodecControllerDecMov::stop(bool, …)` 形式），
每条都被对应方法里的日志调用以字面量引用：

```
movw r1, #<类名串低16位>
movt r1, #0x4fb            ; r1 = 类名/方法串地址
ldr  r2, [pc, #imm]        ; r2 = 格式串
bl   0x04DF5D3C            ; log 输出
```

用「字面量 → 反向找 `ldr rX,[pc,#imm]` → 向前找 ARM prologue」可稳定还原函数起点。

已定位（VA，Thumb/ARM 均为 ARM 指令集，代码区为 ARM 模式）：

| 方法 | 函数起点 | 日志调用点 |
|---|---|---|
| `StcCodecControllerEncMov::open` | **0x04E96B38** | 0x04E96BF4 |
| `StcCodecControllerEncMov::start` | **0x04E96C20** | 0x04E96DAC |
| `StcCodecControllerEncMov::inputStream` | **0x04E96DEC** | 0x04E96E84 |
| `StcCodecEncMovMultiOutputController::open` | **0x04EDA114** | 0x04EDA138 |
| `StcCodecEncMovMultiOutputController::fileCut` | **0x04ED940C** | 0x04ED9428 |
| `StcApiSequencer::doWriteRec` | **0x04DB5ED0** | 0x04DB5EEC |
| `StcApiSequencer::changeVideoSamplingFrameRate` | **0x04DB5AA8** | 0x04DB5AC4 |

签名串索引（file 偏移 = VA − 0x04C30000）示例：

| 签名串 VA | 内容 |
|---|---|
| 0x04F912E0 | `virtual void StcCodecControllerDecMov::stop(bool, const StcStopOption*)` |
| 0x04F91E50 | `virtual void StcCodecControllerEncMov::open(const StcInputInfo*, const STC_BuffInfo*)` |
| 0x04F91F10 | `virtual void StcCodecControllerEncMov::inputStream(...)` |
| 0x04FA5100 | `STC_ER StcCodecEncMovMultiOutputController::open(const STC_MovEncInfo&, ...)` |
| 0x04F7E1D0 | `void StcApiSequencer::changeVideoSamplingFrameRate(const STC_CtrlInfo*, UW)` |

注意：**没有 `StcCodecControllerEncStl` 的方法签名串**。
0x04FB1138/0x04FB1164 两条 `StcCodecControllerEncStl …` 只是状态机日志格式串
（`State:%s -> %s`），不是 RTTI，也没有被方法入口引用。
静图 JPEG 编码路径不在这 139 条里 → 应在 postboot1 或 program 侧。

## 4. 视频模式表（已找到访问者，2026-12-08 修正）

file 0x366E90（VA 0x04F96E90）起是 **56 条 × 20 字节**记录
`{rate, width, height, mode_id, flag}`（0x38*0x14 = 0x460）：

| rate | width | height | id |
|---|---|---|---|
| 0x18 (24) | 4096 | 2160 | 6 |
| 0x18 (24) | 4096 | 2160 | 7 |
| 0x16 (22) | 3840 | 2160 | 2 |
| 0x16 (22) | 3840 | 2160 | 3 |
| 0x14 (20) | 3840 | 2160 | 4 |
| 0x14 (20) | 3840 | 2160 | 5 |
| 0x17 (23) | 3840 | 2160 | 6 |
| 0x17 (23) | 3840 | 2160 | 7 |
| 0x15 (21) | 3840 | 2160 | 8 |

**访问者已定位**（之前的“无引用”是只搜了 dword 字面量，漏了 MOVW/MOVT）：

- 函数 **0x04D2ABCC**：`if (arg1 == 1 || arg1 == 3) { memcpy(buf,
  0x04F96E90, 0x460); for (i=0; i<0x38; i++) { rec = buf + i*0x14;
  if (rec[1]==t->[0x18] && rec[2]==t->[0x1c] &&
  (rec[3]==10 || rec[3]==t->[0x3c]) && rec[4]==flag) return rec[0]; } }`
  —— 即按 (宽, 高, mode, 标志) 反查 **帧率 rate**。
- 引用形式：`movw r1,#0x6e90; movt r1,#0x04f9` 于 0x04D2ABF0/0x04D2ABF4。
- 唯一调用者：0x04D2AC8C 起的下一个函数（上一层包装）。

结论：这张表是**模式→帧率查找表**，不是“菜单可选项表”；它证明
4096×2160 与 3840×2160 各档在编码器侧有定义，但**不能**据此直接
推出菜单解锁/编码器可用性。硬件实验前后续应先看 0x04D2AC8C 的入参来源。

## 5. 下一步（离线可做）

1. 用同样方法解析 postboot1：其 4.4MB 文件里段2/段3 只是头部描述的一部分，
   大量指针指向 0x049Fxxxx、0x055xxxxx 等外部模块 —— 说明 postboot1 是
   **多镜像容器**（可能含 DSP/APU 固件与静图/JPEG 资源），需要先找它的载入实例。
   实机方法：在 0x84xxxxxx 空间按 LOAD 头特征搜索（只读、零风险）。
2. `EncMov::open` 函数体（0x04E96B38）可进一步还原 `STC_MovEncInfo` 字段布局，
   为以后改码率/分辨率提供结构定义。
3. 静图 LUT：转向 postboot1 的 JPEG 资源与 program 的 still 路径；
   postboot2 已确认不含 EncStl 方法。

## 6. 复现命令

```bash
# 1) 离线：确认基址与符号
python - <<'PY'
import struct
d=open('firmware/decoded/06_postboot2.bin','rb').read()
B=0x04C30000
tot=inn=0
for o in range(0,len(d)-4,4):
    v=struct.unpack_from('<I',d,o)[0]
    if 0x04C30000<=v<0x06000000:
        tot+=1; inn+= v-B<len(d)
print(tot,inn)
PY

# 2) 实机：只读校验（相机服务模式）
python g95-tools/g95_native.py --enable --read-block 0x84C30000
python g95-tools/g95_native.py --enable --read-block 0x84C3001C
```

---

*本文件由 2026-12-08 会话生成；数据来源：`firmware/decoded/05_postboot1.bin`、
`06_postboot2.bin`、`09_postboot5.bin`，以及服务模式只读 USB 读取。*

---

## 7. 全 RAM 布局实测（2026-12-08 追加）

服务模式下按 64 KB 步进扫描 `0x84C30000..0x86000000`，直接命中
postboot3/4/5 的 LOAD 头；再按“组件在 RAM 中连续排列”回推，确认
**postboot1 位于 0x847F0000**（正好是 program 镜像的末尾）。

| 组件 | PA 基址 | VA 基址 | 文件大小 | 实测 |
|---|---|---|---|---|
| program | 0x83E80000 | 0x04000000（链接） | 0x970000 | 已知 |
| **postboot1** | **0x847F0000** | **0x047F0000** | 0x440000 | 头部+10 个采样点 1024/1024 一致 |
| postboot2 | 0x84C30000 | 0x04C30000 | 0x740000 | 头部+10 点一致 |
| postboot3 | 0x85370000 | 0x05370000 | 0x020000 | 头部命中 |
| postboot4 | 0x85390000 | 0x05390000 | 0x020000 | 头部命中 |
| postboot5 | 0x853B0000 | 0x053B0000 | 0x1C0000 | 头部命中 |

相邻关系（全部严丝合缝）：

```
program  0x83E80000 + 0x970000 = 0x847F0000
postboot1 0x847F0000 + 0x440000 = 0x84C30000
postboot2 0x84C30000 + 0x740000 = 0x85370000
postboot3 0x85370000 + 0x020000 = 0x85390000
postboot4 0x85390000 + 0x020000 = 0x853B0000
postboot5 0x853B0000 + 0x1C0000 = 0x85570000
```

边界验证：读 `0x84C2FFFF`（postboot1 最后一个字节）为 `0xFF`，
`0x84C30000` 起为 postboot2 的 `LOAD` 头。

**postboot1 基址结论**：VA = 0x047F0000 + file_offset。
文件内落在 `[0x047F0000, 0x04C30000)` 的 **21,082 个 dword 100% 映射回
文件范围**（旧推断 0x047D1000 作废；JPEG 指针 0x04A96EF0 与模板
0x2C5EF0 的“匹配”是错基址造成的巧合）。

### postboot1 是什么

- 1,162 条可打印字符串，但 **没有任何 C++ 方法签名串**（不是 postboot2
  那种 STC C++ 层）。
- 关键词：`FDL Font`、`EGL_DMP_*` / `GL_OES_*`（OpenGL ES / DMP 图形驱动）、
  `Audio Test 96KHz/24bit`、`NORMAL MOVIE ERROR`、`LENS MOVIE ERROR`、
  `Panasonic` / `-wExif`。
- 结论：postboot1 **不是静图编码器**，而是 **UI/OSD + 图形栈 + 音频/异常
  提示** 组件（字体、EGL 驱动、Exif/JPEG 资源都在这里）。
- 对 LUT/静图：JPEG 编码器不在 postboot1/postboot2；应在 `program`
  或硬件编码器里。对 UI：postboot1 是自定义 OSD/菜单叠加的入口。

### postboot3/4 是空占位组件

07_postboot3.bin 与 08_postboot4.bin 均为 0x20000 字节，**除 0x1C 字节
LOAD 头外全是 0**（熵 0.00，无字符串）；两者仅头里的 6 个字节不同
（0x089B0000 vs 0x089B2000、0x0537001C vs 0x0539001C）。LOAD 头中
`a4..a5` 尺寸为 0，正好对应“无初始化数据”。因此它们是**组件表里的空
占位槽**（本机型未使用），不是待分析的固件。

### 复现

```bash
python g95-tools/g95_native.py --enable --read-block 0x847F0000   # postboot1 头
python g95-tools/g95_native.py --enable --read-block 0x85370000   # postboot3 头
python g95-tools/g95_native.py --enable --read-block 0x853B0000   # postboot5 头
```

postboot3/4 空占位验证：

```python
import struct
for n in ('07_postboot3','08_postboot4'):
    d=open(f'firmware/decoded/{n}.bin','rb').read()
    body=d[0x1c:]
    print(n, 'nonzero body bytes:', sum(1 for b in body if b))
```

