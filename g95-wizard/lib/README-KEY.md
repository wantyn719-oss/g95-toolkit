# 桌面工具的 G95 解密密钥（不进公开仓库）

`g95-wizard/core.py` 在“制作底座卡”时会读取：

```
g95-wizard/lib/g95_key.txt
```

这是 G95 的 16 字节 UPD key（32 位 hex，一行）。公开源码仓库**不包含**它；
构建桌面软件前，请把你恢复的 key 放到这里（方法见 `docs/REVERSE-ENGINEERING-EXPERIENCE.md`）。

注意：公开发布的安装包/便携版为了普通用户能一键生成底座，里面会带 G95 的 key；
这是便利性 vs 保密的取舍。其他机型请使用自己机型的 key，不要混用。
