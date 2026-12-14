"""Stage 5 — report assembled from stats.json, then verified.

Two rules, both enforced by code rather than by discipline:

1. Every number in the prose comes from a placeholder filled out of stats.json.
2. After rendering, every numeric token in the text is looked up in the stats and
   cleaning documents. A number that cannot be found is a defect, not a typo.

    python pipeline/s5_report.py --work work
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import Stage, load_rules, read_json, update_manifest, write_json  # noqa: E402

PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def fill(template: str, values: dict) -> str:
    """Replace every known placeholder; leave unknown ones visible on purpose."""
    def repl(match):
        key = match.group(1)
        return str(values[key]) if key in values else match.group(0)

    return PLACEHOLDER.sub(repl, str(template))


def _collect_numbers(payload, out: set[float]) -> None:
    if isinstance(payload, dict):
        for value in payload.values():
            _collect_numbers(value, out)
    elif isinstance(payload, list):
        for value in payload:
            _collect_numbers(value, out)
    elif isinstance(payload, bool) or payload is None:
        return
    elif isinstance(payload, (int, float)):
        out.add(round(float(payload), 6))
    elif isinstance(payload, str):
        for token in NUMBER.findall(payload):
            try:
                out.add(round(float(token), 6))
            except ValueError:
                pass


def allowed_numbers(*documents) -> set[float]:
    """Every number in the documents, plus its rounded variants.

    The rounded variants are what let the report print 35.841 while the source of
    truth stays 35.840833 — same number, fewer decimals, still traceable.
    """
    out: set[float] = set()
    for doc in documents:
        _collect_numbers(doc, out)
    variants = set(out)
    for value in out:
        for digits in range(1, 7):
            variants.add(round(value, digits))
    return variants


def verify_numbers(text: str, allowed: set[float], whitelist: list[str]) -> dict:
    extra = set()
    for item in whitelist:
        try:
            extra.add(round(float(item), 6))
        except ValueError:
            continue
    universe = allowed | extra
    unmatched, found = [], 0
    for match in NUMBER.finditer(text):
        token = match.group(0)
        try:
            value = float(token)
        except ValueError:
            continue
        found += 1
        if round(value, 6) in universe:
            continue
        if any(abs(value - candidate) <= max(1e-6, abs(candidate) * 1e-9) for candidate in universe):
            continue
        # a year or a version-like integer is prose, not a statistic
        if re.fullmatch(r"(19|20)\d{2}", token):
            continue
        unmatched.append(token)
    return {"numbers_found": found, "unmatched": unmatched[:40],
            "unmatched_count": len(unmatched), "verified": not unmatched}


def fmt_num(value, digits: int = 3) -> str:
    """Three decimals for display; the exact value stays in stats.json for tracing."""
    if value is None:
        return "—"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    return f"{value:.{digits}f}"


def fmt_p(value) -> str:
    if value is None:
        return "—"
    value = float(value)
    return f"{value:.4f}" if value >= 0.001 else f"{value:.2e}"


def _basename(import_doc: dict) -> str:
    """The report names the input file, never the directory the run happened in."""
    names = [Path(str(t.get("path", ""))).name for t in import_doc.get("tables", []) if t.get("path")]
    return "、".join(names) or "（未记录）"


def descriptive_table(desc: list[dict]) -> str:
    f3 = fmt_num

    lines = ["| 水平 | n | 中心值 | 离散度 | 95% CI | 范围 | 正态 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for row in desc:
        centre = f"{f3(row['centre'])} ({row['centre_kind']})"
        spread = f"{f3(row['spread'])} ({row['spread_kind'].upper()})"
        ci = f"[{f3(row['ci95'][0])}, {f3(row['ci95'][1])}]"
        lines.append(f"| {row['level']} | {row['n']} | {centre} | {spread} | {ci} | "
                     f"{f3(row['min'])} – {f3(row['max'])} | {'是' if row['normal'] else '否'} |")
    return "\n".join(lines)


def rationale_lines(rationale: list[dict]) -> list[str]:
    """Turn the decision trace into sentences a reader can check against stats.yaml."""
    lines = []
    for item in rationale[:12]:
        decision = item.get("decision")
        if decision == "test_selection":
            verdict = "条件满足" if item.get("pass") else "条件不满足"
            lines.append(f"- 候选规则 `{item.get('rule')}`：{item.get('clause')} 期望 {item.get('expected')}，"
                         f"实际 {item.get('actual')}，{verdict}")
        elif decision == "test_choice":
            lines.append(f"- 最终选定 `{item.get('test')}`，依据为 stats.yaml 中第一条全部条件命中的规则 `{item.get('rule')}`")
        elif decision == "normality":
            states = item.get("result", {})
            failed = [k for k, v in states.items() if not v]
            lines.append(f"- 正态性检验 `{item.get('chosen')}`（α={item.get('alpha')}）："
                         f"{'全部水平未拒绝正态' if not failed else '以下水平拒绝正态：' + '、'.join(failed)}")
        elif decision == "variance":
            lines.append(f"- 方差齐性 `{item.get('chosen')}`：p={fmt_p(item.get('p'))}，"
                         f"{'方差齐' if item.get('equal') else '方差不齐'}")
        elif decision == "multiplicity":
            lines.append(f"- 多重比较 `{item.get('chosen')}`：{item.get('comparisons')} 对")
        else:
            payload = {k: v for k, v in item.items() if k != "decision"}
            lines.append(f"- {decision}：{payload}")
    return lines


def build_values(stats_doc: dict, clean_doc: dict, figure_meta: dict, import_doc: dict,
                figure_spec: dict | None = None) -> dict:
    rules = load_rules()
    report_rules = rules["report"]
    settings = stats_doc["settings"]
    test = stats_doc["test"]
    structure = stats_doc["structure"]
    ledger = {row["rule"]: row for row in clean_doc.get("ledger", [])}

    normal_states = {k: v.get("normal") for k, v in structure["normality"].items()}
    normality_summary = "；".join(f"{k}: p={fmt_p(v['p'])}" if v.get("p") is not None else f"{k}: 样本不足"
                                  for k, v in structure["normality"].items()) or "无分组，未检验"
    variance_summary = (f"Levene p={fmt_p(structure['levene']['p'])}，"
                        f"{'方差齐' if structure['variance_equal'] else '方差不齐'}"
                        if structure.get("levene") else "组数不足，未检验")

    sentence_template = report_rules["test_sentence"].get(test["name"], report_rules["test_sentence"]["none"])
    sentence = fill(sentence_template, {
        "df": test.get("df"), "df1": test.get("df1"), "df2": test.get("df2"),
        "stat": fmt_num(test.get("stat")), "p": fmt_p(test.get("p")),
        "effect": fmt_num(test.get("effect")),
        "min_group_n": settings.get("min_group_n"), "min_total_n": settings.get("min_total_n"),
    })

    if test["name"] in ("insufficient", "none"):
        # No test ran, so quoting an effect size or a correction here would invent a
        # conclusion the data does not support.
        method_conclusion = (f"样本量不满足检验条件，未选检验；不报告效应量，也不做多重比较校正，"
                             f"置信水平 {settings['ci_level']} 仅用于描述性区间。")
    else:
        method_conclusion = (f"据此选择 {test['name']}，效应量 {test.get('effect_name') or '无'}，"
                             f"多重比较校正 {settings['correction']}，置信水平 {settings['ci_level']}。")

    error_mode = ((figure_spec or {}).get("annotations", {}).get("error_bar", {}) or {}).get("kind", "sd")
    significance = (figure_spec or {}).get("annotations", {}).get("significance", {}) or {}
    caption_key = "figure_caption" if significance.get("tested") else "figure_caption_untested"
    caption = fill(report_rules[caption_key], {
        "outcome_field": stats_doc["outcome_field"],
        "centre": "均值" if error_mode == "sd" else "中位数",
        "spread": "标准差" if error_mode == "sd" else "四分位距",
        "correction": settings["correction"],
        "alpha": settings["alpha"],
    })
    if significance.get("approximate"):
        # A non-transitive comparison set has no exact letter solution; say so in the
        # caption instead of letting the reader assume a clean partition.
        caption += f"（{significance.get('note') or '字母为近似解'}）"
    elif significance.get("tested") and not significance.get("letters"):
        caption += f"（{significance.get('note') or '存在非传递比较，已改为逐对标注'}）"

    uncertainty = stats_doc.get("uncertainty") or ["未发现需要特别说明的不确定性"]
    # The header the analyst saw carries the unit ("Petal length (cm)"); the internal
    # key does not. Print the header form, because a bare "petal length" is ambiguous.
    declared = {o.get("role"): o.get("declared_as") for o in (import_doc.get("overrides") or [])}
    outcome_label = declared.get("outcome") or stats_doc["outcome_field"]
    group_label = declared.get("group") or stats_doc.get("group_field") or ""
    if group_label:
        question = (f"本报告比较 `{outcome_label}` 在 `{group_label}` 各水平间的差异，"
                    f"数据来自 `{_basename(import_doc)}`，可用行 {structure['n_rows']} 行。")
    else:
        question = (f"本报告对 `{outcome_label}` 的整体分布做描述统计（数据集中没有分组变量），"
                    f"数据来自 `{_basename(import_doc)}`，可用行 {structure['n_rows']} 行。")
    return {
        "outcome_field": stats_doc["outcome_field"],
        "outcome_label": outcome_label,
        "group_field": stats_doc["group_field"] or "（无分组）",
        "group_label": group_label or "（无分组）",
        "question_sentence": question,
        "source_files": _basename(import_doc),
        "rows_used": structure["n_rows"],
        "rows_read": import_doc.get("rows_in", structure["n_rows"]),
        "duplicates_removed": ledger.get("drop_duplicate_rows", {}).get("detail", {}).get("duplicates_removed", 0)
        + ledger.get("drop_duplicate_keys", {}).get("detail", {}).get("duplicates_removed", 0),
        "missing_outcome_dropped": ledger.get("drop_missing_outcome", {}).get("detail", {}).get("dropped", 0),
        "outliers_flagged": clean_doc.get("outliers", {}).get("flagged", 0),
        "outlier_rule": f"{clean_doc.get('outliers', {}).get('method')} 判定，阈值见 rules/cleaning.yaml",
        "cleaning_order": " → ".join(clean_doc.get("ledger", [{}])[i]["rule"]
                                     for i in range(len(clean_doc.get("ledger", [])))),
        "normality_test": stats_doc["assumptions"]["normality"]["test"],
        "alpha": settings["alpha"],
        "normality_summary": normality_summary,
        "variance_test": stats_doc["assumptions"]["variance"]["test"],
        "variance_summary": variance_summary,
        "test_name": test["name"],
        "effect_name": test.get("effect_name") or "无",
        "method_conclusion": method_conclusion,
        "correction": settings["correction"],
        "ci_level": settings["ci_level"],
        "descriptive_table": descriptive_table(stats_doc["descriptive"]),
        "test_sentence": sentence,
        "figure_path": Path(figure_meta["primary_figure"]).name if figure_meta.get("primary_figure") else "",
        "figure_caption": caption,
        "uncertainty_list": "\n".join(f"- {item}" for item in uncertainty),
    }


def run(work: Path) -> dict:
    rules = load_rules()
    work = Path(work)
    stage = Stage("report", work)
    stats_doc = read_json(work / "stats.json")
    clean_doc = read_json(work / "clean_report.json")
    import_doc = read_json(work / "import_report.json")
    figure_meta = read_json(work / "figure_report.json") if (work / "figure_report.json").exists() else {}
    for path in ("stats.json", "clean_report.json", "import_report.json"):
        stage.add_input(work / path)

    figure_spec = read_json(work / "figure_spec.json") if (work / "figure_spec.json").exists() else {}
    values = build_values(stats_doc, clean_doc, figure_meta, import_doc, figure_spec)
    chunks = [f"# 分析报告 — {stats_doc.get('case_id', 'case')}", ""]
    for section in rules["report"]["sections"]:
        chunks.append(f"## {section['title']}")
        chunks.append("")
        chunks.append(fill(section["body"], values).strip())
        chunks.append("")
    if stats_doc.get("posthoc"):
        chunks.append("## 附：事后两两比较")
        chunks.append("")
        chunks.append("| A | B | 方法 | 统计量 | p | p(校正) | 显著 |")
        chunks.append("| --- | --- | --- | --- | --- | --- | --- |")
        for pair in stats_doc["posthoc"]:
            chunks.append(f"| {pair['a']} | {pair['b']} | {pair['method']} | {fmt_num(pair.get('stat'))} | "
                          f"{fmt_p(pair.get('p'))} | {fmt_p(pair.get('p_adj'))} | "
                          f"{'是' if pair.get('significant') else '否'} |")
        chunks.append("")
    if stats_doc.get("rationale"):
        chunks.append("## 附：方法与依据")
        chunks.append("")
        for line in rationale_lines(stats_doc["rationale"]):
            chunks.append(line)
        chunks.append("")
    text = "\n".join(chunks)
    report_path = work / "report.md"
    report_path.write_text(text, encoding="utf-8", newline="\n")
    stage.add_output(report_path)

    allowed = allowed_numbers(stats_doc, clean_doc, import_doc)
    check = verify_numbers(text, allowed, rules["report"].get("number_whitelist", []))
    check["allowed_number_count"] = len(allowed)
    write_json(work / "report_verify.json", check)
    stage.add_output(work / "report_verify.json")

    status = "ok" if check["verified"] else "partial"
    update_manifest(work, stage.finish(status, rows_out=struct_len(text),
                                       note=None if check["verified"] else
                                       f"{check['unmatched_count']} numbers in the text are not traceable to stats.json"))
    print(f"[report] {report_path} ({len(text)} chars), numbers verified: {check['verified']}")
    return {"path": str(report_path), "verify": check, "status": status}


def struct_len(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage 5: report")
    ap.add_argument("--work", default="work")
    args = ap.parse_args(argv)
    out = run(Path(args.work))
    return 0 if out["verify"]["verified"] else 5


if __name__ == "__main__":
    raise SystemExit(main())

