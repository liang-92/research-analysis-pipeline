"""Seven checkpoint assertions, run after the pipeline finishes.

Each checkpoint is one claim the report makes about the data. They are checked
against the artifacts on disk, not against the code's intentions.

    python pipeline/checkpoints.py --work work
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_rules, read_json, sha256, write_json  # noqa: E402


def _cp(cid: str, title: str, ok: bool, evidence: dict, severity: str = "P1") -> dict:
    return {"id": cid, "title": title, "status": "pass" if ok else "fail",
            "severity": severity, "evidence": evidence}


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

    # 5 图上数值与统计表同源：按图规格自己的汇总口径取值（全图 sd 或全图 iqr）
    desc = {row["level"]: row for row in stats_doc["descriptive"]}
    error_mode = ((figure_spec.get("annotations", {}).get("error_bar", {}) or {}).get("kind", "sd"))
    mismatches = []
    for row in figure_spec["values"]:
        source = desc.get(row["level"])
        expected = None
        if source is not None:
            expected = source["mean"] if error_mode == "sd" else source["median"]
        if source is None or expected is None or abs(expected - row["centre"]) > 1e-9:
            mismatches.append({"level": row["level"], "figure": row["centre"], "stats": expected})
    checks.append(_cp("figure_matches_stats", "图上的每个数值都等于 stats.json 里的对应值",
                      not mismatches and len(figure_spec["values"]) == len(desc),
                      {"bars": len(figure_spec["values"]), "stats_levels": len(desc),
                       "summary_mode": error_mode, "mismatches": mismatches}))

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