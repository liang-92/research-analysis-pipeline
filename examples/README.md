# 最小示例

这里的文件都是**示例**，用于说明调用方式，不是比赛评测数据。指标与结论没有参考价值。

## 文件

- `example_case.json`：最小 case 描述，单表、两组；同时声明 `output_contract`（必需字段取自 `pipeline/contract_guard.py` 的 `RESULT_KEYS`：`case_id`、`status`、`stages`、`failures`、`checkpoints`、`artifacts`、`reproduce`、`sources`、`uncertainty`、`change_records`、`steps_file`、`steps`，另列可选 `step_index`）。
- `example_data.csv`：16 行、两组的模拟读数，其中一组故意含 1 个极端值、1 行缺测。

## 运行

```bash
python pipeline.py --case examples/example_case.json --out "%TEMP%/b-example"
python pipeline/contract_guard.py --case examples/example_case.json --out "%TEMP%/b-example"
```

预期：`pipeline.py` 退出码 0，五段 `ok`，检查点 `pass`；16 行读入、缺测删 1 行后可用 15 行；control 组 n=8 且含 1 个被标记未删的极端值（78.5）因此按中位数汇总，treated 组 n=7 按均值汇总；因有一组非正态，整图改用中位数与四分位距；图在 `work/figures/example_bar_error.png`。随后 `contract_guard.py` 退出码 0：包、输入、结果（按 `RESULT_KEYS` 的 12 个必需字段与 `stages` 五段状态检查，与 `example_case.json#output_contract` 声明一致）与报告四份契约全过。

## 换成自己的数据

复制 `example_case.json`，把 `tables` 改成自己的表路径，`case_id` 改成自己的标识即可。列名不必改——`rules/schema.yaml` 的同义词表会把常见中文列名映射到结局与分组；映射结果看 `work/field_map.json`。