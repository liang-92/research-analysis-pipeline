---
name: research-analysis-pipeline
description: 把一份或几份实验数据表跑成可核对的分析报告：读入归一到清洗记账、按规则选检验、出图、写报告并核对每个数字的来源。适用于两表 join 的样本-测量数据、中文表头、缺测/重复/异常值混杂的实验表；不适用于需要建模预测、机器学习或非表格输入的任务。
---

# research-analysis-pipeline

## 适用

- 输入是一到多份 CSV/TSV/XLSX 表格，按主键 join 后做组间比较（两组或两组以上）。
- 表头可能是中文、带单位（`浓度(mg/L)`）、有全空列或常数列、有重复键或重复行、有缺测和异常值。
- 需要的不只是数字，而是"每个数字都能指回哪一步算出来的"。
- 需要断点续跑：中途失败后能从已完成的那一段接着跑。

## 不适用

- 需要预测、分类、回归建模或机器学习建模的任务（这里只有描述统计与组间检验）。
- 无表格输入的任务（图片、纯文本、数据库连接串）。
- 只输出 `bar_error`；复杂图型交给 `research-figure-render`。
- 需要因果推断或试验设计（DID、倾向得分、功效分析）。

## 输入

平台契约：入口 `SKILL.md`，输入 `/input/case.json`（可选 `/input/task.md`），结果写 `/app/output/result.json`。

`case.json` 两种合法写法，二者等价：

```json
{"case_id": "normal", "tables": ["a.csv", "b.csv"]}
```

```json
{"case_id": "normal", "tables": [{"path": "a.csv", "role": "main"}, {"path": "b.csv", "role": "aux"}]}
```

- 表内相对路径按 `case.json` 所在目录解析，不按当前工作目录解析。
- 第一张表是主表，其余为附表；主键由 `rules/schema.yaml` 的候选键名与唯一性共同判定。
- 有 `task.md` 时先读它，再读数据字典 `references/field-dictionary.md`；两者冲突以 `task.md` 为准。

## 步骤

1. 读 `case.json` 与 `task.md`，确认表清单、结局列与分组列；不确定时按列名同义词表与类型推断决定，并把决定写进 `field_map.json`。
2. `s1_import`：表头归一（去单位、去空白、同义词映射）、类型推断、角色分配、主键对齐、left join，逐列写下使用状态。
3. `s2_clean`：严格按 `rules/cleaning.yaml#order` 执行，每一步记录行数前后、删了哪些行、分布如何变化；删除比例超过 `max_drop_fraction` 时整段标 `partial`。
4. `s3_stats`：先出结构描述量，再按 `rules/stats.yaml` 决策表选检验（student_t / welch_t / mann_whitney / anova / kruskal），报效应量与校正后的事后比较，全部写入 `stats.json`。
5. `s4_figure`：由图规格从 `stats.json` 取数渲染 `bar_error`，显著性字母由事后比较表算出的最大团生成。
6. `s5_report`：套 `rules/report.yaml`，占位符只从 `stats.json` 取数；扫描全文数字，不能在 `stats`/`clean`/`import` 找到且不在 `number_whitelist` 的，判 `partial` 并列出清单。
7. 跑 `checkpoints.py` 七检查点与 `checkpoints.verify`，写独立 `verification.json`；不过则 `status` 非 `ok`。

单入口：`python pipeline.py --case <case.json> --out <dir>`；单段重跑加 `--stage`，续跑加 `--resume`。

## 输出

- `result.json`：`case_id`、`status`（ok/partial/failed）、`sources`、`uncertainty`、`anomalies`、`change_records`、`stages`（五段状态）、`failures`、`checkpoints`、`artifacts`、`artifacts_present`、`verification`、`budget`、`recover`、`steps_file`、`steps`、`step_index`、`degradation`。
- 真实案例与步骤记录样例见 `reports/real-cases.md`；四类失败分支见 `reports/failure-branches.md` 与 `reports/failure-branches.json`。
- `<out>/verification.json`：独立九项核验与数字/单位/图/报告复算；`work/`：`field_map.json`、`import_report.json`、`clean.csv`、`clean_report.json`、`stats.json`、`figure_spec.json`、`figures/*.png|svg|pdf`、`report.md`、`report_verify.json`、`checkpoints.json`、`manifest.json`、`decisions.json`（六个决策点）、`steps.jsonl`（一行一个步骤事件）。
- 每个产物的哈希写在 `manifest.json`，`--resume` 时据此判断哪一段可以跳过。

