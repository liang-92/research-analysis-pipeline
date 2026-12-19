# 五维差距审计 — research-analysis-pipeline

本表逐条列出公开五维口径下的已有证据、缺失证据、对应文件与 `result.json` 字段。自评与包内对照只用于定位差距，不是平台评分，也不写预计分数。状态用“有证据 / 部分 / 缺失”。

| 维度 | 分值 | 已有证据 | 缺失证据 | 对应文件 | `result.json` 字段 |
| --- | ---: | --- | --- | --- | --- |
| 实际效果 | 40 | `pipeline.py` 五阶段真实运行；示例 `examples/example_case.json`：import 16→16、clean 16→15（1 异常值标记）、stats `mann_whitney_u` p=0.013986、figure 2 bars/3 格式、report 41 个数字 verified=true、五段 `ok`、checkpoints 7/7、steps 5 步/19 条断言全过、独立 `verification.json` 9/9 pass、输出 20 文件、`contract_guard` rc=0；三案例 × 三轮自测产物哈希逐轮一致。 | 图型在 bar_error/时间序列/散点/相关性热图间按规则选型；未接入平台评分；真实数据仅包内 iris/wine/concrete 等样例，外部复杂表覆盖仍有限。 | `pipeline.py`、`pipeline/s1_import.py`、`s2_clean.py`、`s3_stats.py`、`s4_figure.py`、`s5_report.py`、`pipeline/checkpoints.py`、`selftest/run_selftest.py`、`examples/example_case.json` | `case_id`、`status`、`stages`、`completed`、`checkpoints`、`artifacts`、`artifacts_present`、`steps`、`steps_file`、`step_index`、`verification`、`anomalies`、`uncertainty` |
| 使用增益 | 25 | `pipeline/baseline_compare.py` 同一 3 个 case 对照：十项自建检查表通过项 1/10 → 10/10（折算 10.0 → 100.0），人工返修 9→0 项/案（总 27→0）；明确标注“不加载 Skill 的人工流程”6 个 action/案（合计 18）vs Skill 人工核对 3 个 action/案（合计 9），自动五段 5 步；同机实测墙钟 0.99 s（人工脚本基线）vs 12.36 s（Skill 五段+核验），`steps` 12 vs 15；基线脚本本身无清洗账本、无检验依据、无溯源。 | 未做外部评审或真人耗时实验；基线是包内脚本化第二实现，不能代表所有人工操作；仅 3 个案例。 | `pipeline/baseline_compare.py`、`gain_report.json`、`RUBRIC.md`、`selftest/cases/` | `steps`、`steps_file`、`step_index`、`elapsed_seconds`、`budget`、`verification`、`checkpoints`、`anomalies` |
| 创新增益 | 15 | `steps.jsonl` 用 `step_id/parent_step` 串起 S1–S5，保留 19 条断言（I1–I5、C1–C3、S1–S4、F1–F4、R1–R3）；步骤断言不通过只记 `step_assertion_mismatch` anomaly 并继续，不降级步骤；`expected_units` 字符串先标准化，仍不一致记 `unit_mismatch` 并按 `record_and_continue` 继续推断（`verification.json#units` 复核）；独立 verification 复算行数、统计计数、图中心/区间/n、报告 41 个数字与 `report_verify`；CLD 非传递反例、别名碰撞、重复键拒绝、四类异常/失败分支均有实测。 | 独立核验仍是规则复算，不是独立统计学家审稿；单位不自动换算；只支持组间比较，不支持建模/因果推断；图型单一。 | `pipeline.py`、`pipeline/checkpoints.py`、`pipeline/common.py`、`pipeline/s1_import.py`、`pipeline/s5_report.py`、`selftest/run_cld_counterexample.py`、`reports/failure-branches.json` | `steps_file`、`steps`、`step_index`、`anomalies`、`uncertainty`、`verification`、`checkpoints`、`stages`、`failed_stage`、`error` |
| 可靠体验 | 10 | 三案例 × 三轮稳定哈希；resume 两组 `identical=True` 且 `verification.status=pass`；坏 case 仍写 `result.json` 与 `verification.json`、下游 `skipped_failed_upstream`、无假 inputs/outputs；`check_duplicate_key_refusal`、`check_alias_collision`、`check_assertion_anomaly_policy`、`check_failure_matrix`（超时/缺字段/单位不一致/样本不足）全部通过；`contract_guard.py` 四契约、`compliance_check.py` 打包阈值；`--strict-exit` 区分 0/1/2。 | 仅在 Windows 本机验证；超时分支依赖外层 1.5 s kill，被 kill 进程不写 result；未模拟网络/磁盘满损坏；resume 时 steps.jsonl 为 skipped_resume 记录，完整 19 条断言证据保留在首次完整运行产物中。 | `selftest/run_selftest.py`、`pipeline/checkpoints.py`、`pipeline/compliance_check.py`、`pipeline/contract_guard.py`、`reports/failure-branches.md`、`reports/failure-branches.json` | `verification`、`checkpoints`、`status`、`stages`、`failed_stage`、`error`、`recover`、`steps`、`steps_file`、`anomalies`、`uncertainty` |
| 生态贡献 | 10 | `SKILL.md` 给出输入契约、五阶段步骤、失败降级、Agent 介入点；`README.md`、`USAGE.md`、`LIMITS.md`、`innovation.md`、`CHANGELOG.md`、`RUBRIC.md`、`references/`、`examples/`、`reports/`、`selftest/` 可独立复跑；`compliance.json` 声明文件数与字节；`selftest/selftest_report.json` 为规范化可重复自测报告。 | 未推送 GitHub、未建公开仓库、无外部 issue/PR 或第三方采用证据；无公开 CI 徽章。 | `SKILL.md`、`README.md`、`USAGE.md`、`SUBMISSION.md`、`references/`、`examples/`、`reports/`、`compliance.json`、`selftest/selftest_report.json` | `rules`、`reproduce`、`sources`、`artifacts`、`artifacts_present`、`verification` |
| GitHub 公开链接（另加） | +5 | `GITHUB_URL.txt` 已按两行格式写入仓库地址与 `SKILL.md`；`SUBMISSION.md` 记录链接字段。 | 仓库未建、未推送、未验证公网可访问；按 0 处理，不声称已获得。 | `GITHUB_URL.txt`、`SUBMISSION.md` | 无（不写入 `result.json`） |

