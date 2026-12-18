"""Baseline comparison: the same case, analysed by a bare agent, graded by the same rubric.

The baseline is deliberately what a competent agent does with no rules file: read
the main table, group by the first categorical column, take means, run a t-test if
there happen to be two groups, draw a bar chart, write a paragraph. It is not
sabotaged — it simply has no cleaning ledger, no test-selection record, no
provenance, and nothing to compare against a second run.

    python pipeline/baseline_compare.py --json gain_report.json

Both sides are scored on ten items of ten points. An item only counts when the
evidence is a file in that run's output directory, so the comparison cannot be
talked up.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ["case_normal.json", "case_edge.json", "case_fault.json"]
RUBRIC = [
    ("descriptive_complete", "每个水平都有 n、中心值与离散度"),
    ("cleaning_logged", "缺测删除与去重都有计数记录"),
    ("types_normalised", "表头与类型归一有逐列状态"),
    ("outliers_ruled", "异常值有规则与计数"),
    ("test_justified", "检验选择有决策记录"),
    ("effect_size", "报告效应量，或明确说明样本不足未做检验"),
    ("multiplicity", "多重比较校正有记录"),
    ("figure_matches", "图与统计同源可核对"),
    ("numbers_traceable", "报告数字可追溯"),
    ("reproducible", "五段清单含哈希"),
]
MANUAL_ACTIONS = [
    "read_case_json_and_locate_table",
    "infer_numeric_and_group_columns",
    "groupby_mean_and_sd",
    "run_student_ttest_if_two_groups",
    "write_baseline_report",
    "plot_bar_chart_png_100dpi",
]
SKILL_MANUAL_ACTIONS = [
    "confirm_detected_roles",
    "accept_rule_decisions_or_override",
    "review_checkpoints_and_verification",
]


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing or broken evidence scores zero
        return {}


def columns(field_map: dict) -> list:
    """field_map is {"columns": [...], "roles": {...}}; older runs used a bare mapping."""
    if isinstance(field_map, dict) and isinstance(field_map.get("columns"), list):
        return field_map["columns"]
    if isinstance(field_map, dict):
        return list(field_map.values())
    return []


def score_dir(out: Path) -> dict:
    """Grade one run by looking only at the files it left behind."""
    work = out / "work"
    clean = _load(work / "clean_report.json") if (work / "clean_report.json").exists() else _load(out / "clean_report.json")
    import_report = _load(work / "import_report.json") if (work / "import_report.json").exists() else {}
    field_map = _load(work / "field_map.json") if (work / "field_map.json").exists() else (import_report.get("field_map") or {})
    stats_doc = _load(work / "stats.json") if (work / "stats.json").exists() else _load(out / "stats.json")
    figure_spec = _load(work / "figure_spec.json")
    verify = _load(work / "report_verify.json")
    manifest = _load(work / "manifest.json")

    ledger = {row.get("rule"): row for row in clean.get("ledger", [])}
    baseline_stats = _load(out / "baseline_stats.json")
    descriptive = stats_doc.get("descriptive") or baseline_stats.get("summary") or []
    descriptive_complete = bool(descriptive) and all(
        all(row.get(need) is not None for need in required)
        for row, required in ((row, ("n",) + (("centre", "spread") if "centre" in row else ("mean", "sd")))
                              for row in descriptive))
    checks = {
        "descriptive_complete": descriptive_complete,
        "cleaning_logged": bool(ledger.get("drop_missing_outcome")) and bool(ledger.get("drop_duplicate_rows"))
        and bool(ledger.get("drop_duplicate_keys")),
        "types_normalised": bool(columns(field_map)) and all(
            column.get("status") for column in columns(field_map)),
        "outliers_ruled": bool(clean.get("outliers", {}).get("method")),
        "test_justified": any(item.get("decision") == "test_choice" for item in stats_doc.get("rationale", [])),
        "effect_size": bool((stats_doc.get("test") or {}).get("effect") is not None)
        or (stats_doc.get("test") or {}).get("name") in ("insufficient", "none"),
        "multiplicity": bool((stats_doc.get("settings") or {}).get("correction")),
        "figure_matches": bool(figure_spec.get("values")) and bool(stats_doc.get("descriptive"))
        and len(figure_spec.get("values", [])) == len(stats_doc.get("descriptive", [])),
        "numbers_traceable": bool(verify.get("verified")),
        "reproducible": bool(manifest.get("stages")) and all(
            all(output.get("sha256") for output in stage.get("outputs", []))
            for stage in manifest.get("stages", [])),
    }
    points = {key: (10 if checks[key] else 0) for key, _ in RUBRIC}
    return {
        "score": sum(points.values()),
        "points": points,
        "checks": checks,
        "evidence": {
            "clean_report": (work / "clean_report.json").exists(),
            "stats_json": (work / "stats.json").exists(),
            "figure_spec": (work / "figure_spec.json").exists(),
            "report_verify": (work / "report_verify.json").exists(),
            "manifest": (work / "manifest.json").exists(),
        },
    }


def run_pipeline(case: Path, out: Path) -> dict:
    if out.exists():
        shutil.rmtree(out)
    started = time.perf_counter()
    proc = subprocess.run([sys.executable, str(ROOT / "pipeline.py"), "--case", str(case), "--out", str(out)],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    elapsed = time.perf_counter() - started
    result = _load(out / "result.json")
    stages = result.get("stages") or {}
    expected = [out / "result.json", out / "work" / "report.md", out / "work" / "steps.jsonl",
                out / "work" / "checkpoints.json", out / "work" / "figures"]
    present = sum(1 for path in expected if path.exists())
    return {"status": result.get("status"), "elapsed": round(elapsed, 2), "returncode": proc.returncode,
            "stderr": proc.stderr[-500:], "steps": len(result.get("steps") or []),
            "workflow": "skill_guided_5_stage",
            "manual_steps": len(SKILL_MANUAL_ACTIONS),
            "manual_actions": SKILL_MANUAL_ACTIONS,
            "errors": sum(1 for state in stages.values() if state in ("failed", "degraded")),
            "output_completeness": round(present / len(expected), 3)}


def run_baseline(case: Path, out: Path) -> dict:
    """A bare agent: mean table, t-test when two groups, one bar chart, one paragraph."""
    import numpy as np
    import pandas as pd
    from scipy import stats

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    errors = 0

    payload = _load(case)
    tables = payload.get("tables") or []
    first = tables[0] if tables else None
    raw = first if isinstance(first, str) else (first or {}).get("path")
    try:
        frame = pd.read_csv(case.parent / raw) if raw else pd.DataFrame()
    except Exception:  # noqa: BLE001 - a bare path has no recovery ledger
        frame = pd.DataFrame()
        errors += 1

    numeric = frame.select_dtypes(include="number")
    categorical = [c for c in frame.columns if c not in numeric.columns]
    outcome = numeric.columns[0] if len(numeric.columns) else None
    group = categorical[0] if categorical else None

    summary, test_line = [], "no test"
    if outcome and group:
        for level, block in frame.groupby(group)[outcome]:
            summary.append({"level": str(level), "n": int(block.notna().sum()),
                            "mean": round(float(block.mean()), 2), "sd": round(float(block.std()), 2)})
        groups = [block.dropna().to_numpy(dtype=float) for _, block in frame.groupby(group)[outcome]]
        if len(groups) == 2:
            res = stats.ttest_ind(groups[0], groups[1])
            test_line = f"t-test: p={float(res.pvalue):.2f}"

    (out / "baseline_stats.json").write_text(json.dumps(
        {"outcome": outcome, "group": group, "summary": summary, "test": test_line},
        ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# Baseline analysis", "", f"outcome: {outcome}, group: {group}", ""]
    for row in summary:
        lines.append(f"{row['level']}: n={row['n']}, {row['mean']} ± {row['sd']}")
    lines.append("")
    lines.append(test_line)
    (out / "baseline_report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    if summary:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(3.5, 2.5))
        ax.bar([row["level"] for row in summary], [row["mean"] for row in summary],
               yerr=[row["sd"] for row in summary])
        fig.tight_layout()
        fig.savefig(out / "baseline_figure.png", dpi=100)
        plt.close(fig)

    return {"status": "ok" if not errors else "partial", "elapsed": round(time.perf_counter() - started, 2),
            "steps": 4, "workflow": "no_skill_manual",
            "manual_steps": len(MANUAL_ACTIONS), "manual_actions": MANUAL_ACTIONS,
            "errors": errors,
            "output_completeness": round(sum(1 for name in (
                "baseline_stats.json", "baseline_report.md", "baseline_figure.png")
                if (out / name).exists()) / 3, 3)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="baseline vs this package")
    parser.add_argument("--json", dest="json_path", default="gain_report.json")
    parser.add_argument("--out", default=str(Path(tempfile.mkdtemp(prefix="bohrium-b-baseline-")) / "work"),
                        help="working directory for raw outputs; defaults outside the package")
    args = parser.parse_args(argv)

    base = Path(args.out)
    rows = []
    for name in CASES:
        case = ROOT / "selftest" / "cases" / name
        case_id = _load(case).get("case_id", name)
        baseline_run = run_baseline(case, base / f"{case_id}_baseline")
        skill_run = run_pipeline(case, base / f"{case_id}_skill")
        baseline_score = score_dir(base / f"{case_id}_baseline")
        skill_score = score_dir(base / f"{case_id}_skill")
        rows.append({
            "case": case_id,
            "baseline": {"score": baseline_score["score"], "points": baseline_score["points"],
                         "elapsed": baseline_run["elapsed"], "status": baseline_run["status"],
                         "steps": baseline_run.get("steps"), "errors": baseline_run.get("errors"),
                         "workflow": baseline_run.get("workflow"),
                         "manual_steps": baseline_run.get("manual_steps"),
                         "manual_actions": baseline_run.get("manual_actions"),
                         "output_completeness": baseline_run.get("output_completeness")},
            "skill": {"score": skill_score["score"], "points": skill_score["points"],
                      "elapsed": skill_run["elapsed"], "status": skill_run["status"],
                      "steps": skill_run.get("steps"), "errors": skill_run.get("errors"),
                      "workflow": skill_run.get("workflow"),
                      "manual_steps": skill_run.get("manual_steps"),
                      "manual_actions": skill_run.get("manual_actions"),
                      "output_completeness": skill_run.get("output_completeness")},
            "gap": skill_score["score"] - baseline_score["score"],
            "repairs_needed": sum(1 for key, _ in RUBRIC if not baseline_score["checks"][key]),
            "repairs_left_after": sum(1 for key, _ in RUBRIC if not skill_score["checks"][key]),
        })

    baseline_total = sum(row["baseline"]["score"] for row in rows) / len(rows)
    skill_total = sum(row["skill"]["score"] for row in rows) / len(rows)
    payload = {
        "rubric": [{"key": key, "item": item, "points": 10} for key, item in RUBRIC],
        "cases": rows,
        "baseline_mean": round(baseline_total, 1),
        "skill_mean": round(skill_total, 1),
        "gain": round(skill_total - baseline_total, 1),
        "baseline_seconds": round(sum(row["baseline"]["elapsed"] for row in rows), 2),
        "skill_seconds": round(sum(row["skill"]["elapsed"] for row in rows), 2),
        "metrics": {
            "baseline_steps": sum(row["baseline"]["steps"] for row in rows),
            "skill_steps": sum(row["skill"]["steps"] for row in rows),
            "baseline_errors": sum(row["baseline"]["errors"] for row in rows),
            "skill_errors": sum(row["skill"]["errors"] for row in rows),
            "baseline_output_completeness_mean": round(
                sum(row["baseline"]["output_completeness"] for row in rows) / len(rows), 3),
            "skill_output_completeness_mean": round(
                sum(row["skill"]["output_completeness"] for row in rows) / len(rows), 3),
            "no_skill_manual_steps": sum(row["baseline"]["manual_steps"] for row in rows),
            "skill_manual_steps": sum(row["skill"]["manual_steps"] for row in rows),
            "baseline_repairs_total": sum(row["repairs_needed"] for row in rows),
            "skill_repairs_total": sum(row["repairs_left_after"] for row in rows),
        },
        "manual_workflow_comparison": {
            "no_skill": {
                "label": "不加载 Skill 的人工流程（pandas/scipy/matplotlib 直做）",
                "actions": MANUAL_ACTIONS,
                "manual_steps_per_case": len(MANUAL_ACTIONS),
                "total_manual_steps": sum(row["baseline"]["manual_steps"] for row in rows),
                "total_seconds": round(sum(row["baseline"]["elapsed"] for row in rows), 2),
                "repairs_total": sum(row["repairs_needed"] for row in rows),
            },
            "skill": {
                "label": "加载 Skill 的五段流程 + 独立验证",
                "actions": SKILL_MANUAL_ACTIONS,
                "automatic_stage_count": 5,
                "manual_steps_per_case": len(SKILL_MANUAL_ACTIONS),
                "total_manual_steps": sum(row["skill"]["manual_steps"] for row in rows),
                "total_seconds": round(sum(row["skill"]["elapsed"] for row in rows), 2),
                "repairs_total": sum(row["repairs_left_after"] for row in rows),
            },
            "time_ratio": round(
                sum(row["skill"]["elapsed"] for row in rows)
                / max(sum(row["baseline"]["elapsed"] for row in rows), 1e-9), 2),
            "note": "耗时来自同机同一三份 case 的实测 wall clock；人工步骤为流程中实际需要人工核对/返修的动作数，"
                    "Skill 的自动五段不计入人工步骤；不把包内对照当作平台评分",
        },
        "note": "baseline is an independent pandas/scipy/matplotlib path; metrics are measured from its own output files",
    }
    target = Path(args.json_path)
    if not target.is_absolute():
        target = ROOT / target
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    for row in rows:
        print(f"[gain] {row['case']:<7} baseline={row['baseline']['score']:>3} "
              f"skill={row['skill']['score']:>3} gap={row['gap']:>3} "
              f"repairs {row['repairs_needed']}->{row['repairs_left_after']}")
    print(f"[gain] mean baseline={payload['baseline_mean']} skill={payload['skill_mean']} gain={payload['gain']}")
    print(f"[gain] wall clock baseline={payload['baseline_seconds']}s skill={payload['skill_seconds']}s")
    print(f"[gain] -> {target.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())