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