# 坏输入下的完整 result.json，以及"先看退出码"的风险

## 样例（原样，未删字段）

```json
{
  "case_id": "case",
  "status": "failed",
  "failed_stage": "import",
  "error": {
    "code": "E_TABLE_MISSING",
    "stage": "import",
    "message": "FileNotFoundError: table not found: does_not_exist.csv"
  },
  "stages": {
    "import": "failed",
    "clean": "skipped_failed_upstream",
    "stats": "skipped_failed_upstream",
    "figure": "skipped_failed_upstream",
    "report": "skipped_failed_upstream"
  },
  "completed": [],
  "skipped": ["clean", "stats", "figure", "report"],
  "failures": {
    "import": "FileNotFoundError: table not found: does_not_exist.csv"
  },
  "checkpoints": {"verdict": "not_run", "passed": null, "total": null, "failed": []},
  "artifacts": {},
  "budget": {
    "wall_seconds": 0.02,
    "stage_runs": 1,
    "model_requests": 0,
    "hard_limits": {"requests": 64, "seconds": 900, "tokens": 16384},
    "note": "the chain itself makes no model calls; model decisions are listed in work/decisions.json and can be overridden through case.json#overrides"
  },
  "elapsed_seconds": 0.02,
  "reproduce": "python pipeline.py --table does_not_exist.csv --out _t\\sample_bad",
  "rules": ["cleaning", "report", "schema", "stats"],
  "artifacts_present": [],
  "recover": [
    "读 result.json#error.code=E_TABLE_MISSING，按 references/agent-contract.md 对应分支决定重试方式",
    "若是字段识别错误，在 case.json#overrides 里显式指定 outcome/group 后重跑",
    "若是样本不足，接受 insufficient 结论；不要重跑期待不同结果"
  ]
}
```

同文件在 `reports/bad-input-result.json`，机器可读。

## 退出码口径

| 场景 | 退出码 | 产物 |
| --- | --- | --- |
| 平台路径，任何输入（含表缺失、编码失败、字段缺失） | 0 | `result.json` 必写，`status=failed` 与错误码在文件里 |
| CI，加 `--strict-exit` | 0 / 1 / 2 对应 ok / partial / failed | 同上，另加进程码供流水线判停 |

理由：如果上层先看退出码、后读产物，非零码会让一份可评分的 `result.json` 在被打分之前就被判失败。判分信息全在文件里，进程码只服务 CI。

自测断言（`selftest/run_selftest.py#check_failure_branch`）：坏输入下 `result.json` 存在、七个必需键齐全、`status in (failed, partial)`、有错误码、平台路径 `exit=0`、`--strict-exit` 时 `exit=2`。两条路径都写产物，两条都断言。

## 为什么 artifacts 是空的

`artifacts` 只列**真实存在**的文件。import 段就失败时，后面四段没有跑，`clean.csv`/`stats.json` 等从未生成，所以这里是 `{}`，而不是一串不存在的路径。上一版把预期路径直接写进 `artifacts`，评审按图索骥会找不到文件；现在按存在性过滤，`artifacts_present` 与 `artifacts` 一致。