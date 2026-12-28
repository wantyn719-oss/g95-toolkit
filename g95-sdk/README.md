# G95 插件 SDK（草稿）

底座 loader v2 已实机验证：按键时读 `A:\G95LDR.BIN` → 校验头/CRC → 拷贝到
`0x847D0000` → 缓存刷新 → `blx` 入口 → 返回后跳回原函数。

## 插件文件格式（v1，小端）

| 偏移 | 大小 | 字段 | 说明 |
|---|---|---|---|
| 0x00 | 4 | magic | `G95P`（字节 47 39 35 50） |
| 0x04 | 2 | version | 1 |
| 0x06 | 2 | header_size | 0x20 |
| 0x08 | 4 | file_size | 整个文件字节数 |
| 0x0C | 4 | entry_offset | 代码入口（>=0x20，偶数） |
| 0x10 | 4 | load_addr | 固定 0x847D0000 |
| 0x14 | 4 | crc32 | 本字段置 0 后整文件的 CRC32 |
| 0x18 | 4 | api_version | 1 |
| 0x1C | 4 | flags | bit0=1 表示只加载一次 |
| 0x20 | ... | code | Thumb 代码 |

Loader 限制：文件 ≤ 0x20000 字节；入口必须是 Thumb（入口地址 |1 后 blx）。
插件返回后，loader 会恢复寄存器并跳回相机原函数。

## 构建

```bash
python g95-sdk/build_plugin.py --out G95LDR.BIN --source g95-sdk/example_plugin.py
```

## 当前可用的“API”

还没有函数表；插件通过固件绝对地址调用（见 `research/docs/FIRMWARE-MAP.md`）。
已知可用：
- 缓存刷新 `0x43C285E`
- fs_parse_path `0x437F534`
- open-for-read `0x42E8268`
- fs_read `0x42E8490`
- fs_getsize `0x42E93F2`
- close `0x42E839E`
- 结果槽 `0x847C0100..`、执行窗 `0x847D0000..0x847F0000`

⚠️ 不要在按键线程里调用可能阻塞的 FS 接口（probe29 教训：会卡住所有按键）。
