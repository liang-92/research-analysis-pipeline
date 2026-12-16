# 使用说明

## 0. 环境

```bash
python --version          # 3.13 验证过
pip install -r requirements.txt
```

`--out` 必须指向包外目录（例如 `%TEMP%/b-run`）；包内出现 `_t/`、`_tmp/`、`work/` 或 `__pycache__/` 会被合规检查判 P0。

## 1. 准备 case.json

```json
{
  "case_id": "exp_2026_12",
  "tables": [
    {"path": "samples.csv", "role": "main"},
    {"path": "measures.csv", "role": "aux"}
  ]
}
```

要点：

- 路径相对 `case.json` 所在目录，不是相对当前工作目录。
- 主表放第一张；附表通过主键 join 进来，不要求行数一致。
- 不需要指定哪列是结局、哪列是分组：`rules/schema.yaml` 的同义词表与类型推断会决定，并把决定写进 `field_map.json`。
- 想让某列强制当结局，在该列名里带上 `outcome`（例如 `outcome_value`），或直接改同义词表。

## 2. 跑全链

```bash
python pipeline.py --case path/to/case.json --out out/run1
```

输出 `out/run1/result.json`：

```json
{"case_id": "exp_2026_12", "status": "ok",
 "stages": {"import": "ok", "clean": "ok", "stats": "ok", "figure": "ok", "report": "ok"},
 "checkpoints": {"verdict": "pass", "passed": 7, "total": 7},
 "artifacts": {"report": ".../report.md", "stats": ".../stats.json", "...": "..."},
 "reproduce": "python pipeline.py --case path/to/case.json --out out/run1"}
```

## 3. 只跑一段

```bash
python pipeline.py --case path/to/case.json --out out/run1 --stage stats
```

单段要求上游产物已存在；缺了会直接说缺哪个文件，而不是从头再跑。

## 4. 续跑

```bash
python pipeline.py --case path/to/case.json --out out/run1 --resume
```

`--resume` 按 `manifest.json` 里记录的输出哈希判断：产物在且哈希一致就跳过该段，不一致就重跑该段并覆盖。适合调试第 4、5 段时不想每次重算统计。

## 5. 单独核对

```bash
python pipeline/contract_guard.py --case path/to/case.json --out out/run1 --json out/contracts.json
python pipeline/compliance_check.py --json compliance.json
python selftest/run_selftest.py
python pipeline/baseline_compare.py --json gain_report.json
```

`contract_guard` 检查四份契约，任一不过退出码为 1；`compliance_check` 扫打包面，包内出现 `_t/`、`_tmp/`、`work/` 或 `__pycache__/` 直接判 P0，不再跳过。`selftest/run_selftest.py` 默认把 canonical 报告写到包内 `selftest/selftest_report.json`（墙钟字段置 null，重跑字节一致）；加 `--report <包外路径>` 写带计时的 live 报告。

## 6. 读结果

- 想看"为什么这么选检验"：`work/stats.json` → `rationale`，每条是规则名 + 条件 + 期望值 + 实际值。
- 想看"删了哪些行"：`work/clean_report.json` → `ledger`，每步 `before/after/detail`。
- 想看"报告这数字哪来的"：`work/report_verify.json` → `unmatched` 为空即全部可溯源。
- 想看"图对不对"：`work/figure_spec.json` 的 `values` 与 `stats.json` 的 `descriptive` 一一对应，`checkpoints.json` 里的 `figure_matches_stats` 就是这条的自动核对。

## 7. 常见改动

- 换显著性水平：改 `rules/stats.yaml` 的 `assumptions.normality.alpha`，报告里的 α 会跟着变，不会出现文中写 0.05、实际用 0.01 的情况。
- 换多重比较方法：改 `rules/stats.yaml` 的 `multiplicity.correction`。
- 变更报告措辞：改 `rules/report.yaml` 的 `sections` 与 `test_sentence`；新增占位符必须能在 `build_values` 里找到来源，否则渲染会报缺值。
- 允许某个数字不进溯源白名单但又必须写进报告：加进 `number_whitelist`，并在提交说明里写清为什么（例如 `95` 是置信水平，不是统计量）。