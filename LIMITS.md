# 已知限制

写在这里的都是实测出来的边界，不是"理论上可能"。每条注明现象与用户该怎么做。

## 统计

1. 只做组间比较，不做建模。两组用 t / Welch / Mann-Whitney，多组用 ANOVA / Kruskal-Wallis，仅此四种路径；需要回归、混合效应、重复测量方差分析的任务不适用。
2. 正态性只测 Shapiro-Wilk，方差齐性只测 Levene（`center="median"`）。样本量小于 `min_n` 的水平直接记为"非正态"，这是保守假设，不是检验结论，报告里写"样本不足"而不是"不服从正态"。
3. 每组小于 3 或总计小于 6 时不报 p 值，检验名记为 `insufficient`。这时报告只给描述统计与图，图上也不标显著性字母——没有检验就不该有字母。
4. 事后比较按 BH 校正，`max_comparisons` 为 20；超过 20 对时不做事后比较，只在 `stats.json` 标 `skipped`，不会硬算一堆 p 值。
5. 效应量固定 cohens_d / rank_biserial / eta_squared / epsilon_squared 四种；适用检验输出 `effect_ci`（确定性 percentile bootstrap：写清 `method=bootstrap_percentile`、随机种子 `seed=20261214`、重抽样次数 `resamples=1000`、`sample_n`、`level=0.95`、`lower/upper`），样本不足或无检验时写 `status=not_applicable` 并在 `stats.json#limits` 记 `effect_ci_not_applicable`，不写估算区间。

## 清洗

6. 缺测按列处理：结局缺失才删行，协变量缺失只标记不删。若结局列缺失比例超过 `max_drop_fraction`（0.5），整段标 `partial` 而不是硬删。
7. 去重只按主键与整行完全重复两种口径；近似重复（同非结局字段且相对差 ≤0.005）只标记不删除，写入 `clean_report.json#near_duplicates` 与 `stats.json#flags.approximate_duplicates`，并记 limit `approximate_duplicates_flagged`，需人工确认是否同一样本。
8. 异常值用 MAD（阈值 3.5）只打标记，从不删除。标记信息写在 `clean.csv` 的 `outlier_flag` 列。
9. 单位不自动换算：`mg/L` 与 `µg/L` 同时出现时按数值直接比较，在 `field_map.json#unit_check`、`stats.json#flags.unit_differences` 记录差异并记 limit `unit_differences_recorded_no_conversion`，不阻断推断；需要换算请先在输入里统一单位。

## 图

10. 图型由 `rules/stats.yaml#figure.chart_selection` 在 `bar_error`/`bar`、`time_series`、`scatter`、`correlation_heatmap`、`boxplot` 间确定性选型并在 `figure_spec.json#chart_selection` 写规则、理由与跳过轨迹；`overrides.chart` 或任务文本（箱线图/散点/相关热图/时间序列）可显式请求，缺前提或不支持（如 pie、histogram）返回结构化 `failed`（`E_UNSUPPORTED_CHART`，stage=figure），不静默回退。超过 8 条时间序列显式 `partial`+limits，不画分面/多子图；更复杂整页排版请用 `research-figure-render`。箱线图采用 Tukey 1.5×IQR 须、离群点保留显示，y 轴可非零基线。
11. 全图统一汇总口径：所有组都是正态时用均值±SD，只要有一组非正态就整图改用中位数与四分位距。代价是非正态组少时，正态组也拿不到均值柱——换来的是柱间可比。
12. 显著性字母由"不显著"关系的最大团生成，两组共享任一字母即不显著。组数超过 8 时字母可能超过单字母范围（会变成 `aa`、`ab` 这类），此时建议减少分组。
13. 条形/时间序列/散点/热图不接受手工指定的 y 轴范围：条形图上限固定为最高误差线 ×1.18、下限固定 0；箱线图按 Tukey 须与离群值自动留白，允许非零基线，并在 `figure_spec.json#axes.y` 记录 `non_zero_baseline`。

## 报告与主体

14. 报告模板是中文，数字按三位小数显示（p 值四位，小于 0.001 用科学计数法），精确值仍在 `stats.json` 里。报告中的每个数字必须是某个源数字的舍入变体，否则判 `partial`。
15. `number_whitelist` 当前含 `95`（置信水平），属于人工放行的固定语义数字；新增白名单项必须在提交说明里写明理由。
16. 单入口是 `pipeline.py`，没有守护进程、没有并发。两份 case 同时写同一个 `--out` 会互相覆盖，应各自给不同目录。
17. 断点续跑以 manifest 哈希一致为前提；正常 resume 不重写已完成阶段（`identical=true`、`stage_runs_on_resume=0`），若手工改了 `work/stats.json` 或 `work/clean.csv`，独立 `verify` 的 `artifact_integrity` 会判失败，`--resume` 会判定受影响阶段失效重跑，不会带着被改过的中间产物往下走。
18. 编码按 UTF-8 → UTF-8-SIG → GBK 顺序回退；三种都失败或含二进制/控制字节时报 `E_ENCODING` 并指出文件名，不做猜测性解码。
19. 结构化失败码：空表 `E_EMPTY_TABLE`、缺列 `E_FIELD_MISSING`、类型不符 `E_VALUE_PARSE`、除零 `E_DIVISION_BY_ZERO`、编码 `E_ENCODING`、SQLite 连接/损坏 `E_SQLITE_CONNECTION`、权限 `E_PERMISSION_DENIED`、不支持图型 `E_UNSUPPORTED_CHART`；任一失败都写 `result.json#failures`、`error` 与 stages，后段 `skipped_failed_upstream`，不静默 pass。