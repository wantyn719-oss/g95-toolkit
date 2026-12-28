# 解密密钥（不随仓库分发）

构建底座/插件时，`g95_build_base.py`、`g95_addr_audit.py` 等会读取：

```
g95-tools/g95_key.txt
```

这是从**你自己机型的 RAM dump** 里恢复出来的 16 字节 AES key（32 位 hex，一行）。
本公开仓库**不包含**这个文件；每台机型/每个固件版本都可能不同。

## 怎么得到

见 [`docs/REVERSE-ENGINEERING-EXPERIENCE.md`](../docs/REVERSE-ENGINEERING-EXPERIENCE.md)
的「解密密钥是怎么找到的」：用 UPD 目录里的明文 SHA 作为 oracle，在 RAM dump 里扫 16 字节候选，
再用多个组件确认。

## 注意

- 不要把密钥、RAM dump、解密后的组件提交到公开仓库；
- 不要拿别人的密钥当自己机型的密钥；
- 没有密钥时，构建会直接报错——这是有意的。

> 另一个位置：`g95-wizard/lib/g95_key.txt` 是桌面工具构建底座用的 G95 key（安装包/便携版里也会带）；本文件 `g95-tools/g95_key.txt` 是命令行工具用的副本。公开源码仓库不含后者的新副本。
