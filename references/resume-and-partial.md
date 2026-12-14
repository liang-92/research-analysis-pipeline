# 续跑、partial 与失败语义

流水线只有三种终态：`ok`、`partial`、`failed`。三者差别不是"跑没跑完"，而是"跑完了能不能交"。

## 段状态

| 状态 | 含义 |
| --- | --- |
| `ok` | 该段产物齐全且自检通过 |
| `partial` | 产物有，但触发了降级条件（删除比例超限、报告数字未全溯源等） |
| `failed` | 该段抛异常，产物不完整 |
| `skipped_failed_upstream` | 上游 `failed`，本段没跑 |
| `skipped` | `--resume` 判定上游产物未变且本段产物哈希一致，跳过 |

顶层 `status`：全 `ok` → `ok`；有 `failed` 但后续仍有产物 → `partial`；首段就 `failed` → `failed`（`result.json` 照写，进程码仍为 0，除非加 `--strict-exit`）。

## manifest 与续跑

`work/manifest.json` 每段一条：

```json
{"stage": "stats", "status": "ok", "inputs": [{"path": "...", "sha256": "..."}],
 "outputs": [{"path": "...", "sha256": "..."}], "rows_in": 24, "rows_out": 24, "seconds": 0.02}
```

`--resume` 的判定顺序：

1. 该段在 manifest 里有记录且 `status == ok`；
2. 该段所有输出文件存在，且 sha256 与记录一致；
3. 上游段的输出哈希没有变化。

三条都成立才跳过。任一条不成立就重跑该段并覆盖其输出，同时把下游段标 `skipped`（等它们各自被调用时再判断）。

这条规则的用意：手工改过 `work/` 里的文件后，续跑不会"带着被改过的中间产物往下走"，而是从最靠前的失效段重算。

## 什么情况判 partial

- 清洗某一步删除比例超过 `max_drop_fraction`（默认 0.5）。
- 报告里有数字既不在 `stats`/`clean`/`import` 文档中，也不在 `number_whitelist` 里。
- 事后比较对数超过 `max_comparisons`（默认 20），该块标 `skipped`。

这三种情况都保留产物、照实写、由使用者决定要不要接受，而不是抛异常或静默通过。

## 什么情况判 failed

- 输入表不存在、编码三种回退全失败、必需列全缺失、渲染抛异常。
- 失败时段内已产出的文件保留（便于定位），`result.json#failures` 写明 `stage`、异常类型与消息，`artifacts` 里仍列出已有产物路径。

## 自测覆盖

`selftest/run_selftest.py` 的 `failure_branch` 项专门测这条路径：给一个不存在的表，要求 `status` 非 `ok`、`failures` 非空、下游被标记、已有产物保留。`check_resume` 项要求续跑后产物与首跑逐字节相同。