## 独立 `verification.json` 核验项

`pipeline.py` 五阶段结束后调用 `pipeline/checkpoints.py#verify(work, result)`，只读取落盘产物并写入 `<out>/verification.json`；`result.json#verification` 摘要记录 `path/status/checks_passed/checks_total/checks_failed`，`artifacts.verification` 指向该文件。

| 检查 id | 复算内容 |
| --- | --- |
| `artifacts` | 13 份五段产物与账本齐全 |
| `five_stages` | 顶层 `status=ok` 时五段均为 `ok`/`skipped_done` |
| `row_counts` | imported.csv 行数 = `import_report.rows_out`；clean before/after 行数；`stats.structure.n_rows` |
| `stat_counts` | `structure.counts` 求和 = descriptive n 求和；p 值范围 |
| `units` | `field_map.unit_check` 与 `stats.structure.unit_check` 一致；`policy=record_and_continue`；mismatch 时必须记录 `unit_mismatch` anomaly 且不阻断 |
| `steps_ledger` | 读取 `work/steps.jsonl`；正常路径 5 步、19 条断言全部 `ok`；resume 路径记录 `resume_reused=true` 并以 checkpoints pass 复核 |
| `figure_matches_stats` | 图上 centre/n/lower/upper 按 `error_bar.kind`（sd/iqr）逐水平复算；三格式文件存在、字节与 DPI 核对 |
| `report_recompute` | 重新读取 `stats/clean/import` 生成允许数字集，独立跑 `verify_numbers` 与 `report_verify.json` 交叉核对：`numbers_found=41`、`unmatched_count=0`、`verified=true` |
| `checkpoints_and_result` | `work/checkpoints.json` verdict 与 `result.json#checkpoints.verdict` 一致 |

## 边界与失败分支证据

