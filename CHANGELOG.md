# 变更记录

## 0.1.2 — 2026-12-14

证据侧文件去机器路径。只改证据生成，不改流水线语义。

### 变更

- **`selftest/test_report.json` 不再写绝对路径**：新增 `portable_paths()`，写出前把包根替换为相对形式；`reproduce` 现在是
  `python pipeline.py --case selftest/_tmp/broken_case.json --out selftest/_tmp/broken_run`，换机器可直接照抄。
- 失败分支的 `message` / `import` 同步变成 `selftest/_tmp/...`，不再带用户目录的绝对路径。
- 文件数仍 49，未新增文件；后续如需新材料，优先并入 `reports/real-cases.md` 或已有 JSON，不再占用第 50 个位置。

### 实测

- `python selftest/run_selftest.py`：三案例 × 三轮哈希一致、续跑一致、坏输入两条路径都通过，`verdict=pass`。
- 打包范围内用户目录绝对路径命中 0。
- v0.7.1：加入 `GITHUB_URL.txt` 后按包内文本重算 `compliance.json` 的 `files` / `total_bytes` / `total_kb`；旧值 49 文件 / 248,613 B 是加文件前的状态。

## 0.1.1 — 2026-12-14

第二轮返修：退出码语义、列名匹配、决策日志、增益口径。

### 变更

- **平台路径退出码恒 0**：只要 `result.json` 写出就返回 0；`--strict-exit` 保留 0/1/2 供 CI。自测同时断言两条路径（`exit_code=0`、`strict_exit_code=2`），两份产物都写。
- **列名判定整词化**：`s1_import._alias_hit` 用整词匹配拉丁别名、CJK 才用子串；新增 `alias_collision` 断言：`Petal width` 与 `petal_width` 并存时主键必须是 `sample_id`，实测通过。
- **决策日志成型**：`work/decisions.json` 由 `pipeline.py#_decision_log` 在五段后统一生成，六个决策点，字段 `step/candidates/chosen/reason/confidence/decided_by`；生成后刷新 manifest 哈希，续跑不误判脏产物。
- **artifacts 按存在性过滤**：失败段的下游不会再有"记录在案但文件不存在"的路径。
- **异常输出收敛**：预期内的输入错误不再打印整段 traceback，stdout 保持一行结论；排查时设 `PIPELINE_DEBUG=1`。
- **新增 `reports/`**：`real-cases.md`（三套 UCI 逐列 schema）、`decision-log-sample.md`（iris 实跑六行）、`bad-input.md` + `bad-input-result.json`（坏输入完整产物）。

### 实测

- 三案例 × 三轮哈希一致；续跑两次逐字节相同；坏输入 `status=failed`、`exit=0`、`--strict-exit` 时 `exit=2`。
- 客观四项：要素 26/26 vs 3/24、溯源 151/151 vs 0/57、一致 23/23 vs 0/3、可复跑 6/6 vs 6/6（持平）。
- 文件数 49、合计 241.2 KB、SKILL.md 6.3 KB。

## 0.1.0 — 2026-12-14

首个可用版本。五段流水线、四份规则表、三案例夹具、七个检查点、四份契约、合规扫描、基线对照全部到位。

### 新增

- `pipeline.py` 单入口：`--stage` 单段重跑，`--resume` 按 manifest 哈希续跑，失败保留中间产物并把下游标 `skipped_failed_upstream`。
- `s1_import`：表头归一（去单位、去空白、同义词）、类型推断、角色分配、主键判定与 left join，逐列写 `status` 到 `field_map.json`。
- `s2_clean`：按 `rules/cleaning.yaml#order` 顺序执行七步清洗，每步记 `before/after/detail`；删除比例超 `max_drop_fraction` 标 `partial`。
- `s3_stats`：结构描述量 → 决策表选检验 → 效应量 → BH 事后比较，全部写 `stats.json`，含 `rationale` 决策轨迹。
- `s4_figure`：从 `stats.json` 生成图规格，渲染 `bar_error` 三格式；显著性字母由"不显著"关系的最大团生成（Bron–Kerbosch）。
- `s5_report`：模板占位符只从 `stats.json` 取数；渲染后扫描全文数字，未溯源即 `partial`。
- `checkpoints.py` 七个检查点：缺测、异常值、重复、假设、图与统计同源、可复现、字段覆盖。
- `contract_guard.py` 四份契约；`compliance_check.py` 打包扫描；`baseline_compare.py` 十项检查单对照。
- `selftest/run_selftest.py`：三案例 × 三轮哈希比对 + 续跑分支 + 坏输入分支，输出 `test_report.json`。

### 修复（详见 `defect_log.md`）

- 报告模板多行标量写法非法导致解析失败（P0）。
- `case.json` 内相对路径未按 case 目录解析（P0）。
- p 值按六位小数截断，`4.0e-07` 被写成 `1e-06`（P0，数字失真）。
- 图注写死"均值±标准差"，与实际混合口径不符（P0，语义错误）。
- 显著性字母按"与对照比较"分配，导致差异不显著的两组被标成不同字母（P0，误导）。
- `insufficient` 时仍写效应量与多重比较校正（P1）。
- `insufficient` 时图仍标字母 `a`，读起来像"检验过且无差异"（P1）。
- 报告出现双反引号、`rows_read` 把两表行数相加、`95% CI` 的 `95` 被判不可溯源、六位小数不可读（P1/P2）。
- 字体链首选 `Noto Sans SC` 触发 findfont 警告（P1）。

### 尚未做

- 只支持 `bar_error` 一种图型。
- 效应量没有置信区间。
- 单位不自动换算，只记录差异。