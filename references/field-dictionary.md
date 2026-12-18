# 字段字典与列状态

`work/field_map.json` 是"这一列到底是什么"的唯一记录。报告与图都按它取列，不按列在文件里的位置取。改了列名或单位，先看这里。

## 结构

```json
{
  "case_id": "edge",
  "roles": {"key": "sample_id", "group": "组别", "outcome": "读数"},
  "columns": [
    {"raw_label": "读数", "key": "读数", "unit": "", "type": "numeric",
     "role": "outcome", "status": "used_as_outcome", "n_missing": 3, "n_unique": 47, "notes": []}
  ]
}
```

`columns` 里每一列都必须有 `status`；`compliance_check` 与基线评分都靠它判断"类型是否归一"。

## status 取值

| status | 含义 | 下游影响 |
| --- | --- | --- |
| `used_as_outcome` | 被选为结局列 | 缺测按行删、进描述统计与检验 |
| `used_as_group` | 被选为分组列 | 水平按自然序排序，顺序影响图与对照 |
| `used_as_key` | 被选为主键 | 参与去重与 join |
| `used_as_covariate` | 保留但不参与检验 | 只进 `clean.csv` |
| `dropped_empty` | 全空列 | 清洗第一步删除 |
| `dropped_constant` | 常数列 | 清洗第二步删除 |
| `dropped_unparsable` | 无法解析为数值的"看起来是数值"的列 | 不参与统计，notes 里写原因 |

## 类型推断

- `numeric`：去掉千分位与百分号后可整列转 float，且非缺失比例 ≥ `rules/schema.yaml#type_thresholds.numeric_min_valid_ratio`。
- `nominal`：可转字符串且唯一值数 ≤ `nominal_max_unique` 或唯一值占比低。
- `datetime`：能按 `datetime_patterns` 里的任一格式整体解析。
- `id`：唯一值数等于行数、且不是数值型结局候选。
- 判定不确定时取"更保守"的类型（宁可当 nominal，不要硬当数值）。

## 单位

- 单位从列名括号里抽：`浓度(mg/L)` → `key=浓度`、`unit=mg/L`。
- 单位只记录不换算。同一物理量出现两种单位时，`notes` 里给提示，统计按原数值做；`expected_units` 声明的单位先做字符串标准化，仍不一致时记录 anomaly/uncertainty，不阻断流程。
- 无单位列 `unit` 为空字符串，不用 null，避免下游判空分支。

## 同义词

`rules/schema.yaml#synonyms` 是列名到角色候选的映射，例如 `读数/测量值/value/response/OD600` 都可能成为结局。命中多个候选时按"角色优先级 + 唯一值形态"决定，决定过程写进 `notes`，不静默挑一个。

## 主键

- 候选键名来自 `rules/schema.yaml#key_candidates`（`sample_id`、`id`、`编号`、`样本号` 等）。
- 候选键必须在一张表内唯一；不唯一时不用它做 join，改用行号并标 `notes`。
- 两张表主键类型不一致（一侧被读成数值、一侧是字符串）时，先统一成字符串再 join，避免 `001` 与 `1` 对不上。