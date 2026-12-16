# 真实案例：题包没有数据，按题面点名的三套 UCI 数据集自建快照

`playground task download` 取回的题包 `datasets: []`：真实输入只有 `task.md`（12,708 B）与 `challenge.json`。题面点名混凝土抗压强度、鸢尾花、葡萄酒三套 UCI 数据，于是按点名抓原始归档、逐列记录 schema，再用它们跑端到端。

这份清单放在 `reports/` 而不是附录，因为它是**字段解析的唯一依据**：字段名、单位、编码方式对不上，角色识别和检验选择就全是猜的。

## 逐列 schema

### concrete — 1030 行（UCI id 165，Concrete_Data.xls）

| field | label | unit | dtype | nulls | distinct |
| --- | --- | --- | --- | --- | --- |
| `cement` | Cement | kg/m^3 | numeric | 0 | 280 |
| `slag` | Blast Furnace Slag | kg/m^3 | numeric | 0 | 187 |
| `fly_ash` | Fly Ash | kg/m^3 | numeric | 0 | 163 |
| `water` | Water | kg/m^3 | numeric | 0 | 205 |
| `superplasticizer` | Superplasticizer | kg/m^3 | numeric | 0 | 155 |
| `coarse_agg` | Coarse Aggregate | kg/m^3 | numeric | 0 | 284 |
| `fine_agg` | Fine Aggregate | kg/m^3 | numeric | 0 | 304 |
| `age` | Age | day | numeric | 0 | 14 |
| `strength` | Concrete compressive strength | MPa | numeric | 0 | 938 |

单组数据（没有分组列），检验记为 `none`，只出描述统计。结局列 `strength`，单位 MPa。

### iris — 150 行（UCI id 53，bezdekIris.data）

| field | label | unit | dtype | nulls | distinct |
| --- | --- | --- | --- | --- | --- |
| `sepal_length` | Sepal length | cm | numeric | 0 | 35 |
| `sepal_width` | Sepal width | cm | numeric | 0 | 23 |
| `petal_length` | Petal length | cm | numeric | 0 | 43 |
| `petal_width` | Petal width | cm | numeric | 0 | 22 |
| `species` | Species | — | nominal | 0 | 3 |

结局 `petal_length`，分组 `species`（3 组，50/50/50）。清洗后 149 行（删重复 1 行），三组 n=50/50/49。

### wine — 178 行（UCI id 109，wine.data）

| field | label | unit | dtype | nulls | distinct |
| --- | --- | --- | --- | --- | --- |
| `class` | Cultivar | — | numeric（编码分组） | 0 | 3 |
| `alcohol` | Alcohol | vol% | numeric | 0 | 126 |
| `malic_acid` | Malic acid | g/L | numeric | 0 | 133 |
| `ash` | Ash | g/L | numeric | 0 | 79 |
| `alcalinity` | Alcalinity of ash | mEq/L | numeric | 0 | 63 |
| `magnesium` | Magnesium | mg/L | numeric | 0 | 53 |
| `total_phenols` | Total phenols | a.u. | numeric | 0 | 97 |
| `flavanoids` | Flavanoids | a.u. | numeric | 0 | 132 |
| `nonflavanoid_phenols` | Nonflavanoid phenols | a.u. | numeric | 0 | 39 |
| `proanthocyanins` | Proanthocyanins | a.u. | numeric | 0 | 101 |
| `color_intensity` | Color intensity | a.u. | numeric | 0 | 132 |
| `hue` | Hue | a.u. | numeric | 0 | 78 |
| `od280_od315` | OD280/OD315 | a.u. | numeric | 0 | 122 |
| `proline` | Proline | mg/L | numeric | 0 | 121 |

`class` 是 1/2/3 的编码分组，不是连续量；按编码组处理，三组 n=59/71/48。

## 列名判定的回归用例

`Petal width` 与 `petal_width` 同时存在时，主键必须是 `sample_id`，不能是任何带 width 的列。原因是 `id` 是 `width` 的子串：用 `in` 判列名会把带 width 的列全判成主键，再按它去重，150 行能删到 22 行还照常出数。

现在的判定在 `pipeline/s1_import.py#_alias_hit`：拉丁别名整词匹配（按非字母数字切词），CJK 别名才用子串（中文表头没有分隔符）。回归断言在 `selftest/run_selftest.py#check_alias_collision`，实测 `key = sample_id`。

## 运行结果（2026-12-15）

三套数据各跑一次 `pipeline.py`，`result.json`、`work/stats.json`、图与报告在同一次运行中生成。

| 案例 | `status` | 检查点 | 检验 | p | 效应量 |
| --- | --- | ---: | --- | ---: | --- |
| concrete | ok | 7/7 | none（单组） | — | — |
| iris | ok | 7/7 | Kruskal-Wallis | 7.449e-29 | ε²=0.874 |
| wine | ok | 7/7 | one-way ANOVA | 3.32e-36 | η²=0.607 |

## 复跑

从包根执行；`<case.json>` 由工作区提供（不随包、不可作为包内证据），输出写到包外目录：

```bash
python pipeline.py --case <case.json> --out <dir>
```

## 附录：步骤记录样例（case_normal）

本附录取自 `case_normal` 的一次真实运行，不是手写摘要。原始文件是 `work/steps.jsonl`，一行一个 JSON 事件；`result.json` 通过 `steps_file`、`steps`、`step_index` 指回这些步骤号。

复跑：

```bash
python pipeline.py --case selftest/cases/case_normal.json --out "%TEMP%/b-sample-steps"
```

> 下面的路径样例取自开发工作区的 `_t/sample_steps`；该目录是出包工作区产物，不随包、不可作为包内证据。复跑以上面的包外命令为准。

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