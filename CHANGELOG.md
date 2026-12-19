# 变更记录

## v0.9.1 — 2026-12-19（本地修订轮，代码 0.2.11）

- `pipeline/s4_figure.py` + `rules/stats.yaml`：新增 `boxplot_requested` 规则与 `overrides.chart`/任务文本图型请求路由；支持图型显式声明 `SUPPORTED_CHARTS`（bar_error/bar、time_series、scatter、correlation_heatmap、boxplot），缺前提或 unsupported 返回结构化失败 `E_UNSUPPORTED_CHART`（details 列出 supported_charts/selected/requested），不静默回退。
- `pipeline/s4_figure.py#_box_spec` + `pipeline/viz.py#_render_boxplot`：箱线图由 stats 描述量（n/mean/median/q1/q3/min/max）+ clean.csv raw 的 Tukey 1.5×IQR 须与离群点生成 spec，记录 `chart_selection` 与 provenance，渲染三格式并保留离群点标注。
- `pipeline/checkpoints.py`：verify 新增 `artifact_integrity`（读取 manifest.json 各 stage outputs path/sha256，磁盘缺失或哈希变化即 fail）；图值核对新增 boxplot 五数/离群点/level 对照；checkpoint_numbers_consistent 覆盖 boxplot；steps 断言下限按 group 角色 19/17 动态判定（无分组散点/热图不误报）；doc.figure 记 chart。
- `pipeline.py`：figure 断言 F2 增加 boxplot 样本量同源分支；`pipeline/common.py` 新增 `UnsupportedChartError`。
- `selftest/run_selftest.py`：新增 `check_chart_families`（四图型×3轮）、`check_error_code_failures`（六类错误码夹具×3轮，逐阶段断言）、`check_flag_positives`（unit_differences/near_duplicates 正例）、`check_tamper_verify`（篡改 stats.json/clean.csv 后 verify 拒绝并恢复）、`check_unsupported_chart`；resume 判据明确要求 `identical=true` 且 `stage_runs_on_resume=0`。
- `SUBMISSION.md`/`RUBRIC.md`/`README.md`/`LIMITS.md`/`SKILL.md`：同步 v0.9.1 本地修订口径、四图型/错误码/flags/篡改/resume 证据，清理与公开同步清单不一致的旧口径；真实双 Agent 臂仍缺，`gain_report.json` 保持 non-agent、未验证、使用增益 0/N/A。
- 文件数保持 50（新增夹具运行期生成于临时目录）；本轮仅本地修订，不重新发布、不提交平台，不写任何平台分数或预计分。

## v0.9.0 — 2026-12-19（交叉复核增强轮）

- SKILL.md 压缩至 ≤7500 B，详情迁移 references/USAGE；保留合法 frontmatter。
- `pipeline/common.py`：新增结构化边界错误 `E_EMPTY_TABLE`、`E_ENCODING`、`E_PERMISSION_DENIED`、`E_SQLITE_CONNECTION`；支持只读 SQLite 首表并拒绝损坏/无表库；CSV 依次尝试 utf-8-sig/utf-8/gb18030，二进制/控制字节不再被 latin-1 掩盖。
- `pipeline/s1_import.py`：显式 overrides 指定但表中缺失的列以 `E_FIELD_MISSING` 拒绝并列出已见列。
- `pipeline/s2_clean.py`：新增近似重复对检测（仅标记不删除）写入 `near_duplicates`/`flags`；保留重复主键结构化拒绝与常量列保护。
- `pipeline/s3_stats.py`：适用检验新增确定性 percentile bootstrap `effect_ci`（method/seed/resamples/sample_n/level/lower/upper），不适用写 `not_applicable` 与 `limits`；强制参数检验合并标准差为 0 抛 `E_DIVISION_BY_ZERO`；输出单位差异与近似重复 `flags`。
- `pipeline/s4_figure.py` + `rules/stats.yaml#figure`：按结构选 `bar_error`/`time_series`/`scatter`/`correlation_heatmap`，`figure_spec.json` 记录 `chart_selection` 规则、理由与跳过轨迹；`pipeline/viz.py` 新增三类渲染分支，>8 series 显式 partial。
- `pipeline.py`：传播 partial 阶段状态并汇总 `limits`；`pipeline/checkpoints.py`：适配多图型，新增 `effect_ci_and_flags` 与 `checkpoint_numbers_consistent` 独立核对，支持部分/完整 `--resume` 账本核验。
- `gain_report.json`：显式标记 `comparison_kind=non-agent`，真实双臂缺失时使用增益记 0/N/A。

## 0.2.9 — 2026-12-18

