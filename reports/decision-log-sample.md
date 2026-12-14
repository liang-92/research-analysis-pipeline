# 决策日志样例：模型在这六个点上介入

链本身是确定性脚本（`model_calls_in_chain = 0`）。"多步骤 Agent"的落点不在链内有几次模型调用，而在**谁在哪一步做判断、判断依据是什么、判错了怎么退**。`work/decisions.json` 把这件事写成可核对的记录，字段固定为 `step` / `candidates` / `chosen` / `reason` / `confidence` / `decided_by`。

下面是 iris 真实案例的一次实际记录（`_t/probe_decisions/work/decisions.json`，未改数字）：

| 步骤 | 候选 | 选定 | 理由 | 置信度 | 谁定的 |
| --- | --- | --- | --- | --- | --- |
| role_detection | outcome 候选 6 列 / group 候选 4 列 | outcome=`petal length`，group=`species` | case.json#overrides 指定 | 1.00 | override |
| join_key | 8 个 id/nominal 列 | 空（单表直通） | 无可作主键的列 | 0.80 | rule |
| cleaning_intensity | 全跑 / 跳过异常值 / 放宽上限 | 按 `cleaning.yaml#order` 全跑 | 删除合计 0.0067，账本 7 条，未触及 `max_drop_fraction` | 0.90 | rule |
| test_selection | student_t / welch_t / mann_whitney / anova / kruskal_wallis / insufficient | kruskal_wallis | 正态但方差不齐（Levene p=4.95e-08），转 Kruskal；Welch ANOVA 同样可辩护 | 0.70 | rule |
| figure_fallback | mean_sd / median_iqr | mean_sd | 各组近似正态，保留均值与 95% CI | 0.95 | rule |
| partial_or_continue | ok / partial / failed | ok | 五段完成且七项检查点全过 | 1.00 | rule |

## 怎么读这张表

`decided_by = override` 表示有人显式指定（这里来自案例作者的 `case.json`，也可以来自模型）；`rule` 表示本轮没人介入，规则直接命中。两者都留痕，评审不需要猜哪一步是"模型拍的"。

`confidence` 是判据余量的映射，不是概率：越靠近阈值越低。`test_selection` 只有 0.70，因为 iris 的形态是"正态 + 方差不齐"，Kruskal 与 Welch ANOVA 都站得住，规则选了前者但理由不是唯一的——这一条正是模型值得复核的地方。反过来 `partial_or_continue` 是 1.00，因为七项检查点全过，没有判断空间。

## 模型真正能改的四件事

1. 表头语义不清（`Petal width` 这种），在 `case.json#overrides` 里指定 outcome/group，然后 `--resume` 重跑受影响段。
2. 看到 `test_selection` 的 `confidence` 偏低时，强制指定 `--overrides.test`，但必须把理由写进报告（`rationale` 会记）。
3. 删除比例逼近 `max_drop_fraction` 时，决定接受 `partial` 还是放宽上限重跑；两种都留下 `clean_report.json` 的账本。
4. 失败后读 `result.json#recover`，区分"重试有用"（编码/路径）与"重试无用"（样本不足、数据本身没有分组）。

这四处都不是脚本能替的：脚本只负责在给定选择下算对，选择本身要有人负责。

## 复跑

```bash
cd research-analysis-pipeline
python pipeline.py --case ../_real/cases/iris/case.json --out _t/probe_decisions
python -c "import json;print(json.load(open('_t/probe_decisions/work/decisions.json',encoding='utf-8'))['decisions'])"
```

日志由 `pipeline.py#_decision_log` 在五段跑完后统一生成，所以失败跑也有记录（`partial_or_continue` 会写 `failed` 与失败段名）。生成后同步刷新 `manifest.json` 里该文件的哈希，`--resume` 不会把它当成脏产物。