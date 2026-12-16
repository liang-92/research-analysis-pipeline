# 提交说明

版本：提交版 v0.8.5（对应代码版本 0.2.5，2026-12-16 冻结）；50 个文件，合计 327238 字节（319.6 KB）。

## 一、好任务

题面要的不是“能跑出一个 p 值的脚本”，而是“一份别人能拿去核对的分析”。差别在举证责任：前者只要能跑通，后者要回答“这行数据为什么被删”“为什么用 Welch”“报告里的 0.0148 从哪来”“失败时停在哪一步”。通用 Agent 的答案常常停在对话里；本题要求把过程落成文件，并能按步骤号回指。

## 二、好作品

五段流水线，每段一个 `step_id`：`S1 import → S2 clean → S3 stats → S4 figure → S5 report`。

**步骤账本。** 每次运行写 `work/steps.jsonl`，一行一个 JSON 事件，字段含 `step_id`、`parent_step`、`stage`、`tool`、`status`、`attempts`、`inputs`、`outputs`、`assertions`、`error`、`fallback`、时间戳。`result.json` 通过 `steps_file`、`steps`、`step_index` 指回步骤号。重试不新增 step，写在同一 step 的 `attempts` 列表。

**步骤间断言。** 共 19 条：import 的 I1–I5、clean 的 C1–C3、stats 的 S1–S4、figure 的 F1–F4、report 的 R1–R3。上一步的关键量被下一步消费时校验数量级与单位；断言失败不重试、不静默继续，当前 step 记 `failed`，下游记 `skipped_failed_upstream`。

**失败分支真的跑过。** 四类各一条实测：工具超时（1.5 s kill，被杀运行无 `result.json`，无故障重跑 `ok`）、字段缺失（`status=failed`、`E_FIELD_MISSING`、S1 failed、S2–S5 skipped）、单位不一致（`status=partial`、`E_UNIT_MISMATCH`、`test=insufficient`、`p=null`、S3 degraded）、样本量不足（`status=ok`、`test=insufficient`、无 p、无效应量）。原始记录在 `reports/failure-branches.json`，四条 `pass=true`、`all_passed=true`。

**规则外置。** `rules/*.yaml` 管清洗顺序、检验选择、报告模板与字段字典；代码只执行规则并记账。`contract_guard.py` 校验包、输入、结果、报告四份契约，`RESULT_KEYS` 已含 `steps_file`、`steps`，`STAGE_STATES` 已含 `degraded`、`skipped_resume`。

**打包收口。** 50 个文本文件，正好顶到平台上限；`RUBRIC.md`、`reports/failure-branches.md` 承担索引与失败分支，步骤样例并入 `reports/real-cases.md` 附录，未增加文件数；`examples/example_case.json` 携带 `output_contract`，`selftest/selftest_report.json` 留存最终版本的自测报告。

## 三、好效果

本机 2026-12-15 实测，数字取自包内文件：

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 正常案例 | `status=ok`，5 个 step，19/19 断言通过 | `result.json#step_index`、`reports/real-cases.md`（附录：步骤记录样例） |
| 单位不一致 | `status=partial`，S3 `degraded`，`test=insufficient`，`p=null`，`effect=null` | `reports/failure-branches.json#unit_mismatch` |
| 缺字段 | `status=failed`，`E_FIELD_MISSING`，S1 failed，S2–S5 skipped | 同上 `#missing_field` |
| 工具超时 | 1.5 s 超时，`timed_out=true`，被杀运行无 `result.json`；重跑 `ok` | 同上 `#tool_timeout` |
| 样本不足 | `status=ok`，`test=insufficient`，无 p、无效应量 | 同上 `#insufficient_sample` |
| 全量自测 | `verdict=pass`；三案例×三轮哈希一致；resume 两组 `identical=True`；`steps_contract=True`；`failure_matrix=True`；`package_unchanged=True` | `selftest/selftest_report.json`（默认运行落盘的 canonical 报告） |
| 示例契约 | `examples/example_case.json` 声明 `output_contract`；示例运行后 `contract_guard.py` rc=0 | `examples/README.md`、`examples/example_case.json#output_contract` |
| 真实案例 | iris Kruskal `p=7.449e-29`、`ε²=0.874`；wine one-way ANOVA `p=3.32e-36`（n=59/71/48）；concrete 单组不做检验；三案例 7/7 检查点 | `reports/real-cases.md` |

加载 / 不加载对照（辅助证据，不是外部评审）：同一输入、同一张十项自建检查表，裸基线 1/10 项通过、本包 10/10 项通过，人工返修 9 项 → 0 项；包内自建检查表折算，不是平台评分，也不预测平台分数。normal / edge / fault 三案例均按项数计；本次冻结复跑 wall clock 2.92 s / 35.70 s，steps 12 / 15，errors 0 / 0，输出完整度 1.0 / 1.0（见 `gain_report.json#metrics`）。主证据是上面的步骤账本、19 条断言与四条失败分支。

## 附：真话部分

- 只出一种图型 `bar_error`，复杂图型不在本包能力内。
- 效应量没有置信区间。
- 单位不一致不自动换算，直接阻断推断检验。
- 组数超过 8 时显著性字母会变成双字母。
- 墙钟比裸基线慢约 10 倍，多出的时间花在清洗记账、断言、出图与数字闸门上。
- GitHub 公开链接另加 5 分：`GITHUB_URL.txt` 已按两行格式写入，但仓库未推送、未建仓、未验证可访问，按 0 分处理。