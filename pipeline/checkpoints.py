"""Seven checkpoint assertions, run after the pipeline finishes.

Each checkpoint is one claim the report makes about the data. They are checked
against the artifacts on disk, not against the code's intentions.

    python pipeline/checkpoints.py --work work
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_rules, read_json, sha256, write_json  # noqa: E402


def _cp(cid: str, title: str, ok: bool, evidence: dict, severity: str = "P1") -> dict:
    return {"id": cid, "title": title, "status": "pass" if ok else "fail",
            "severity": severity, "evidence": evidence}


def _boxplot_issues(figure_spec: dict, stats_doc: dict, clean_df: pd.DataFrame | None) -> list[dict]:
    """Recompute boxplot numbers from stats.json and raw clean.csv observations."""
    issues = []
    levels = list((stats_doc.get("structure") or {}).get("levels") or [])
    desc_by = {row.get("level"): row for row in (stats_doc.get("descriptive") or [])}
    outcome = stats_doc.get("outcome_field")
    group = stats_doc.get("group_field")
    for item in figure_spec.get("values") or []:
        level = item.get("level")
        source = desc_by.get(level)
        if source is None:
            issues.append({"level": level, "reason": "missing_stats_level"})
            continue
        for key in ("n", "mean", "median", "q1", "q3", "min", "max"):
            if source.get(key) is None or abs(float(source.get(key)) - float(item.get(key))) > 1e-5:
                issues.append({"level": level, "reason": key, "figure": item.get(key), "stats": source.get(key)})
        if clean_df is None or outcome not in clean_df.columns or group not in clean_df.columns:
            continue
        raw = clean_df.loc[clean_df[group].astype(str) == str(level), outcome].dropna().astype(float).tolist()
        q1, q3 = float(source.get("q1")), float(source.get("q3"))
        lo_fence, hi_fence = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        inside = [v for v in raw if lo_fence <= v <= hi_fence]
        want_fliers = sorted(round(v, 6) for v in raw if v < lo_fence or v > hi_fence)
        want_lo = round(min(inside), 6) if inside else round(float(source.get("min")), 6)
        want_hi = round(max(inside), 6) if inside else round(float(source.get("max")), 6)
        got_fliers = sorted(round(float(v), 6) for v in (item.get("fliers") or []))
        if abs(want_lo - float(item.get("whislo"))) > 1e-5:
            issues.append({"level": level, "reason": "whislo", "figure": item.get("whislo"), "clean": want_lo})
        if abs(want_hi - float(item.get("whishi"))) > 1e-5:
            issues.append({"level": level, "reason": "whishi", "figure": item.get("whishi"), "clean": want_hi})
        if len(want_fliers) != len(got_fliers) or any(
                abs(a - b) > 1e-5 for a, b in zip(want_fliers, got_fliers)):
            issues.append({"level": level, "reason": "fliers", "figure": got_fliers, "clean": want_fliers})
    if len(figure_spec.get("values") or []) != len(stats_doc.get("descriptive") or []):
        issues.append({"reason": "value_count", "figure": len(figure_spec.get("values") or []),
                       "stats": len(stats_doc.get("descriptive") or [])})
    if levels and len([row for row in figure_spec.get("values") or [] if row.get("level") in levels]) != len(levels):
        issues.append({"reason": "level_set", "expected": levels})
    return issues


def run(work: Path) -> dict:
    work = Path(work)
    rules = load_rules()
    field_map = read_json(work / "field_map.json")
    clean_doc = read_json(work / "clean_report.json")
    stats_doc = read_json(work / "stats.json")
    figure_spec = read_json(work / "figure_spec.json")
    manifest = read_json(work / "manifest.json")
    clean = pd.read_csv(work / "clean.csv")
    outcome = field_map["roles"]["outcome"]
    group = field_map["roles"].get("group")
    key = field_map["roles"].get("key")
    checks = []

    # 1 缺失处理有记录且落实
    led = {row["rule"]: row for row in clean_doc["ledger"]}
    missing_rows = int(clean[outcome].isna().sum())
    recorded = led.get("drop_missing_outcome", {}).get("detail", {}).get("dropped")
    checks.append(_cp("missing", "缺失结局已按规则删除并计数",
                      missing_rows == 0 and recorded is not None,
                      {"rows_with_missing_outcome_after": missing_rows, "recorded_dropped": recorded,
                       "fraction": led.get("drop_missing_outcome", {}).get("detail", {}).get("fraction")}))

    # 2 异常值只标记不删除，且数量一致
    flagged = int(clean["outlier_flag"].sum()) if "outlier_flag" in clean.columns else 0
    reported = clean_doc.get("outliers", {}).get("flagged")
    checks.append(_cp("outliers", "异常值被标记保留，计数与报告一致",
                      flagged == reported and clean_doc.get("outliers", {}).get("action") == "flag",
                      {"flagged_in_data": flagged, "flagged_in_report": reported,
                       "method": clean_doc.get("outliers", {}).get("method"),
                       "action": clean_doc.get("outliers", {}).get("action")}))

    # 3 重复已去除；重复键只在它真的被当作标识符去重时要求唯一。
    # 长表里 sample_id 会合法地重复（每个样本有多行测量），s2_clean 会拒绝把
    # 这种“键”当标识符去重并在 clean_report.duplicates 里标记 refused。此时
    # 再要求 duplicate_keys==0 是检查器误判，不是数据缺陷。
    dup_meta = clean_doc.get("duplicates") or {}
    key_required = bool(dup_meta.get("applied"))
    key_status = ("not_applicable" if not key else
                  "applied" if key_required else
                  "refused_measurement_key" if dup_meta.get("refused") else "not_checked")
    dup_keys = int(clean.duplicated(subset=[key]).sum()) if key and key in clean.columns else 0
    dup_rows = int(clean.duplicated().sum())
    checks.append(_cp("duplicates", "重复行已去除；重复键按标识符/测量列分流",
                      (dup_keys == 0 or not key_required) and dup_rows == 0,
                      {"duplicate_keys_after": dup_keys, "duplicate_rows_after": dup_rows,
                       "key_required_unique": key_required, "key_status": key_status,
                       "key_dedupe": dup_meta,
                       "removed": led.get("drop_duplicate_rows", {}).get("detail", {}).get("duplicates_removed")}))

    # 4 假设校验有结论
    normality = stats_doc["structure"]["normality"]
    has_normality = bool(normality) and all("normal" in v for v in normality.values())
    n_groups = stats_doc["structure"]["n_groups"]
    has_variance = bool(stats_doc["structure"].get("levene")) or n_groups <= 2
    trace = stats_doc["rationale"]
    checks.append(_cp("assumptions", "正态性与方差齐性都有明确结论",
                      has_normality and has_variance and bool(trace),
                      {"groups_with_normality_verdict": len(normality), "n_groups": n_groups,
                       "levene_present": bool(stats_doc["structure"].get("levene")),
                       "rationale_items": len(trace)}))

    # 5 图上数值与统计表同源；非条形图核对选型依据与数值非空
    desc = {row["level"]: row for row in stats_doc["descriptive"]}
    chart = figure_spec.get("chart")
    selection = figure_spec.get("chart_selection") or {}
    if chart in ("bar_error", "bar"):
        error_mode = ((figure_spec.get("annotations", {}).get("error_bar", {}) or {}).get("kind", "sd"))
        mismatches = []
        for row in figure_spec.get("values", []):
            source = desc.get(row["level"])
            expected = None
            if source is not None:
                expected = source["mean"] if error_mode == "sd" else source["median"]
            if source is None or expected is None or abs(expected - row["centre"]) > 1e-9:
                mismatches.append({"level": row["level"], "figure": row["centre"], "stats": expected})
        fig_ok = (not mismatches and len(figure_spec.get("values", [])) == len(desc))
        evidence = {"chart": chart, "bars": len(figure_spec.get("values", [])), "stats_levels": len(desc),
                    "summary_mode": error_mode, "mismatches": mismatches}
    elif chart == "boxplot":
        mismatches = _boxplot_issues(figure_spec, stats_doc, clean)
        fig_ok = not mismatches
        evidence = {"chart": chart, "boxes": len(figure_spec.get("values", [])), "stats_levels": len(desc),
                    "summary_mode": "boxplot", "mismatches": mismatches}
    else:
        values = figure_spec.get("values")
        nonempty = bool(values) and (bool(values.get("fields")) if isinstance(values, dict) else True)
        fig_ok = bool(selection.get("rule") and selection.get("reason") and nonempty)
        evidence = {"chart": chart, "selection_rule": selection.get("rule"),
                    "selection_reason": selection.get("reason"),
                    "value_count": len(values) if values is not None else 0,
                    "mismatches": [] if fig_ok else ["missing selection basis or values"]}
    checks.append(_cp("figure_matches_stats", "图型选型有依据且图上数值与 stats.json 同源",
                      fig_ok, evidence))

    # 6 可复现：清单完整、哈希一致
    stages = manifest.get("stages", [])
    ok_stages = [s for s in stages if s["status"] == "ok"]
    hash_ok = True
    detail = []
    for stage in stages:
        for out in stage.get("outputs", []):
            path = Path(out["path"])
            if not path.exists():
                hash_ok = False
                detail.append({"stage": stage["stage"], "missing": str(path)})
            elif out.get("sha256") and sha256(path) != out["sha256"]:
                hash_ok = False
                detail.append({"stage": stage["stage"], "hash_changed": str(path)})
    checks.append(_cp("reproducible", "五段都有清单记录，输出哈希与记录一致",
                      len([s for s in stages if s.get("outputs")]) == 5 and hash_ok,
                      {"stages_with_outputs": [s["stage"] for s in stages if s.get("outputs")],
                       "stages_ok": [s["stage"] for s in ok_stages], "hash_problems": detail,
                       "stage_seconds": {s["stage"]: s["seconds"] for s in stages},
                       "note": "可复现看的是每段的清单与哈希，不要求每段都成功；"
                               "段失败由 failed_stage 与 failures 记录"}))

    # 7 字段覆盖：每个源列都有归宿
    statuses = set(rules["schema"]["field_map_contract"]["statuses"])
    unaccounted = [c["key"] for c in field_map["columns"] if c["status"] not in statuses]
    checks.append(_cp("field_coverage", "每个源列都有明确状态，没有沉默丢弃",
                      not unaccounted and field_map.get("every_column_accounted") is True,
                      {"columns": len(field_map["columns"]), "unaccounted": unaccounted,
                       "statuses_used": sorted({c["status"] for c in field_map["columns"]})}))

    failed = [c["id"] for c in checks if c["status"] == "fail"]
    doc = {"case_id": field_map.get("case_id"), "checkpoints_total": len(checks),
           "checkpoints_passed": len(checks) - len(failed), "failed": failed,
           "verdict": "pass" if not failed else "fail", "checks": checks}
    write_json(work / "checkpoints.json", doc)
    return doc


def _vcheck(cid: str, title: str, ok: bool, evidence: dict) -> dict:
    return {"id": cid, "title": title, "status": "pass" if ok else "fail",
            "evidence": evidence}


def verify(work: Path, result: dict | None = None) -> dict:
    """Independent cross-stage verification written as <out>/verification.json.

    Reads the five-stage artifacts, the steps ledger and the final report again
    and checks that numbers, units, figure values and report text agree with the
    upstream documents. It is separate from checkpoints.json: checkpoints answer
    "did the chain do what it claims", this file is a second pass over the files.
    """
    work = Path(work)
    outdir = work.parent
    if result is None:
        result_path = outdir / "result.json"
        result = read_json(result_path) if result_path.exists() else {}
    required = ["imported.csv", "field_map.json", "import_report.json", "clean.csv",
                "clean_report.json", "stats.json", "figure_spec.json", "figure_report.json",
                "report.md", "report_verify.json", "manifest.json", "steps.jsonl",
                "checkpoints.json"]
    missing = [name for name in required if not (work / name).exists()]
    checks = [_vcheck("artifacts", "五段产物与核验账本齐全",
                      not missing, {"required": len(required), "missing": missing})]

    def doc(name: str) -> dict:
        path = work / name
        return read_json(path) if path.exists() else {}

    manifest_doc = doc("manifest.json")
    integrity_issues = []
    for stage in manifest_doc.get("stages", []):
        for item in stage.get("outputs", []):
            path = Path(str(item.get("path", "")))
            expected = item.get("sha256")
            if expected and not path.exists():
                integrity_issues.append({"stage": stage.get("stage"), "missing": str(path)})
            elif expected and sha256(path) != expected:
                integrity_issues.append({"stage": stage.get("stage"), "hash_changed": str(path)})
    checks.append(_vcheck("artifact_integrity", "清单记录的产物哈希与磁盘一致",
                          bool(manifest_doc.get("stages")) and not integrity_issues,
                          {"issues": integrity_issues,
                           "checked_stages": [s.get("stage") for s in manifest_doc.get("stages", [])]}))

    field_map = doc("field_map.json")
    import_report = doc("import_report.json")
    clean_report = doc("clean_report.json")
    stats_doc = doc("stats.json")
    figure_spec = doc("figure_spec.json")
    figure_report = doc("figure_report.json")
    report_verify = doc("report_verify.json")
    checkpoints_doc = doc("checkpoints.json")
    rules = load_rules()
    stage_map = result.get("stages") or {}
    expected_ok = result.get("status") == "ok"
    all_five = [stage_map.get(name) in ("ok", "skipped_done") for name in
                ("import", "clean", "stats", "figure", "report")]
    checks.append(_vcheck("five_stages", "五段状态与顶层状态一致",
                          (all(all_five) if expected_ok else True),
                          {"result_status": result.get("status"), "stages": stage_map}))

    imported_rows = len(pd.read_csv(work / "imported.csv")) if (work / "imported.csv").exists() else 0
    clean_rows = len(pd.read_csv(work / "clean.csv")) if (work / "clean.csv").exists() else 0
    row_issues = []
    if import_report.get("rows_out") != imported_rows:
        row_issues.append({"check": "import_report.rows_out", "expected": imported_rows,
                           "actual": import_report.get("rows_out")})
    if (clean_report.get("before") or {}).get("rows") != imported_rows:
        row_issues.append({"check": "clean_report.before.rows", "expected": imported_rows,
                           "actual": (clean_report.get("before") or {}).get("rows")})
    if (clean_report.get("after") or {}).get("rows") != clean_rows:
        row_issues.append({"check": "clean_report.after.rows", "expected": clean_rows,
                           "actual": (clean_report.get("after") or {}).get("rows")})
    if (stats_doc.get("structure") or {}).get("n_rows") != clean_rows:
        row_issues.append({"check": "stats.structure.n_rows", "expected": clean_rows,
                           "actual": (stats_doc.get("structure") or {}).get("n_rows")})
    checks.append(_vcheck("row_counts", "imported/clean/stats 行数逐段一致",
                          not row_issues and imported_rows > 0,
                          {"imported_rows": imported_rows, "clean_rows": clean_rows,
                           "issues": row_issues}))

    structure = stats_doc.get("structure") or {}
    descriptive = stats_doc.get("descriptive") or []
    counts_sum = sum((structure.get("counts") or {}).values())
    desc_n = sum(int(row.get("n") or 0) for row in descriptive)
    stat_issues = []
    if counts_sum != desc_n:
        stat_issues.append({"check": "counts_sum_vs_desc_n", "counts_sum": counts_sum,
                            "desc_n": desc_n})
    if clean_rows and (structure.get("n_rows") or 0) != clean_rows:
        stat_issues.append({"check": "stats_rows", "clean_rows": clean_rows,
                            "stats_n": structure.get("n_rows")})
    if expected_ok and (stats_doc.get("test") or {}).get("name") not in (None, "insufficient"):
        p_value = (stats_doc.get("test") or {}).get("p")
        if p_value is not None and not (0.0 <= float(p_value) <= 1.0):
            stat_issues.append({"check": "p_range", "p": p_value})
    checks.append(_vcheck("stat_counts", "structure/descriptive/test 数字自洽",
                          not stat_issues,
                          {"counts_sum": counts_sum, "desc_n": desc_n, "issues": stat_issues,
                           "test": {k: (stats_doc.get("test") or {}).get(k)
                                    for k in ("name", "p", "effect")}}))

    fm_unit = field_map.get("unit_check") or {}
    st_unit = structure.get("unit_check") or {}
    unit_core = lambda item: {key: item.get(key) for key in ("ok", "policy", "checked", "mismatches")}
    unit_same = unit_core(fm_unit) == unit_core(st_unit)
    unit_policy_ok = fm_unit.get("policy") == "record_and_continue"
    anomalies = result.get("anomalies") or []
    unit_anomaly = any(item.get("code") == "unit_mismatch" for item in anomalies)
    unit_mismatch = fm_unit.get("ok") is False or bool(fm_unit.get("mismatches"))
    unit_ok = (bool(fm_unit) and unit_same and unit_policy_ok and fm_unit.get("checked") is not None
               and (not unit_mismatch or unit_anomaly or not expected_ok))
    outcome = (field_map.get("roles") or {}).get("outcome")
    outcome_unit = next((col.get("unit") for col in field_map.get("columns", [])
                         if col.get("key") == outcome), None)
    checks.append(_vcheck("units", "单位口径在 field_map/stats 一致且差异只记录不阻断",
                          unit_ok,
                          {"field_map": fm_unit, "stats_structure": st_unit,
                           "same": unit_same, "outcome": outcome, "outcome_unit": outcome_unit,
                           "anomaly_recorded": unit_anomaly,
                           "policy": fm_unit.get("policy")}))

    steps = []
    if (work / "steps.jsonl").exists():
        for line in (work / "steps.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    steps.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    assertions = [assertion for step in steps for assertion in (step.get("assertions") or [])]
    assertions_ok = sum(1 for assertion in assertions if assertion.get("ok"))
    resume_only = (len(steps) >= 5
                   and all(step.get("status") == "skipped_resume" for step in steps[:5]))
    steps_ok = (len(steps) >= 5 if expected_ok else len(steps) >= 1)
    used_steps = [step for step in steps if step.get("status") != "skipped_resume"]
    expected_min = 19 if ((field_map.get("roles") or {}).get("group")) else 17
    if resume_only:
        ledger_ok = expected_ok and checkpoints_doc.get("verdict") == "pass"
    elif expected_ok:
        ledger_ok = (steps_ok
                     and all(step.get("status") in ("ok", "skipped_resume") for step in steps[:5])
                     and len(assertions) == sum(len(step.get("assertions") or []) for step in steps)
                     and assertions_ok == len(assertions)
                     and (len(assertions) >= expected_min if len(used_steps) >= 5 else len(assertions) >= 1))
    else:
        ledger_ok = (len(assertions) == sum(len(step.get("assertions") or []) for step in steps))
    checks.append(_vcheck("steps_ledger", "steps.jsonl 账本与断言证据完整",
                          ledger_ok,
                          {"steps": len(steps), "assertions_total": len(assertions),
                           "assertions_passed": assertions_ok, "resume_reused": resume_only,
                           "failed_steps": [step.get("step_id") for step in steps
                                            if step.get("status") not in ("ok", "skipped_resume")],
                           "assertion_warnings": [step.get("step_id") for step in steps
                                                  if step.get("fallback")]}))

    figure_issues = []
    figure_chart = figure_spec.get("chart")
    figure_selection = figure_spec.get("chart_selection") or {}
    error_mode = ((figure_spec.get("annotations") or {}).get("error_bar") or {}).get("kind", "sd")
    desc_by_level = {row.get("level"): row for row in descriptive}
    if figure_chart in ("bar_error", "bar"):
        for item in figure_spec.get("values") or []:
            source = desc_by_level.get(item.get("level"))
            if source is None:
                figure_issues.append({"level": item.get("level"), "reason": "missing_stats_level"})
                continue
            expected_centre = source.get("mean") if error_mode == "sd" else source.get("median")
            if expected_centre is None or abs(float(expected_centre) - float(item.get("centre"))) > 1e-6:
                figure_issues.append({"level": item.get("level"), "reason": "centre",
                                      "figure": item.get("centre"), "stats": expected_centre})
            if int(item.get("n") or 0) != int(source.get("n") or 0):
                figure_issues.append({"level": item.get("level"), "reason": "n",
                                      "figure": item.get("n"), "stats": source.get("n")})
            if error_mode == "iqr":
                want_lower, want_upper = source.get("q1"), source.get("q3")
            else:
                want_lower = round(float(source.get("mean")) - float(source.get("sd")), 6)
                want_upper = round(float(source.get("mean")) + float(source.get("sd")), 6)
            if (want_lower is None or want_upper is None
                    or abs(float(want_lower) - float(item.get("lower"))) > 1e-5
                    or abs(float(want_upper) - float(item.get("upper"))) > 1e-5):
                figure_issues.append({"level": item.get("level"), "reason": "interval",
                                      "figure": [item.get("lower"), item.get("upper")],
                                      "stats": [want_lower, want_upper]})
        if len(figure_spec.get("values") or []) != len(descriptive):
            figure_issues.append({"reason": "value_count",
                                  "figure": len(figure_spec.get("values") or []),
                                  "stats": len(descriptive)})
    elif figure_chart == "boxplot":
        clean_df = pd.read_csv(work / "clean.csv") if (work / "clean.csv").exists() else None
        figure_issues.extend(_boxplot_issues(figure_spec, stats_doc, clean_df))
    else:
        values = figure_spec.get("values")
        if not (figure_selection.get("rule") and figure_selection.get("reason")):
            figure_issues.append({"reason": "missing_selection_basis", "chart": figure_chart})
        if not values:
            figure_issues.append({"reason": "missing_values", "chart": figure_chart})
        # Cross-check time-series sample counts against clean.csv group sizes.
        if figure_chart == "time_series" and (work / "clean.csv").exists():
            clean_df = pd.read_csv(work / "clean.csv")
            outcome = stats_doc.get("outcome_field")
            expected_rows = int(clean_df[outcome].notna().sum()) if outcome in clean_df.columns else None
            observed_rows = sum(int(row.get("n") or 0) for row in (values or []))
            if expected_rows is not None and observed_rows > expected_rows:
                figure_issues.append({"reason": "time_series_row_count",
                                      "figure_rows": observed_rows, "clean_nonnull": expected_rows})
        # Heatmap correlation matrix must be square, symmetric and in [-1, 1].
        if figure_chart == "correlation_heatmap" and isinstance(values, dict):
            fields = values.get("fields") or []
            matrix = values.get("matrix") or []
            if len(matrix) != len(fields) or any(len(row) != len(fields) for row in matrix):
                figure_issues.append({"reason": "heatmap_shape", "fields": len(fields)})
            else:
                for i in range(len(matrix)):
                    if matrix[i][i] is None or abs(float(matrix[i][i]) - 1.0) > 1e-6:
                        figure_issues.append({"reason": "heatmap_diagonal", "index": i})
                    for j in range(len(matrix)):
                        if matrix[i][j] is not None and (abs(float(matrix[i][j])) > 1.000001
                                                         or abs(float(matrix[i][j]) - float(matrix[j][i])) > 1e-6):
                            figure_issues.append({"reason": "heatmap_value", "i": i, "j": j})
    meta_figure = figure_report.get("figure") or {}
    fig_files = meta_figure.get("files") or []
    formats = sorted({item.get("format") for item in fig_files})
    file_problems = []
    for item in fig_files:
        path = Path(str(item.get("path", "")))
        if not path.exists():
            file_problems.append({"missing": str(path)})
        elif item.get("bytes") not in (None, path.stat().st_size):
            file_problems.append({"bytes_changed": str(path)})
    primary = figure_report.get("primary_figure")
    if not (primary and Path(primary).exists()):
        file_problems.append({"missing_primary": primary})
    if not {"pdf", "svg", "png"} <= set(formats):
        file_problems.append({"formats": formats})
    checks.append(_vcheck("figure_matches_stats",
                          "图上数值、选型依据、格式与 stats.json 复算一致",
                          not figure_issues and not file_problems,
                          {"chart": figure_chart, "selection_rule": figure_selection.get("rule"),
                           "summary_mode": error_mode,
                           "values": len(figure_spec.get("values") or []),
                           "formats": formats, "files": len(fig_files),
                           "issues": figure_issues, "file_problems": file_problems}))

    report_text = (work / "report.md").read_text(encoding="utf-8") if (work / "report.md").exists() else ""
    recomputed = {"verified": False, "numbers_found": 0, "unmatched_count": 0, "unmatched": []}
    if report_text and stats_doc and clean_report and import_report:
        from s5_report import allowed_numbers, verify_numbers
        allowed = allowed_numbers(stats_doc, clean_report, import_report)
        recomputed = verify_numbers(report_text, allowed,
                                    rules["report"].get("number_whitelist", []))
        recomputed["allowed_number_count"] = len(allowed)
    report_ok = (bool(report_verify) and report_verify.get("verified") is True
                 and int(report_verify.get("unmatched_count") or 0) == 0
                 and recomputed.get("verified") is True
                 and int(recomputed.get("unmatched_count") or 0) == 0
                 and int(recomputed.get("numbers_found") or 0) == int(report_verify.get("numbers_found") or 0)
                 and int(recomputed.get("numbers_found") or 0) > 0
                 and bool(report_text))
    checks.append(_vcheck("report_recompute",
                          "报告每个数字在 stats/clean/import 中可复算且与 report_verify 一致",
                          report_ok,
                          {"report_verify": report_verify, "independent": recomputed,
                           "report_bytes": len(report_text.encode("utf-8")),
                           "figure_named_in_report": bool(primary and Path(primary).name in report_text)}))

    checks.append(_vcheck("checkpoints_and_result",
                          "checkpoints.json 与顶层 result 一致",
                          checkpoints_doc.get("verdict") in ("pass", "fail", "not_run")
                          and result.get("checkpoints", {}).get("verdict") == checkpoints_doc.get("verdict"),
                          {"checkpoints_verdict": checkpoints_doc.get("verdict"),
                           "result_checkpoints": result.get("checkpoints")}))


    # Independent cross-artifact numeric consistency: effect CI, flags, checkpoints vs result.
    stats_issues = []
    test_doc = stats_doc.get("test") or {}
    test_name = test_doc.get("name")
    ci = test_doc.get("effect_ci") or {}
    stats_limits = stats_doc.get("limits") or []
    if test_name in ("insufficient", "none", None):
        if ci.get("status") not in ("not_applicable", None):
            stats_issues.append({"check": "effect_ci_should_be_not_applicable", "status": ci.get("status")})
        if ci.get("status") != "not_applicable" or not any(
                isinstance(x, dict) and x.get("code") == "effect_ci_not_applicable" for x in stats_limits):
            stats_issues.append({"check": "effect_ci_limit_missing", "limits": stats_limits})
    elif ci.get("status") == "ok":
        for field in ("method", "seed", "resamples", "sample_n", "lower", "upper"):
            if ci.get(field) is None:
                stats_issues.append({"check": "effect_ci_field_missing", "field": field})
        if (ci.get("lower") is not None and ci.get("upper") is not None
                and float(ci["lower"]) > float(ci["upper"]) + 1e-12):
            stats_issues.append({"check": "effect_ci_bounds", "lower": ci.get("lower"), "upper": ci.get("upper")})
        if isinstance(ci.get("sample_n"), list):
            sample_total = sum(int(x) for x in ci["sample_n"])
            desc_total = sum(int(row.get("n") or 0) for row in descriptive)
            if sample_total != desc_total:
                stats_issues.append({"check": "effect_ci_sample_n", "ci": sample_total, "desc": desc_total})
        if int(ci.get("resamples") or 0) <= 0:
            stats_issues.append({"check": "effect_ci_resamples", "value": ci.get("resamples")})
    else:
        if not any(isinstance(x, dict) and x.get("code") == "effect_ci_not_applicable" for x in stats_limits):
            stats_issues.append({"check": "effect_ci_not_ok_without_limit", "status": ci.get("status")})
    flags = stats_doc.get("flags") or {}
    for field in ("unit_differences", "approximate_duplicates"):
        if field not in flags:
            stats_issues.append({"check": "flags_field_missing", "field": field})
    near = clean_report.get("near_duplicates") or {}
    if ((flags.get("approximate_duplicates") or {}).get("count") or 0) != int(near.get("flagged_pairs") or 0):
        stats_issues.append({"check": "near_duplicate_flag_mismatch",
                             "stats": (flags.get("approximate_duplicates") or {}).get("count"),
                             "clean": near.get("flagged_pairs")})
    checks.append(_vcheck("effect_ci_and_flags",
                          "effect_ci 方法/种子/样本数完整，不适用有 limits，单位与近似重复 flags 与 clean 一致",
                          not stats_issues,
                          {"test": test_name, "effect_ci": ci, "flags": flags,
                           "limits": stats_limits, "issues": stats_issues}))

    cp_issues = []
    cp_result = result.get("checkpoints") or {}
    if cp_result.get("passed") != checkpoints_doc.get("checkpoints_passed"):
        cp_issues.append({"check": "passed", "result": cp_result.get("passed"),
                          "doc": checkpoints_doc.get("checkpoints_passed")})
    if cp_result.get("total") != checkpoints_doc.get("checkpoints_total"):
        cp_issues.append({"check": "total", "result": cp_result.get("total"),
                          "doc": checkpoints_doc.get("checkpoints_total")})
    if cp_result.get("failed", []) != checkpoints_doc.get("failed", []):
        cp_issues.append({"check": "failed", "result": cp_result.get("failed"),
                          "doc": checkpoints_doc.get("failed")})
    cp_by_id = {c.get("id"): c for c in checkpoints_doc.get("checks", [])}
    outlier_cp = (cp_by_id.get("outliers") or {}).get("evidence") or {}
    clean_outlier_count = int(clean_report.get("outliers", {}).get("flagged") or 0)
    if outlier_cp.get("flagged_in_report") != clean_outlier_count:
        cp_issues.append({"check": "outlier_count", "checkpoint": outlier_cp.get("flagged_in_report"),
                          "clean": clean_outlier_count})
    fig_cp = (cp_by_id.get("figure_matches_stats") or {})
    if figure_chart in ("bar_error", "bar", "boxplot"):
        fig_cp_ev = fig_cp.get("evidence") or {}
        if fig_cp_ev.get("mismatches"):
            cp_issues.append({"check": "figure_checkpoint_mismatches", "mismatches": fig_cp_ev.get("mismatches")})
    checks.append(_vcheck("checkpoint_numbers_consistent",
                          "checkpoints 数字/结论与 stats、clean、figure、result 一致",
                          not cp_issues,
                          {"checkpoints": {"total": checkpoints_doc.get("checkpoints_total"),
                                           "passed": checkpoints_doc.get("checkpoints_passed"),
                                           "failed": checkpoints_doc.get("failed")},
                           "issues": cp_issues}))

    failed = [check["id"] for check in checks if check["status"] != "pass"]
    verdict = "pass" if (not failed and result.get("status") == "ok") else (
        "fail" if failed and result.get("status") == "ok" else "incomplete")
    doc = {
        "schema_version": "1.0",
        "case_id": result.get("case_id") or field_map.get("case_id"),
        "status": verdict,
        "result_status": result.get("status"),
        "checks_total": len(checks),
        "checks_passed": len(checks) - len(failed),
        "checks_failed": failed,
        "checks": checks,
        "stage_statuses": stage_map,
        "steps": {"steps": len(steps), "assertions_total": len(assertions),
                  "assertions_passed": assertions_ok,
                  "steps_file": "work/steps.jsonl"},
        "numbers": {"report_numbers_found": recomputed.get("numbers_found"),
                    "report_unmatched_count": recomputed.get("unmatched_count"),
                    "report_verified": recomputed.get("verified"),
                    "stats_rows": structure.get("n_rows"),
                    "clean_rows": clean_rows, "imported_rows": imported_rows},
        "units": {"outcome": outcome, "outcome_unit": outcome_unit,
                  "policy": fm_unit.get("policy"), "ok": fm_unit.get("ok"),
                  "mismatches": fm_unit.get("mismatches", [])},
        "figure": {"formats": formats, "bars": len(figure_spec.get("values") or []),
                   "chart": figure_chart,
                   "summary_mode": error_mode, "dpi": meta_figure.get("dpi"),
                   "primary_figure": Path(primary).name if primary else None},
        "report": {"verify_verified": report_verify.get("verified"),
                   "numbers_found": report_verify.get("numbers_found")},
        "note": "independent pass over the files on disk; numbers/units/figure/report "
                "are recomputed rather than copied from checkpoints.json",
    }
    write_json(outdir / "verification.json", doc)
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="seven checkpoint assertions")
    ap.add_argument("--work", default="work")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    doc = run(Path(args.work))
    print(f"[checkpoints] {doc['checkpoints_passed']}/{doc['checkpoints_total']} passed, "
          f"failed={doc['failed']}")
    return 0 if doc["verdict"] == "pass" or not args.strict else 1


if __name__ == "__main__":
    raise SystemExit(main())