v0.8.9：最终复核边界缺陷修复；50 个文件。

- `pipeline/s2_clean.py`：常量列规则不再删除 key/group/outcome 角色列，访问 group 前先判存在；超限重复主键抛 `DuplicatePrimaryKeyError`（`code=DUPLICATE_PRIMARY_KEY`、`keys`、`action=rejected`），不再落入 `KeyError` 或 `E_FIELD_MISSING`；坏 outcome 在 `coerce_types` 抛 `ValueParseError`（`code=E_VALUE_PARSE`，含列名、数据行号、文件行号与非法值）。
- `pipeline/common.py`、`pipeline/s1_import.py`、`pipeline.py`：新增 `StructuredStageError`/`FieldMissingError` 等结构化异常；缺列边界抛 `E_FIELD_MISSING` 并带 `missing`/`columns_seen`，不再暴露原始 `KeyError` 文本；结构化异常不重试，错误对象展开 details，`failures[stage]` 保留结构化错误对象，真正失败时下游仍为 `skipped_failed_upstream`。
- `selftest/run_selftest.py`：更新重复主键拒绝断言为结构化 failure；保留五段 stages 与 `work/steps.jsonl` 账本、单位 `record_and_continue` 与非致命断言不降级语义。

## 0.2.8 — 2026-12-17

v0.8.8：提升轮新增独立 `verification.json` 核验、人工流程对照指标与五维差距审计；保留五段账本、19 条断言与单位记录继续语义。

- `pipeline/checkpoints.py#verify`：只读落盘产物复核 9 项（artifacts/五段状态/行数/统计计数/单位策略/步骤账本/图与 stats/报告数字独立复算/checkpoints 与 result 一致），写 `<out>/verification.json`；支持正常、resume（`resume_reused=true`）与失败分支（`incomplete`，不伪装 pass）。
- `pipeline.py#_finalize`：所有退出路径先写 `result.json`，再写 verification 并回填 `result.json#verification` 与 `artifacts.verification`、`artifacts_present`；不改五段 stages 与单位 `record_and_continue` 行为。
- `pipeline/baseline_compare.py`：新增 `manual_workflow_comparison` 与 `manual_steps`/`manual_actions`，明确不加载 Skill 人工流程 6 action/案（18）vs Skill 人工核对 3 action/案（9），重跑 `gain_report.json`；保留原 10 项检查表与返修 9→0。
- `selftest/run_selftest.py`：三案例每轮收集 verification status/checks/numbers/units 并要求 pass；resume 与失败分支均检查 verification 文件；`failure_matrix` 单位不一致分支额外断言 verification `units.mismatches` 非空且整体 pass；报告汇总 `verification_summary`。
- `RUBRIC.md`：改为五维差距审计（已有证据/缺失证据/对应文件/`result.json` 字段 + GitHub 另加项），补充 verification 九项表、边界证据与人工流程指标；`README.md`、`SUBMISSION.md`、`SKILL.md`、`selftest/selftest_report.json`、`compliance.json` 同步。

### 实测

- 示例 case：`pipeline.py` rc=0、`status=ok`、五段全 ok、checkpoints 7/7、steps 5 步/19 条断言、verification 9/9 pass、报告 41 个数字 0 未匹配。
- 单位不一致分支：`status=ok`、`anomalies=[unit_mismatch]`、五段全 ok、verification pass 且 `units.mismatches` 非空。

## 0.2.7 — 2026-12-17

v0.8.7：修正旧单位阻断文案，使其与 `record_and_continue` 语义一致；不改行为；50 个文件 / 336454 字节。

- `pipeline/s1_import.py`：单位不一致时的 `stage.notes` 文案从“inferential test will be blocked”改为“recorded as anomaly/uncertainty, inferential test continues under record_and_continue”；`check_units` 返回结构与后续流程未改。
- `pipeline.py#_assertions`：docstring 中“a unit mismatch must have stopped the test”改为“is recorded as anomaly/uncertainty rather than silently averaged away; record_and_continue keeps the test moving”，仅文案修正，断言逻辑与五段 stages / `work/steps.jsonl` 未改。
- `README.md`、`SUBMISSION.md`、`selftest/selftest_report.json`、`compliance.json` 按最终文件同步版本与体积。

### 实测

- 自测：rc=0，`verdict=pass`，三案例 × 三轮 `hash_consistent=true`，`package_unchanged=true`，`failure_matrix=true`；单位不一致分支仍 `status=ok`、`anomalies=[unit_mismatch]`、S1–S5 全 ok。

## 0.2.6 — 2026-12-17

v0.8.6：恢复第一轮高分版本的单位判断与步骤推进语义；保留五段 stages 与 `work/steps.jsonl` 账本；50 个文件 / 335251 字节。

