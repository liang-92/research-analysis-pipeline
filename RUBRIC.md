# RUBRIC 覆盖矩阵 — research-analysis-pipeline

本表只回答“题面五个维度各自被什么证据覆盖”，不写自评分、不写预计分数。状态只用“覆盖 / 部分 / 未覆盖”。

| 维度 | 分值 | 本包证据 | 状态 |
| --- | ---: | --- | --- |
| 实际效果 | 40 | `pipeline.py` 五阶段真实运行，`result.json` 写 `status`、`stages`、`completed`、`artifacts`、`steps_file`、`steps`、`step_index`；同一运行产出 `work/imported.csv`、`clean.csv`、`stats.json`、`figure_spec.json`、`report.md`、`report_verify.json` 与矢量/位图。正常案例 `status=ok`，5 个 step 的 19 条断言全过。 | 覆盖 |
| 使用增益 | 25 | 同一输入、同一张十项自建检查表，裸基线 1/10 项通过、本包 10/10 项通过；人工返修 9 项 → 0 项；normal / edge / fault 均按项数计；本次冻结复跑 wall clock 2.92 s / 35.70 s，steps 12 / 15，errors 0 / 0，输出完整度 1.0 / 1.0。基线是包内 `pipeline/baseline_compare.py` 的朴素第二实现，不是外部评审；包内自建检查表折算，不是平台评分，也不预测平台分数。 | 覆盖 |
| 创新增益 | 15 | `step_id` / `parent_step` 串起 S1–S5，`result.json` 可按步骤号回指；步骤间有 I1–I5、C1–C3、S1–S4、F1–F4、R1–R3 共 19 条断言，数量级或单位不通过就停；单位不一致阻断推断检验，缺字段阻断下游，四类失败均有实测记录。 | 覆盖 |
| 可靠体验 | 10 | `contract_guard.py` 校验四份契约；`selftest/run_selftest.py` 输出 `verdict=pass`，三案例×三轮哈希一致，resume 两组 `identical=True`；`reports/failure-branches.json` 四条边 `pass=true`、`all_passed=true`；平台路径退出码恒 0，`--strict-exit` 才按 0/1/2 返回。 | 覆盖 |
| 生态贡献 | 10 | `SKILL.md` 给出五阶段契约、输入输出、失败与降级、复跑命令；`RUBRIC.md` 为逐行矩阵；`USAGE.md`、`README.md`、`references/` 与 `examples/` 可直接照做；`reports/real-cases.md` 记录 iris / wine / concrete 的真实结果。 | 覆盖 |
| GitHub 公开链接（另加） | +5 | `GITHUB_URL.txt` 已按两行格式写入仓库地址与 `SKILL.md`；仓库未推送、未建仓、未验证可访问。 | 未覆盖 |

## 增益口径

`pipeline/baseline_compare.py` 对同一份输入跑两条路径：裸基线只做最小读取与汇总，Skill 路径走 import → clean → stats → figure → report 五阶段。两条路径用同一张十项自建检查表，按通过项数计，不写加权总分。

| 案例 | 裸基线通过 | 本包通过 | 人工返修项 |
| --- | ---: | ---: | ---: |
| normal | 1/10 | 10/10 | 9→0 |
| edge | 1/10 | 10/10 | 9→0 |
| fault | 1/10 | 10/10 | 9→0 |
| 均值 | 1/10 | 10/10 | 9→0 |

脚本同时写入 `gain_report.json#metrics`：steps 12 / 15，errors 0 / 0，输出完整度均值 1.0 / 1.0，wall seconds 2.92 / 35.70；这些是包内自建检查表的折算，不是平台评分，也不预测平台分数。

复跑命令：

```bash
python pipeline/baseline_compare.py --json "%TEMP%/b-gain/skill-gain.json" --out "%TEMP%/b-gain/out"
```

运行目录的旧 `skill-gain.json` 是历史产物，不随包、不可作为包内证据；本表按 `gain_report.json` 的逐项布尔重算。

## 可核验产物

| 文件 | 内容 | 核验方式 |
| --- | --- | --- |
| `work/steps.jsonl` | 一行一个步骤事件：`step_id`、`parent_step`、`stage`、`tool`、`status`、`attempts`、`inputs`、`outputs`、`assertions`、`error`、`fallback`、时间戳 | `result.json#steps_file` 指向；`result.json#step_index` 给出每步断言通过数 |
| `reports/real-cases.md`（附录） | `case_normal` 五步轨迹与 S3 原样记录 | 对照 `work/steps.jsonl` 与 `result.json#step_index` |
| `reports/failure-branches.json` | 四条失败分支的命令、观测、降级结果、`pass` | `all_passed=true`；逐条 `pass=true` |
| `reports/failure-branches.md` | 四条分支的人读表与复跑命令 | 与 JSON 逐条对照 |
| `python selftest/run_selftest.py` 输出 | 三案例×三轮、resume、steps 契约、失败矩阵、包内清单未变 | `verdict=pass`；canonical 报告在 `selftest/selftest_report.json`，`--report` 可写包外 live 报告 |

## 边界

- 裸基线是包内对照，不是外部评审；同一张十项自建检查表，裸基线 1/10 项通过、本包 10/10 项通过，人工返修 9 项 → 0 项。包内自建检查表折算，不是平台评分，也不预测平台分数；steps / errors / 完整度 / wall seconds 见 `gain_report.json#metrics`。
- 单位不一致不做换算，直接阻断推断检验；这是保守策略，不是“自动修复”。
- 超时分支由外层 1.5 s 上限触发，被 kill 的运行没有 `result.json`；这不是平台超时，平台路径仍恒返回 0。
- GitHub 5 分按 0 处理，未在 `RUBRIC.md` 或 `SUBMISSION.md` 中写成已获得。