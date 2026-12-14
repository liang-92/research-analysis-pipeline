# 缺陷记录

按发现顺序。每条记：现象、等级、根因、修复、复验方式。等级口径：P0 = 结论错或图坏了；P1 = 会误导或不可复现；P2 = 可读性。

## D01 报告模板解析失败 — P0（已修）

- 现象：`yaml.parser.ParserError`，`rules/report.yaml` 里某段多行标量缺少折叠标记，整份规则读不进来，报告段直接 `failed`。
- 根因：多行正文用 `|` 写但缩进不齐，YAML 认为块未结束。
- 修复：改为 `>-` 折叠块，统一缩进。
- 复验：`python -c "import yaml;yaml.safe_load(open('rules/report.yaml'))"` 通过；五段复跑全 `ok`。

## D02 case.json 相对路径未按 case 目录解析 — P0（已修）

- 现象：在包根目录运行时抛 `FileNotFoundError`，明明文件就在 `selftest/cases/` 下。
- 根因：`case_tables()` 用当前工作目录拼路径。
- 修复：`case_tables(case_path, base=case_path.parent)`，`pipeline.py` 与 `s1_import.main` 都传 case 目录。
- 复验：在任意工作目录下用绝对路径调用 `pipeline.py --case ...` 均通过。

## D03 报告出现双反引号 — P1（已修）

- 现象：`数据来自 ``a.csv`、`b.csv```，Markdown 渲染错乱。
- 根因：模板里已经有一层反引号，`source_files` 的值里又包了一层。
- 修复：值里不再带反引号，由模板负责包裹。
- 复验：`work/report.md` 第 6 行，单层反引号。

## D04 rows_read 把两张表的行数相加 — P1（已修）

- 现象：两表各 24 行的 join 案例，报告写"原始 48 行"，与"可用行 24"自相矛盾。
- 根因：`stage.rows_in` 在循环里累加每张表的行数。
- 修复：`rows_in` 取主表行数，另存 `rows_read_total` 记录实际读取总量。
- 复验：`normal` 案例报告"原始 24 行，清洗后 24 行"。

## D05 "动作 flag，动作：标记保留"重复 — P2（已修）

- 现象：一句话里出现两次"动作"。
- 根因：`outlier_rule` 值里带了"动作"，模板又写了一次。
- 修复：值改为"mad 判定，阈值见 rules/cleaning.yaml"，模板写"异常值只标记不删除"。

## D06 "95% CI" 里的 95 被判不可溯源 — P1（已修）

- 现象：报告数字核对报 `unmatched: ["95"]`，该段被判 `partial`。
- 根因：`95` 是置信水平，不是统计量，不在任何源文档里。
- 修复：`number_whitelist` 显式加 `95` 并在 `SUBMISSION.md` 说明理由。
- 复验：`report_verify.json` 的 `unmatched` 为空。

## D07 数值六位小数不可读 — P2（已修）

- 现象：`35.840833 (mean)`、`[32.098393, 39.583274]` 满屏六位小数。
- 根因：表格直接打印 `stats.json` 的原始值。
- 修复：显示统一三位小数、p 值四位（<0.001 用科学计数法）；溯源白名单加入每个数字的 1–6 位舍入变体，保证"显示更短"不等于"数字漂移"。
- 复验：报告表格三位小数，`report_verify.json` 仍 `verified: true`。

## D08 字体链首选 Noto Sans SC 刷警告 — P1（已修）

- 现象：每次出图都打 `findfont: Failed to find font weight normal for Noto Sans SC, now using 100`。
- 根因：本机 Noto Sans SC 只有一个字重，作为首选会触发回退。
- 修复：`FONT_CANDIDATES` 改为 Source Han Sans SC → Microsoft YaHei → SimHei → Arial → DejaVu Sans，去掉 Noto。
- 复验：`python -c "import viz;print(viz.font_chain())"` 输出 `['Microsoft YaHei', 'SimHei', 'Arial', 'DejaVu Sans']`，出图无警告。

## D09 图注写死"均值±标准差" — P0（已修）