| 分支/案例 | 期望 | 本次实测 |
| --- | --- | --- |
| 正常 / edge / fault 三案例 | 五段 `ok`、checkpoints pass、verification pass、三轮哈希一致 | 全部满足；示例 verification 9/9 pass、41 个数字 0 未匹配 |
| `tool_timeout` | 1.5 s kill，被 kill 无 result；重跑成功 | 满足；fallback `status=ok` |
| `missing_field` | `status=failed`、`E_FIELD_MISSING`、S1 failed、S2–S5 skipped、不伪造 IO | 满足；verification 存在且为 `incomplete`（明确列出缺失项） |
| `unit_mismatch` | `expected_units` 不同仍 `status=ok`、`anomaly=unit_mismatch`、不阻断、五段全 ok；拼写变体无 anomaly | 满足；verification `units.policy=record_and_continue` 且验证通过 |
| `insufficient_sample` | 检验名 `insufficient`，无 p/效应量 | 满足；`status=ok`，verification pass |
| 重复键/别名碰撞/断言异常策略 | 拒绝误去重、key 不被 `width` 抢占、非致命断言不降级 | 三项自测均通过 |

## 增益口径与人工流程对照

`pipeline/baseline_compare.py` 对同一份输入跑两条路径：裸基线只做最小读取、汇总、t 检验、单张 PNG 与段落；Skill 路径走 import → clean → stats → figure → report 五阶段并附带 verification。两条路径用同一张十项自建检查表，按通过项数计，不写加权总分。

| 案例 | 裸基线通过 | 本包通过 | 人工返修项 |
| --- | ---: | ---: | ---: |
| normal | 1/10 | 10/10 | 9→0 |
| edge | 1/10 | 10/10 | 9→0 |
| fault | 1/10 | 10/10 | 9→0 |
| 均值 | 1/10 | 10/10 | 9→0 |

`gain_report.json` 已标记 `comparison_kind=non-agent`（脚本基线，非真实双 Agent 臂；使用增益 0/N/A）；历史脚本对照中的不加载 Skill 的人工流程 6 个 action（读 case 定位表、推断数值/分组列、groupby 均值/SD、两组 t 检验、写段落、画 100 dpi PNG）与 Skill 人工核对 3 个 action（确认角色、接受/改判规则决策、审阅 checkpoints+verification），自动五段不计入人工步骤。本次重跑：`no_skill.total_manual_steps=18`、`skill.total_manual_steps=9`、`no_skill.total_seconds=0.99`、`skill.total_seconds=12.36`、`baseline_repairs_total=27`、`skill_repairs_total=0`、`steps` 12→15、`errors` 0→0、输出完整度 1.0→1.0。均为包内同机实测，不是平台评分，也不预测平台分数。

复跑命令（输出写到包外；PowerShell 用 `$env:TEMP` 替换 `%TEMP%`）：

```text
python pipeline.py --case examples/example_case.json --out "%TEMP%/b-v088-example"
python pipeline/checkpoints.py --work "%TEMP%/b-v088-example/work"
python pipeline/baseline_compare.py --json gain_report.json --out "%TEMP%/b-v088-baseline-work"
python selftest/run_selftest.py
python pipeline/compliance_check.py --json compliance.json
```

## 诚实声明

- 单位不一致不做自动换算：先标准化字符串，仍不同则记录 `anomalies` / `uncertainty` 并继续推断，不阻断五段；写报告时保留单位提示。
- 超时分支由外层 1.5 s 上限触发，被 kill 的运行没有 `result.json`；这不是平台超时，平台路径仍恒返回 0。
- 步骤断言失败只写 anomaly/uncertainty，不伪造成功步骤、不静默吞掉；真正无法继续的缺字段/缺表才 `failed` + 下游 `skipped_failed_upstream`。
- 加载 Skill 比朴素脚本慢（多出账本、三格式图、核验与失败回退）；收益体现为返修 9→0、可追溯与可复跑，不是机器时间更短。
- GitHub 5 分按 0 处理，未在 `RUBRIC.md` 或 `SUBMISSION.md` 中写成已获得。