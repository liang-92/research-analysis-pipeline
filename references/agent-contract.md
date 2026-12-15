# 调用方契约：决策点、错误码、恢复方式、预算

这份文档写给"调用本包的 Agent"看，不是写给用户看的。它回答四个问题：模型在哪些地方做决策、失败时拿到什么、拿到之后怎么恢复、花掉多少预算。

## 一、模型在哪些点做决策

本包的执行层是确定性的：同样的输入、同样的规则，输出逐字节相同。模型不做数值决策，只做五个"要不要覆盖规则"的决策：

| 决策点 | 默认行为 | 模型可做什么 | 覆盖方式 |
| --- | --- | --- | --- |
| 结局列识别 | 按 `rules/schema.yaml` 同义词 + 类型推断 | 识别错时显式指定 | `case.json#overrides.outcome` |
| 分组列识别 | 同上 | 识别错时显式指定 | `case.json#overrides.group` |
| 检验方法 | 按 `rules/stats.yaml` 决策表 | 有文献依据时钉死 | `case.json#overrides.test`（仅 student_t / welch_t / mann_whitney_u） |
| 是否接受 `insufficient` | 自动降级为描述统计 | 不该覆盖；覆盖只会编出 p 值 | 无（刻意不提供） |
| 是否在 `partial` 后继续 | 自动停在该段 | 读 `error.code` 决定重试或放弃 | `--resume` 或改输入重跑 |

每次覆盖都写进 `work/decisions.json` 与 `work/import_report.json#overrides`，报告里的措辞也会跟着变——钉死检验时，报告写"检验方法由调用方指定"，不写成"数据支持该检验"。

## 二、失败时拿到什么

无论失败发生在哪一步，`/app/output/result.json` 一定存在，且有固定字段：

```json
{"case_id": "...", "status": "failed", "failed_stage": "import",
 "error": {"code": "E_TABLE_MISSING", "stage": "import", "message": "FileNotFoundError: ..."},
 "stages": {"import": "failed", "clean": "skipped_failed_upstream", "...": "..."},
 "completed": [], "skipped": ["clean", "stats", "figure", "report"],
 "failures": {"import": "..."}, "checkpoints": {"verdict": "not_run"},
 "sources": [{"kind": "table", "path": "...", "sha256": "..."}],
 "uncertainty": [{"code": "partial", "detail": "..."}],
 "change_records": [{"step": "drop_missing_outcome", "rows_removed": 1}],
 "artifacts": {}, "budget": {"wall_seconds": 0.02, "stage_runs": 1, "model_requests": 0,
 "tokens_per_response": 0, "hard_limits": {"requests": 64, "seconds": 900, "tokens": 16384}},
 "elapsed_seconds": 0.02, "rules": ["cleaning", "report", "schema", "stats"]}
```

退出码：平台路径恒为 `0`，只要 `result.json` 写出；`--strict-exit` 时才是 `0` = ok、`1` = partial、`2` = failed。评分依据始终是 `result.json` 里的 `status` / `failed_stage` / `error.code`，不是进程码。

## 三、错误码与恢复

| code | 含义 | 恢复动作 |
| --- | --- | --- |
| `E_TABLE_MISSING` | 表路径解析不到 | 检查 `case.json` 路径是否相对 case 目录；确认表已随提交上传 |
| `E_NO_TABLE` | 没有给表 | 传 `--table` 或修正 `case.json#tables` |
| `E_ENCODING` | UTF-8 / UTF-8-SIG / GBK 三种回退都失败 | 转码后重试；不要改阈值绕过 |
| `E_FIELD_MISSING` | 必需的列全缺 | 用 `overrides.outcome` / `overrides.group` 显式指定，或确认表选错 |
| `E_STAGE_ABORT` | 某段主动硬停（如缺必需角色） | 读 `failures` 的具体段，按 `import_report.json` 的 `missing` 修输入 |
| `E_STAGE_FAILED` | 其它异常 | 读 `error.message`；同样输入重跑结果相同，重试前先改输入 |

`result.json#recover` 在失败时给出针对该次失败的三条建议，按顺序尝试即可。

## 四、预算记账

- `budget.wall_seconds`：本次运行的墙钟时间（含出图与数字核对）。
- `budget.stage_runs`：本次实际执行的段数。`--resume` 后如果五段都能跳过，该值为 0。
- `budget.model_requests`：固定为 0——执行层不调用模型。模型请求发生在"调用本包"这一层，由平台计入。
- `budget.hard_limits`：平台硬预算（64 请求 / 900 秒 / 16384 tokens），写进结果便于对照。

实测（三案例，Windows，Python 3.13）：单案例全链 0.74 s（normal）、1.12 s（edge）；`--resume` 全跳过 0.05 s / 0.04 s，`stage_runs=0`。900 秒预算下余量充足，瓶颈不在计算而在输入质量。