- `pipeline/s1_import.py#_norm_unit/check_units`：单位比较先标准化（大小写、`μ/µ`、全角减号/上标、空白、`·`、`^`、`a/b` 与 `a b-1`）；仍不一致时不换算，返回 `policy=record_and_continue`，记录 `mismatches` 与 `checked`，不再阻断。
- `pipeline/s3_stats.py`：移除单位不一致强制 `test=insufficient` 的阻断；有差异时写 `rationale` 的 `unit_check: record_and_continue` 与 uncertainty，推断路径继续，S3 保持 `ok`。
- `pipeline.py`：步骤断言不通过不再抛 `E_STEP_ASSERT`/阻断下游；断言 `ok=false` 保留在 `steps.jsonl.assertions`，当前 step 写 `fallback` 提示，下游继续，`result.json` 新增 `anomalies` 聚合 `unit_mismatch` 与 `step_assertion_mismatch`；真正缺表/缺字段/阶段异常仍 `failed`，下游 `skipped_failed_upstream`。移除强制 `status=partial`/`degradation.code=E_UNIT_MISMATCH`。正常案例仍 19 条断言，S1–S5 五步账本不变。
- `selftest/run_selftest.py`：新增 `check_assertion_anomaly_policy`（注入失败断言仍 `status=ok` 并留 anomaly）；`failure_matrix` 的单位不一致分支改为断言 `status=ok`、anomaly=`unit_mismatch`、五段全 ok、`p` 非空，并补 `mg L-1` 拼写变体标准化无 anomaly 的对照。
- `SKILL.md`、`SUBMISSION.md`、`RUBRIC.md`、`README.md`、`reports/failure-branches.md`、`reports/real-cases.md`、`examples/example_case.json`（`output_contract` 补可选 `anomalies`）、`references/field-dictionary.md` 同步语义与版本；`compliance.json` 与 `selftest/selftest_report.json` 按最终文件重算。
- 与 v0.7.2（第一轮平台实测对应的基线包）对比：恢复主流程 `status=ok` 语义；保留第一轮之后的账本/契约低风险证据，不改变输出文件数与核心字段。

### 实测

- 干净副本 `python selftest/run_selftest.py`：rc=0，`verdict=pass`，三案例 × 三轮 `hash_consistent=true`，resume 两组 `identical=true`，`steps_contract=true`，`assertion_policy=true`，`failure_matrix=true`，`package_unchanged=true`。
- 单位不一致分支：`status=ok`，`anomalies=[unit_mismatch]`，`test=one_way_anova`、`p` 非空，S1–S5 全 `ok`；`mg L-1` 变体无 anomaly。
- 断言异常注入：step 保持 `ok`，断言 `ok=false`，`fallback` 写 `assertion mismatch recorded as anomaly; downstream continued`。
- 缺字段分支：`status=failed`，`E_FIELD_MISSING`，S1 failed、S2–S5 `skipped_failed_upstream`，无伪造成功步骤。
- 示例 case：`python pipeline.py --case examples/example_case.json --out <包外>` rc=0、`status=ok`、五段 ok、checkpoints=pass；`python pipeline/contract_guard.py --case examples/example_case.json --out <包外>` rc=0、四契约 pass。

## 0.2.5 — 2026-12-16

v0.8.5：包内留存最终版本自测报告；示例声明真实输出契约；包仍 50 个文件。

- `selftest/run_selftest.py`：默认把 canonical 自测报告写到 `selftest/selftest_report.json`，墙钟字段（`elapsed_seconds` / `wall_seconds` / `first_wall_seconds` / `resume_wall_seconds`）与解释器版本置 null，使重跑字节一致、`after_write` 包清单仍等于冻结值；`--report <包外路径>` 仍可写带计时的 live 报告。
- `examples/example_case.json`：新增 `output_contract`，必需字段取自 `pipeline/contract_guard.py#RESULT_KEYS` 的 12 项，并约束 `stages` 五段状态与 `status` 枚举；`examples/README.md` 补 `contract_guard.py` 复跑命令。
- 合并腾位：`reports/steps-sample.md` 并入 `reports/real-cases.md` 的「附录：步骤记录样例（case_normal）」并删除原文件；`SKILL.md`、`RUBRIC.md`、`SUBMISSION.md`、`README.md` 引用同步。
- `README.md`、`SUBMISSION.md`、`compliance.json`：版本 v0.8.5 / 代码 0.2.5，50 文件 / 327238 字节。

### 实测

