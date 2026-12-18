# 失败分支实测 — research-analysis-pipeline

四条分支都来自真实运行，原始记录在 `reports/failure-branches.json`，`all_passed=true`。命令使用包外临时目录 `%TEMP%\bohrium-failure`，不向包内写任何文件。

| 分支 | 触发方式 | 实测结果 | 降级到哪里 | 结论 |
| --- | --- | --- | --- | --- |
| 工具超时 | `PIPELINE_FAULT=stats_sleep`，外层 1.5 s 超时 | `timed_out=true`；被 kill 的运行没有 `result.json` | 杀掉停滞阶段，去掉故障重跑后 `status=ok`；不接受被杀运行的部分结果 | pass |
| 字段缺失 | `missing_field/case.json` 缺少 required role | `status=failed`，`error.code=E_FIELD_MISSING`，`failed_stage=import` | S1 `failed`，S2–S5 `skipped_failed_upstream`；仍写合法 `result.json` | pass |
| 单位不一致 | 声明 `g/L`、表头 `mg/L`，先标准化再比对，不做换算 | `status=ok`，anomaly=`unit_mismatch`，`degradation` 不存在，`test=one_way_anova`，`p` 非空，S1–S5 全 `ok`；拼写变体 `mg L-1` 无 anomaly | 记录 anomaly/uncertainty；推断路径继续，描述统计、图与报告保留 | pass |
| 样本量不足 | `case_fault.json` 的小样本 | `status=ok`，`test=insufficient`，`p=null`，`effect=null` | 保留描述统计与图，不给 p、效应量、显著性字母 | pass |

## 复跑命令

先在第 1 步生成包外夹具，再在第 2 步逐条复跑。三条命令都不写包内目录。

```bat
python selftest/make_fixtures.py --out %TEMP%\bohrium-failure
```

```bat
python pipeline.py --case %TEMP%\bohrium-failure\failure_matrix\missing_field\case.json --out %TEMP%\bohrium-failure\failure_matrix\missing_run
python pipeline.py --case %TEMP%\bohrium-failure\failure_matrix\unit_mismatch\case.json --out %TEMP%\bohrium-failure\failure_matrix\unit_run
python pipeline.py --case selftest/cases/case_fault.json --out %TEMP%\bohrium-failure\failure_matrix\insufficient_run
```

超时分支需要在外层加 1.5 s 上限并注入 `PIPELINE_FAULT=stats_sleep`；完整命令与观测值见 `reports/failure-branches.json#branches[0]`。`make_fixtures.py` 只生成 `missing_field` 与 `unit_mismatch` 两个夹具，超时与样本不足分支使用包内 `selftest/cases/` 的原始夹具。

## 断言边界

- 单位不一致不是“自动换算后继续”，也不再阻断推断：先标准化字符串（大小写、`μ/µ`、空白、`·`、`^`、上标、`a/b` 与 `a b-1`），仍不同则不换算，记录 `anomalies[].code=unit_mismatch` 与 uncertainty 后继续；包内没有可信换算表，结果需结合单位核对。
- 步骤断言不通过不直接阻断：断言 `ok=false` 与 expected/actual 保留在 `steps.jsonl.assertions`，同时写入 `result.json#anomalies`（`step_assertion_mismatch`），当前 step 输出保留、下游继续；只有阶段真正无法产出、缺表或缺字段才 `failed`，不伪造成功步骤。
- 缺字段不是“跳过该列继续”，而是 `failed`；因为 outcome 或 group 角色缺失后，后续统计已经失去解释对象。
- 超时不是“写一个 partial 结果交差”，而是杀掉进程、不承认该次运行；重跑成功后才算数。
- 样本量不足是业务上的 `insufficient`，不是运行失败；`status` 仍为 `ok`，但结果里没有 p 与效应量。

## 校验

```bash
python -c "import json;d=json.load(open('reports/failure-branches.json',encoding='utf-8'));print(d['all_passed'],[b['id'] for b in d['branches'] if b['pass']])"
```

期望输出：`True ['tool_timeout', 'missing_field', 'unit_mismatch', 'insufficient_sample']`。