---
name: research-analysis-pipeline
description: 把一份或几份实验数据表跑成可核对的分析报告：读入归一到清洗记账、按规则选检验、出图、写报告并核对每个数字的来源。适用于两表 join 的样本-测量数据、中文表头、缺测/重复/异常值混杂的实验表；不适用于需要建模预测、机器学习或非表格输入的任务。
---

# research-analysis-pipeline

五段确定性实验数据分析链：`import → clean → stats → figure → report`，每段写产物与哈希，报告数字可逐项回查。详细契约见 `references/`、`reports/` 与 `USAGE.md`。

## 输入与入口

平台入口 `SKILL.md`，输入 `/input/case.json`（可选 `task.md`），输出 `/app/output/result.json`。`case.json` 支持 `tables: ["a.csv","b.csv"]` 或带 `role` 对象列表；相对路径按 case.json 目录解析；第一张为主表。支持 CSV/TSV/XLSX 与 SQLite（`.sqlite/.db`，读取首表）；CSV 编码依次尝试 utf-8-sig、utf-8、gb18030，最后仅在无控制字节时回退 latin-1；不可解码直接失败 `E_ENCODING`。主键、角色、单位、清洗顺序由 `rules/*.yaml` 决定，`task.md` 冲突时以任务说明为准并记入决策日志。

```bash
python pipeline.py --case case.json --out out/          # 单入口；平台路径写 result.json 后返回 0
python pipeline.py --case case.json --out out/ --resume # 依据 manifest 哈希跳过完好阶段
python pipeline.py --case case.json --out out/ --stage stats
```

## 五段职责

1. `s1_import`：表头归一（单位拆分、空白折叠、同义词）、类型推断、角色分配、主键 left join；逐列写 `field_map.json`，检查声明单位差异（不换算、记录 flags）。
2. `s2_clean`：按 `rules/cleaning.yaml#order` 记录每步前后行数与分布；常量列/空列删除不触碰 key/group/outcome/flag；重复主键超限显式拒绝 `DUPLICATE_PRIMARY_KEY`，不抛原始 `KeyError`；非数值 outcome 抛 `E_VALUE_PARSE` 带列名与行号；同时检测近似重复行并写 flags。
3. `s3_stats`：结构描述量、假设校验、按决策表选检验（student_t / welch_t / mann_whitney / anova / kruskal）；适用检验输出 `effect_ci`（确定性 bootstrap：固定随机种子、重抽样次数、样本数与方法），不适用写 `not_applicable`/limits；单位差异与近似重复进入 flags/anomalies。
4. `s4_figure`：按数据结构在 `bar_error`、时间序列、散点、相关性热图、箱线图间选型（支持 `overrides.chart` 或任务文本请求），`figure_spec.json` 记录选型依据；不支持/缺前提显式 `failed`（`E_UNSUPPORTED_CHART`）或 `partial`，不静默产错图。
5. `s5_report`：套 `rules/report.yaml`，占位符只从 `stats.json` 取数；全文数字必须能回到 stats/clean/import 或白名单，否则 `partial`。

## 输出、核对与恢复

`result.json` 含 case_id、status（ok/partial/failed）、stages、failures、checkpoints、artifacts、verification、recover、steps、sources、change_records、anomalies、uncertainty、limits。`work/` 下保存 `field_map.json`、`import_report.json`、`clean.csv`、`clean_report.json`、`stats.json`、`figure_spec.json`、`figures/*`、`report.md`、`report_verify.json`、`checkpoints.json`、`manifest.json`、`decisions.json`、`steps.jsonl`。

独立核验 `verification.json` 会重新读取磁盘产物并核对 manifest 哈希（`artifact_integrity`），复算 imported/clean/stats 行数、描述统计、效应量与 CI、四类图与 stats 一致、箱线图五数/离群点、报告数字、checkpoint 数字、单位与近似重复 flags 及续跑账本；任一不一致或缺文件则非 pass。`--resume` 仅在 manifest 记录 ok 且所有输出哈希一致时跳过；删改末段输出后恢复应只重跑受影响阶段并重新通过核验。

## 失败与降级边界

- 空表/无数据：`status=failed`，`failed_stage=import`，`error.code=E_EMPTY_TABLE`，下游 `skipped_failed_upstream`。
- 缺列/缺 required role：`E_FIELD_MISSING`，S1 failed，列出缺失列与已见列。
- 类型不符（outcome 非法值）：`E_VALUE_PARSE`，附列名、数据行号与原始值。
- 除零（强制参数检验且合并标准差为 0）：`E_DIVISION_BY_ZERO`，S3 failed，不静默写 0 效应量。
- 编码/权限/SQLite：`E_ENCODING`、`E_PERMISSION_DENIED`、`E_SQLITE_CONNECTION`，均保留结构化 `failures` 与已产出中间件。
- 重复主键超限：`DUPLICATE_PRIMARY_KEY`，`keys/action=rejected`，不误报 `E_FIELD_MISSING`。
- 单位不一致：字符串标准化后仍不同，记 `anomalies[].code=unit_mismatch` 与 `flags.unit_differences`，不改写数值，不伪造换算。
- 样本不足：`insufficient`，只给描述统计与图，不编 p 值或字母。
- 转换步骤断言失败：写 `steps.jsonl` 与 anomalies，阶段产物保留；只有无法产出才 failed。

## 决策点与增益口径

六个决策点（角色、join key、清洗强度、检验选择、图型回退、partial 或继续）写入 `work/decisions.json`；`override` 需在报告说明。`gain_report.json` 是脚本基线对照并显式标记 `comparison_kind: non-agent`；没有真实双 Agent 臂时使用增益记 0/N/A，不声称已验证 Agent 使用增益。

## 自测与合规

`python selftest/run_selftest.py --report <包外>/selftest.json`；`python pipeline/contract_guard.py --case <case.json> --out <dir>`；`python pipeline/compliance_check.py --root . --json <包外绝对路径>`；`python pipeline/baseline_compare.py --json <包外> --out <dir>`。包体限制：UTF-8 文本 ≤50 个、单文件 ≤500 KB、总计 ≤2 MB、无二进制/符号链接/凭证、`SKILL.md` ≤7500 B。失败分支与案例见 `references/agent-contract.md`、`references/resume-and-partial.md`、`reports/failure-branches.md`、`reports/real-cases.md`。
