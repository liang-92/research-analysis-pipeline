# 七个检查点

检查点是"这份结果能不能交"的判定线。全部 `pass` 时 `result.json` 的 `status` 才允许是 `ok`；任一 `fail` 时 `status` 为 `partial` 或 `failed`，并把不过的那条写进 `checkpoints.json#failed`。

`checkpoints.json` 每项结构：

```json
{"id": "missing", "title": "...", "status": "pass|fail", "severity": "P1", "evidence": {...}}
```

## 1. missing — 缺失结局已按规则删除并计数

- 判定：清洗后的数据里结局列无缺失；`clean_report.json` 记录的删除数与前后行数差一致；删除比例不超过 `max_drop_fraction`。
- 失败意味着：报告里的 n 与数据对不上，或删得太多却没说。

## 2. outliers — 异常值被标记保留，计数与报告一致

- 判定：`clean.csv` 的 `outlier_flag` 计数、`clean_report.json#outliers.flagged`、报告正文里的数字三者一致；清洗动作必须是 `flag`（不删除）。
- 失败意味着：异常值被悄悄删了，或报告写的数量与实际标记数不同。

## 3. duplicates — 重复键与重复行均已去除

- 判定：清洗后主键无重复、整行无完全重复；两步删除量都有记录。
- 失败意味着：同一观测被算了两遍，n 虚高。

## 4. assumptions — 正态性与方差齐性都有明确结论

- 判定：每个水平都有 `normal` 布尔值（样本不足时记 `false` 并附 note 也算有结论）；两组以上时 `levene` 存在；`rationale` 非空。
- 失败意味着：检验是"凭感觉选的"，没有可复查的依据。

## 5. figure_matches_stats — 图上的每个数值都等于 stats.json 里的对应值

- 判定：按图规格自己的汇总口径（全图 `sd` 或全图 `iqr`）逐组比对 `figure_spec.json#values` 与 `stats.json#descriptive`，差值必须为 0；条数必须相等。
- 失败意味着：图和表各说各话——这是最容易被读者发现、也最伤可信度的一类错。

## 6. reproducible — 五段都有清单记录，输出哈希与记录一致

- 判定：`manifest.json` 里五段都是 `ok`；每条输出文件的 sha256 与磁盘现状一致；文件都在。
- 失败意味着：交付的产物不是这套规则跑出来的，或中途被改过。

## 7. field_coverage — 每列都有状态，关键角色都分配到了

- 判定：`field_map.json` 的每列都有 `status`；`outcome` 与 `group` 都已分配（无分组任务除外）。
- 失败意味着：有列被默默丢弃，或结局/分组没识别出来却照常跑完了。

## 严重度

- `P1`：影响结论正确性或可复现性，必须清零才允许 `status=ok`。
- 本包没有 `P0` 级检查点：能触发 `P0` 的问题（表读不进来、图渲染失败）会直接让某一段 `failed`，不会走到检查点这一步。