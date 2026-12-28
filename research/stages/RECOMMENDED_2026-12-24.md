# 阶段：推荐 24（无脑版）— 2026-12-24

## 用户问题

最初插件里的 24 个 LUT 是随机挑的吗？另外希望在 300+ LUT 的桌面库里有一个
“适合大部分人”的 24 个预设，带星标或单独按钮，不用自己判断好坏。

## 最初的 24 个：不是随机

最初的相机插件 24 个来自 G85/NOVA 的富士系 look：

- NOVA `NOVALUTS.BIN` 共 326 条 LUT 记录、96 个 look；
- 其中富士相关 24 个，全部有 LUT；
- 当时把这 24 个全部放进插件（不是从 326 里随机抽，也不是按画质打分排名）；
- 顺序按“主富士风格 + 常见负片/正片 + 黑白/电影”整理，方便在相机菜单里翻。

原始 24 个（当前内置默认包顺序）：

1. 富士 Velvia 50
2. 富士 Provia 100F
3. 经典正片 Cl.Chrome
4. 经典负片 Cl.Neg
5. 黑白 Acros 100
6. 电影 Eterna
7. 柔和 Astia 100F
8. 富士 Pro 400H
9. 富士 Pro 160C
10. 富士 Pro 800Z
11. 富士 Reala 100
12. Superia 100
13. Superia 200
14. Superia 400
15. Superia 800
16. Superia 1600
17. X-TRA 800
18. 富士 Velvia 100
19. Provia 400F
20. Provia 400X
21. Sensia 100
22. 黑白 Neopan 1600
23. 电影 Fuji 3513
24. 负冲 X-Pro 200S

来源：`research/map/g95-fuji-look-catalog.md`、`g95-tools/g95_lut_multilook_build.py`
（`LOOKS`）、`g95-tools/g95_nova_v2_zh_build.py`（`FILMS_ZH`）。

## 新的「推荐 24」：按场景覆盖，不按分数排名

软件里新增 `luts.RECOMMENDED_24`，从 Nova 326 + Film-Luts 24 中挑出 24 个：

| 场景 | LUT |
|---|---|
| 日常/自然 | 富士 Provia 100F、富士 Reala 100、Agfa Vista 200 |
| 人像 | 柔和 Astia 100F、富士 Pro 400H、富士 Pro 160C、Kodak Portra 400、Kodak Portra 800 |
| 风光 | 富士 Velvia 50、Kodak Ektar 100、Agfa Ultra Color 100 |
| 街拍 | 经典正片 Cl.Chrome、经典负片 Cl.Neg、Superia 400、Kodak Tri-X 400、Ilford HP5 400 |
| 电影 | 电影 Eterna、Kodak 2383、Fuji 3513 |
| 黑白 | 黑白 Acros 100、Ilford Delta 3200 |
| 低光/复古 | 富士 Pro 800Z、Polaroid 669、Kodak Kodachrome 64 |

选择原则：

- 优先选大众熟悉的富士/柯达/伊尔福/宝丽来型号，不选偏门实验风格；
- 覆盖日常、人像、风光、街拍、电影、黑白、低光和复古；
- 不是“画质测试第一名”，也不是唯一正确答案；用户仍可逐槽替换；
- Nova 项优先用内置中文名，Film-Luts 项使用友好英文名（不显示文件名）。

## 桌面端行为

- LUT 管理默认 **「全部」**；推荐 24 个名称前带 `★` 并排在列表最前面（不再单独设筛选）；
- 筛选里删掉「导入的 LUT」；「当前 24 槽」选中时，列表上方提示“这是当前卡上已有的 24 个槽位”；
- 右侧新增 **「★ 推荐 24 槽」**：确认后按固定顺序填入 1–24 槽；
- 只改待写槽位，不自动写卡；仍需用户点「写回 SD 卡」；
- 未加载内置库时按钮会提示先点「载入内置 LUT 库」。

## 验证

- `test_offline.py` 新增 `recommended 24 PASS`：从 24 个内置 + 24 个 Film-Luts
  合成库中解析出 24 个，首项 Velvia 50、末项 Agfa Vista 200，所有名字可编码；
- 实际用户库 398 条中解析出 24 个；
- 「全部」默认视图里前 24 个带 ★；「当前 24 槽」有含义提示；
- 预填 24 槽耗时约 2.7 秒（12 个 .cube 转 9³ 表），UI 线程不阻塞；
- 截图：`g95-wizard/reports/recommended24.png`。

## 边界

- 这是“适合大部分人”的保守组合，不是客观质量排名；
- 相机一次仍只有 24 槽；推荐集不改变 24 槽上限；
- 不需要重刷相机或重写卡才能查看推荐列表；只有点「写回 SD 卡」才会改卡。