## 失败与降级

- 表缺失或无法解析：该段 `failed`，下游标 `skipped_failed_upstream`，保留已产出的中间文件，`result.json` 写明失败原因与错误码。
- 缺 required role：`status=failed`，`error.code=E_FIELD_MISSING`，S1 `failed`，S2–S5 `skipped_failed_upstream`；不跳过该列继续。
- 单位不一致：先做字符串标准化（大小写、`μ/µ`、空白、`·`、`^`、上标、`a/b` 与 `a b-1`）；仍不同不换算，记录 `anomalies[].code=unit_mismatch` 与 uncertainty，不阻断推断、不降级 S3，`status` 仍由检查点决定。
- 工具超时：外层 kill 停滞阶段，被 kill 的运行不写 `result.json`；去掉故障重跑成功后才算数，不复用被杀运行的中间态。
- 退出码：平台路径**恒返回 0**，只要 `result.json` 写出（判分依据在文件里的 `status` / `failed_stage` / `error.code`，不在进程码）；CI 用 `--strict-exit` 才按 0/1/2 返回。
- 样本量不足（任一组 < `min_group_n: 3` 或总计 < `min_total_n: 6`）：不编 p 值，检验名记为 `insufficient`，报告只给描述统计与图，图上不标显著性字母。
- 删除比例超限：`status=partial`，`clean_report.json` 记录每步删除量与阈值，报告照实写"该步删除比例偏高"。
- 报告出现无法溯源的数字：`status=partial`，`report_verify.json` 列出 `unmatched`，不静默通过。
- 步骤间断言不通过：记录到 `steps.jsonl.assertions` 的 `ok=false` 与 `result.json#anomalies`（`step_assertion_mismatch`），阶段输出保留、下游继续；只有阶段真正无法产出或抛错才 `failed`/`skipped_failed_upstream`，不伪造成功步骤。

## Agent 介入点

链本身是确定性脚本，链内不调用模型。模型在六个决策点上读产物、改判或接受结论，每次判定都写进 `work/decisions.json`，字段固定为 `step` / `candidates` / `chosen` / `reason` / `confidence` / `decided_by`：

| 步骤 | 模型能做什么 | 改判入口 |
| --- | --- | --- |
| `role_detection` | 判定哪列是结局、哪列是分组；表头语义不清时接管 | `case.json#overrides.outcome/.group` |
| `join_key` | 多表对齐键有歧义时指定 | `case.json#overrides.key` |
| `cleaning_intensity` | 删除比例接近上限时决定放宽还是接受 | `rules/cleaning.yaml` |
| `test_selection` | 正态但方差不齐时选 Kruskal 还是 Welch ANOVA | `case.json#overrides.test` |
| `figure_fallback` | 均值±误差还是中位数，取决于分组正态性 | `rules/figure.yaml` |
| `partial_or_continue` | 看 `result.json#recover` 决定重试、降级还是接受 | 外部流程 |

`confidence` 是判据余量的映射（越靠近阈值越低），不是概率；它只提示调用方哪一步值得复核。

## 自查

- `python selftest/run_selftest.py`：三案例 × 三轮，产物哈希逐轮比对，另跑续跑分支、步骤契约、断言异常策略与四类失败/异常矩阵；默认把 canonical 报告写到包内 `selftest/selftest_report.json`（墙钟字段与解释器版本置 null，重跑字节一致，因此包内清单不变）；加 `--report <包外路径>` 可另存带墙钟计时的 live 报告。工作目录正常/异常退出都会清理，并断言包内清单未变。
- `python pipeline/contract_guard.py --case <case.json> --out <dir>`：四份契约（包、输入、结果、报告）逐条过；`RESULT_KEYS` 含 `steps_file`、`steps`。
- `python pipeline/compliance_check.py`：文件数、单文件与总量、UTF-8、二进制、SKILL.md 体积、Python 可编译。
- `python pipeline/baseline_compare.py --json <out.json> --out <dir>`：与裸基线同输入对照，输出 `gain_report.json`。
- 步骤样例与四条失败分支见 `reports/real-cases.md`（附录）与 `reports/failure-branches.md`，原始记录分别是 `work/steps.jsonl` 与 `reports/failure-branches.json`。