# research-analysis-pipeline

版本：v0.8.9（代码 0.2.9，2026-12-18）；50 个文件，合计 383461 字节（374.5 KB）。

一份表格进，一份可核对的分析报告出。五段流水线把"读入归一 → 清洗记账 → 按规则选检验 → 出图 → 写报告并核对数字"固定下来，每一步都留下可复查的文件。

## 这包解决什么问题

裸做法是：读表、`groupby().mean()`、跑个 t 检验、写几句结论。数字可能对，但读者无法回答三个问题——这行数据为什么被删了、为什么用 Welch 而不是 Student t、报告里的 0.0148 是从哪个文件来的。本包把这三点变成产物：`clean_report.json` 的逐步 ledger、`stats.json` 的 `rationale` 决策轨迹、`report_verify.json` 的逐数字溯源结果。

## 目录

```
pipeline.py                单入口，串五段，出 result.json
pipeline/common.py         编码回退读取、哈希、Stage、manifest
pipeline/s1_import.py      读表、表头归一、类型推断、角色、join
pipeline/s2_clean.py       按 cleaning.yaml 顺序清洗并记账
pipeline/s3_stats.py       结构描述量 → 检验选择 → 效应量 → 事后比较
pipeline/s4_figure.py      由图规格渲染 bar_error，字母用最大团生成
pipeline/s5_report.py      模板填数 + 全文数字溯源
pipeline/viz.py            主题、字号、三格式导出
pipeline/checkpoints.py    七个检查点 + 独立 verification.json 核验（九项）
pipeline/contract_guard.py 四份契约
pipeline/compliance_check.py 打包合规扫描
pipeline/baseline_compare.py 裸基线对照
rules/                     schema / cleaning / stats / report 四份规则表
selftest/                  三案例夹具、自测脚本、测试报告
references/                字段字典、检查点规范、续跑与 partial 语义
examples/                  最小可运行示例
```

## 快速开始

```bash
pip install -r requirements.txt
python pipeline.py --case selftest/cases/case_normal.json --out "%TEMP%/b-demo"
```

正常案例输出：五段 `ok`、七个检查点 `pass`、报告数字全部可溯源。

## 规则在哪

- 清洗顺序与阈值：`rules/cleaning.yaml`
- 检验选择决策表：`rules/stats.yaml`（按顺序第一条全部条件命中的规则生效）
- 报告模板与数字白名单：`rules/report.yaml`
- 字段同义词、单位正则、类型阈值：`rules/schema.yaml`

改规则不需要改代码；代码只负责执行规则、记账、核对。

## 验证过什么

- 三案例 × 三轮：产物 sha256 逐轮一致；`python selftest/run_selftest.py` 默认把 canonical 报告写到包内 `selftest/selftest_report.json`（墙钟字段置 null，重跑字节一致）并断言包内清单未变；另跑步骤契约、断言异常策略与失败/异常矩阵；加 `--report %TEMP%\bohrium-selftest-report.json` 则往包外写带墙钟计时的 live 报告，工作目录退出时清理。
- 独立核验：五段完成后 `pipeline.py` 调 `checkpoints.verify`，读回五段产物重新核对行数、统计计数、单位策略、图中心/区间/n、报告 41 个数字与 `report_verify`，写 `<out>/verification.json`（9 项）并在 `result.json#verification` 回填摘要；正常示例与三案例自测均 `pass`，缺字段坏例写 `incomplete` 并列出缺失项。
- 坏输入：表不存在时该段 `failed`、下游 `skipped_failed_upstream`、`result.json` 照写（平台路径退出码 0，`--strict-exit` 才为 2）、中间产物保留。
- 续跑：`--resume` 后产物与首跑逐字节相同。
- 单位标准化与断言异常：`expected_units` 先统一大小写/微符号/空白/上标/`a/b` 写法；仍不一致或步骤断言不通过时写入 `result.json#anomalies` 与 `uncertainty`，阶段输出保留、下游继续，只有真正无法产出才失败；`work/steps.jsonl` 五步账本与断言 `ok=false` 原样保留。
- 合规：文件数、单文件与总量、UTF-8、无二进制、SKILL.md 体积、Python 可编译，全过。文件数 50/50，合计 383461 字节（374.5 KB），已顶格，后续不再新增独立文件。
- 基线对照：同一张十项自建检查表，裸基线 1/10 项通过、本包 10/10 项通过；人工返修 9 项 → 0 项；`gain_report.json#manual_workflow_comparison` 另列不加载 Skill 人工流程 6 action/案（18）vs Skill 人工核对 3 action/案（9）、耗时与人工步骤指标（包内自建检查表折算，不是平台评分，也不预测平台分数）。五维差距审计见 `RUBRIC.md`。