- 现象：`edge` 案例图注写"均值 ± 标准差"，实际第五组按中位数与 IQR 绘制。
- 根因：图注文案固定，不随汇总口径变化。
- 修复：图注由 `figure_spec.annotations.error_bar.kind` 决定，`sd` 用一套文案、`iqr` 用另一套。
- 复验：`edge` 图注为"中位数 与四分位距，误差线覆盖 四分位距"。

## D10 显著性字母按"与对照比较"分配 — P0（已修）

- 现象：五组各得一个字母 `a/b/c/d/e`，但"联合组 vs 高剂量"校正后 p=0.1619 并不显著，读图会得出错误结论。
- 根因：只看了各组与对照的一对比较，忽略了组间两两比较。
- 修复：以"不显著"关系建图，Bron–Kerbosch 求最大团生成字母（compact letter display）。未比较的对保持连通，宁共享字母不编差异。
- 复验：`edge` 字母为 `a / b / b / c / c`，与事后比较表逐对一致；两处共享字母对应 p=0.1779 与 p=0.1619。

## D11 insufficient 仍写效应量与多重比较 — P1（已修）

- 现象：样本不足的案例报告写"选择 insufficient，效应量 rank_biserial，多重比较校正 benjamini_hochberg"。
- 根因：方法与结果两段的模板都无条件填 `effect_name` 与 `correction`。
- 修复：`test` 为 `insufficient`/`none` 时改走单独文案，明确"未选检验；不报告效应量，也不做多重比较校正"；`stats.json` 里同步把 `effect` 与 `effect_name` 置空。
- 复验：`fault` 案例报告第 19 行为新文案，`stats.json.test.effect` 为 null。

## D12 insufficient 时图仍标字母 a — P1（已修）

- 现象：两组都标 `a`，读者理解为"检验过，无差异"。
- 根因：字母生成没有区分"检验过但不显著"与"根本没检验"。
- 修复：`test.name` 为 `insufficient`/`none` 时不生成字母，图注改用 `figure_caption_untested`。
- 复验：`fault` 案例图上无字母，图注写"未做组间检验，因此图上不标注显著性字母"。

## D13 p 值按六位小数截断 — P0（已修）

- 现象：Kruskal-Wallis 的真实 p=1.28135e-06 被写成 `1e-06`；更小的 p 会直接变成 `0.0`。
- 根因：`round(p, 6)` 是"六位小数"，不是"六位有效数字"。
- 修复：`_pfloat()` 用 `float(f"{v:.6g}")`，六位有效数字。
- 复验：`edge` 案例 `stats.json` 的 `test.p` 为 `1.28135e-06`，报告显示 `1.28e-06`。

## D14 图内 n= 标签压在坐标轴上 — P2（已修）

- 现象：`n=10` 贴在 y=0 处与轴线、柱边重叠。
- 修复：n 并入刻度标签（`中剂量` 换行 `n=10`），图内不再画 n。
- 复验：`edge` 图刻度两行显示，无重叠。

## D15 build_values 残留 work 引用 — P1（已修，自测发现）

- 现象：报告段 `NameError: name 'work' is not defined`，五段停在第四段。
- 根因：把图规格读取从 `run()` 挪进 `build_values()` 时，函数签名没同步传参。
- 修复：`build_values(..., figure_spec=None)`，`run()` 读 `figure_spec.json` 后传入。
- 复验：三案例五段全 `ok`。

## D16 检查点与图汇总口径不一致 — P1（已修）

- 现象：图改用中位数后，`figure_matches_stats` 仍拿 `descriptive.centre`（正态组是均值）比对，报四条 mismatch。
- 根因：检查点与图各自解释"中心值"。
- 修复：检查点读 `figure_spec.annotations.error_bar.kind`，`sd` 比 `mean`、`iqr` 比 `median`。
- 复验：`edge` 案例 `checkpoints.json` 七项全 `pass`，`figure_matches_stats.evidence.summary_mode` 为 `iqr`。

## 已知未修（写进 LIMITS，不假装解决）

- 单位不自动换算，只记录差异（`LIMITS.md` 第 9 条）。
- 效应量没有置信区间（第 5 条）。
- 只出一种图型（第 10 条）。
- 组数超过 8 时字母可能变成双字母（第 12 条）。