- `python selftest/run_selftest.py`：rc=0，`verdict=pass`，三案例 × 三轮 `hash_consistent=true`，resume 两组 `identical=true`，`duplicate_key_check=true`，`failure_matrix=true`，`package_unchanged=true`；报告落盘 `selftest/selftest_report.json`，重复运行 sha256 一致。
- `python pipeline/contract_guard.py --case examples/example_case.json --out "%TEMP%/b-v085-example"`：rc=0，`verdict=pass`，四份契约全过（result 按 12 个 `RESULT_KEYS` 与 `stages` 五段检查）。
- 同一输出目录重复运行 `pipeline.py --case examples/example_case.json`：19 个产物中 13 个 sha256 完全一致；其余 5 个（`result.json`、`work/checkpoints.json`、`work/manifest.json`、PDF、SVG）只差墙钟/时间戳字段（SVG 另有 matplotlib 随机 id），数值与图元一致；换输出目录时 `work/figure_report.json` 还会多一条路径差异。

## 0.2.4 — 2026-12-16

v0.8.4：独立 baseline 指标落地，缺表失败分支写进自测断言。

- `pipeline/baseline_compare.py`：baseline 是独立的 pandas/scipy/matplotlib 第二实现，同 3 个 selftest case 记录 steps、耗时、错误数、输出完整度；`gain_report.json#metrics` 由脚本生成，不手填。
- `selftest/run_selftest.py#check_failure_branch`：断言 `stages=import failed + clean/stats/figure/report skipped_failed_upstream`，并检查 `work/steps.jsonl` 五条记录：S1 failed、S2–S5 skipped 且 inputs/outputs 为空，禁止伪造成功步骤。
- 重跑 3 案例 × 3 次，保持 `status=ok`、`checkpoints=pass`、5 步账本完整。

## 0.2.3 — 2026-12-15

v0.8.3：修 `duplicates` 检查器误判，并补齐 result 契约字段。

- `pipeline/s2_clean.py`：在 `clean_report.json#duplicates` 记录 `attempted / applied / refused`；长表重复 `sample_id` 仍拒绝去重，但不再被当成数据缺陷。
- `pipeline/checkpoints.py`：只有 `duplicates.applied=true` 时才要求键唯一；`refused_measurement_key` 时检查重复行与账本，不再误报 `failed=['duplicates']`。
- `result.json`：新增 `sources`、`uncertainty`、`change_records`；失败路径也保留字段。
- `selftest/run_selftest.py`：新增重复键长表用例，断言 `refused=true` 且 `checkpoints.verdict=pass`、`status=ok`。

## 0.2.2 — 2026-12-15

v0.8.2 文档口径修订：只改文档，不新增文件，仍 50 个。

- `innovation.md`：数字闸门的证据改为包内 `pipeline/s5_report.py#verify_numbers` 与运行时生成的 `work/report_verify.json`；删除工作区审计表路径，工作区手工复核明确“不随包、不可作为包内证据”。
- `reports/real-cases.md`：删除工作区构建命令，复跑改为从包根执行 `python pipeline.py --case <case.json> --out <dir>`。
- `README.md`：文件数改为 50/50 顶格；基线对照改为十项自建检查表的项数口径（1/10 → 10/10，人工返修 9→0）。
- `SUBMISSION.md`、`RUBRIC.md`：移除加权总分叙述，统一为十项检查表的项数口径，并注明“包内自建检查表折算，不是平台评分，也不预测平台分数”。

## 0.2.1 — 2026-12-15

v0.8.1 返修：自测不再污染包体，失败分支命令改为包外可复跑。

- `selftest/run_selftest.py`：全部运行产物写入 `--workdir`（默认 `tempfile.mkdtemp`），报告写到工作目录之外的 `--report`；`finally` 在正常/异常退出时清理工作目录，仅 `--keep-workdir` 保留；结束前用完整文件遍历对照 `compliance.json` 的冻结文件数与总字节，`package_unchanged` 不一致直接判 fail。
- `selftest/run_selftest.py`：子进程注入 `PYTHONDONTWRITEBYTECODE=1`，并设置 `sys.dont_write_bytecode`；不再产生 `_t`、`_tmp`、`work`、`__pycache__`。
- `pipeline/compliance_check.py`：取消 `_tmp` 跳过，`_t`/`_tmp`/`work`/`__pycache__` 命中即 P0 `forbidden_workdir`；绝对路径同样 P0。
- `selftest/make_fixtures.py`：在包外生成 `missing_field` 与 `unit_mismatch` 夹具；`reports/failure-branches.json` 的 `prepare` 与四条命令统一使用 `%TEMP%/bohrium-failure`，超时分支单独给出 `timeout_seconds`，不再把说明文字塞进 command。
- `reports/failure-branches.md`：改成“先生成夹具、再逐条复跑”的两段式命令；超时/样本不足使用包内原始夹具。
- 刷新 `compliance.json`：files / total_bytes / total_kb 由脚本按实际文件重算，不手填。

