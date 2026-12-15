# 步骤记录样例 — research-analysis-pipeline

本文件取自 `case_normal` 的一次真实运行，不是手写摘要。原始文件是 `work/steps.jsonl`，一行一个 JSON 事件；`result.json` 通过 `steps_file`、`steps`、`step_index` 指回这些步骤号。

复跑：

```bash
python pipeline.py --case selftest/cases/case_normal.json --out _t/sample_steps
```

## 五步轨迹

| 步骤 | 阶段 | 输入 | 输出 | 断言 | 状态 |
| --- | --- | --- | --- | --- | --- |
| S1 | import | `normal_samples.csv`、`normal_measures.csv` | `imported.csv`、`field_map.json`、`import_report.json` | I1–I5，5/5 | ok |
| S2 | clean | `imported.csv` | `clean.csv`、`clean_report.json` | C1–C3，3/3 | ok |
| S3 | stats | `clean.csv` | `stats.json` | S1–S4，4/4 | ok |
| S4 | figure | `stats.json` | `figure_spec.json`、`figure_report.json`、`figures/*` | F1–F4，4/4 | ok |
| S5 | report | `stats.json`、`clean_report.json`、`import_report.json`、`figure_spec.json` | `report.md`、`report_verify.json` | R1–R3，3/3 | ok |

`result.json#steps` 为 5，`result.json#step_index` 给出 `S1`–`S5` 的 stage、status、assertion 通过数；`artifacts.steps` 指向 `work/steps.jsonl`。

## 单行原始记录

下面这一行是 S3 在 `work/steps.jsonl` 中的原样内容，未改字段、未补内容：

```json
{"case_id": "normal", "step_id": "S3", "parent_step": "S2", "stage": "stats", "tool": "pipeline/stats", "status": "ok", "attempts": [{"attempt": 1, "status": "ok", "seconds": 0.044, "error": null}], "inputs": [{"path": "_t\\sample_steps\\work\\clean.csv"}], "outputs": [{"path": "_t\\sample_steps\\work\\stats.json", "bytes": 4096, "sha256": "900c37802074486fbc72769a04066a0c317b10ed7a4477bec71a79c80547a8d6"}], "assertions": [{"id": "S1", "ok": true, "expected": 24, "actual": 24, "note": "stats.structure.n_rows vs clean.csv"}, {"id": "S2", "ok": true, "expected": 24, "actual": 24, "note": "sum of per-level counts vs non-missing outcome rows"}, {"id": "S3", "ok": true, "expected": 24, "actual": 24, "note": "descriptive n sum vs structure counts"}, {"id": "S4", "ok": true, "expected": "p in [0,1] or null", "actual": 0.00754125, "note": "p-value range"}], "error": null, "fallback": null, "started_at": "2026-12-15T05:03:21+00:00", "ended_at": "2026-12-15T05:03:21+00:00", "seconds": 0.044}
```

## 断言链

- **I1**：`import_report.rows_out` 等于 `imported.csv` 实际行数 24。
- **C1 / C2**：清洗前后行数分别等于 `imported.csv` 与 `clean.csv` 的 24 行。
- **S1**：`stats.structure.n_rows` 等于 `clean.csv` 行数。
- **S2 / S3**：各组 counts 之和、descriptive n 之和都等于 24。
- **F2**：图 n 之和等于 stats n 之和 24。
- **R2 / R3**：报告 40 个数字全部可溯源到 stats / clean / import，数字数大于 0。

## 失败与重试的记法

- 重试不新增 step，写在同一 step 的 `attempts` 列表：`clean_once` 故障 + `--retries 1` 时，S2 的 `attempts` 长度为 2，第一次 `RuntimeError: injected transient failure`，第二次 ok。
- 单位不一致时 S3 的 `status=degraded`，`assertions` 中 S5 记录“单位不一致必须 `insufficient` 且无效应量”，`fallback` 写 `E_UNIT_MISMATCH`。
- 缺字段时 S1 `status=failed`，S2–S5 为 `skipped_failed_upstream`，`error.code=E_FIELD_MISSING`。
- 超时被 kill 的运行不写 `result.json`；无故障重跑后 S1–S5 全部重新记录，不复用被杀运行的中间态。

## 校验

```bash
python -c "import json;d=json.load(open('result.json',encoding='utf-8'));print(d['steps'][0]['step_id'],len(d['step_index']),all(s['assertions_passed']==s['assertions_total'] for s in d['steps']))"
```

期望输出：`S1 5 True`。