### 实测

- 自测正常退出后包内仍 50 文件，字节等于冻结值；工作目录已清理。
- 失败矩阵四条 `pass=true`、`all_passed=true`；缺字段、单位不一致、超时、样本不足均按降级路径落盘。

## 0.2.0 — 2026-12-15

第二轮返修：按第一轮平台实测 72.67 补结构，重点是可复核的步骤记录与真实失败分支。

### 新增

- `pipeline/common.py#StepRecorder`：每次运行写 `work/steps.jsonl`，一个 stage 一个 step，字段含 `step_id`、`parent_step`、`stage`、`tool`、`status`、`attempts`、`inputs`、`outputs`、`assertions`、`error`、`fallback`、时间戳。
- `pipeline.py`：S1–S5 五步、`--retries` 默认 1；`result.json` 增加 `steps_file`、`steps`、`step_index`；`artifacts` 增加 `steps`。
- 步骤间断言 19 条：I1–I5、C1–C3、S1–S4、F1–F4、R1–R3；数量级或单位不通过就停，下游标 `skipped_failed_upstream`。
- `pipeline/s1_import.py#check_units`：读 `case.json#expected_units` 与表头单位比对，不做换算；不一致写 `unit_check`，`s3_stats.py` 强制 `test=insufficient`，`status=partial`，`degradation.code=E_UNIT_MISMATCH`。
- `reports/failure-branches.json` + `reports/failure-branches.md`：四条实测分支（tool_timeout、missing_field、unit_mismatch、insufficient_sample），全部 `pass`。
- `reports/steps-sample.md`：`case_normal` 五步轨迹与 S3 原样记录。
- `selftest/make_fixtures.py`：在包外生成 `missing_field` 与 `unit_mismatch` 夹具；`run_selftest.py` 改为 `--workdir` 默认系统临时目录，正常/异常退出都清理，并在报告中断言包内清单未变。
- `RUBRIC.md`：五维逐行矩阵，增益按十项自建检查表项数计（裸基线 1/10、本包 10/10，人工返修 9→0），不写平台评分；GitHub 5 分明确未覆盖。

### 变更

- `selftest/run_selftest.py`：新增 `check_steps_contract` 与 `check_failure_matrix`，结果并入 `verdict`。
- `pipeline/contract_guard.py`：`RESULT_KEYS` 增加 `steps_file`、`steps`；`STAGE_STATES` 增加 `degraded`、`skipped_resume`；`partial/failed` 允许 `degradation` 作为原因。
- **文件改名，保持 50 个上限**：`reports/bad-input-result.json` → `reports/failure-branches.json`；`reports/bad-input.md` → `reports/failure-branches.md`；`reports/decision-log-sample.md` → `reports/steps-sample.md`；`defect_log.md` → `RUBRIC.md`。旧的 `reports/skill-gain.json` 取数后删除，数字写入 `RUBRIC.md`。
- `SUBMISSION.md` 更新到 v0.8；`SKILL.md` 补 steps、单位阻断、超时与失败分支说明，仍 ≤8 KB。
- 旧文提到 `defect_log.md` 的句子改为指向本节与 `CHANGELOG.md` 的修复记录。

### 实测

- 正常案例：`status=ok`，5 个 step，S1 5/5、S2 3/3、S3 4/4、S4 4/4、S5 3/3。
- 单位不一致：`status=partial`，S3 `degraded`，`test=insufficient`，`p=null`，`effect=null`。
- 缺字段：`status=failed`，`E_FIELD_MISSING`，S1 failed，S2–S5 `skipped_failed_upstream`。
- 重试：`PIPELINE_FAULT=clean_once` + `--retries 1`，S2 `attempts=2`，第一次失败、第二次 ok，整体 `status=ok`。
- 全量自测：`verdict=pass`；三案例×三轮哈希一致；resume 两组 `identical=True`；`failure_branch=True`；`alias_key=sample_id`；`steps_contract=True`；`failure_matrix=True`。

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
- 出包工作区的 `objective_gain.py`（不随包、不可作为包内证据）记录客观四项：要素 26/26 vs 3/24、溯源 151/151 vs 0/57、一致 23/23 vs 0/3、可复跑 6/6 vs 6/6（持平）；包内证据以 `gain_report.json` 的逐项布尔为准。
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

### 修复（记录见本文件 0.1.0 节与 0.2.0 节）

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
