"""Contract guard: four contracts, checked before anything is claimed.

1. package contract — the entry SKILL.md exists and declares its name.
2. case contract   — case.json parses and every table it names can be opened.
3. result contract — result.json has the shape the platform reads.
4. report contract — every number in report.md traces back to a machine document.

    python pipeline/contract_guard.py --case selftest/cases/case_normal.json --out "%TEMP%/b-guard"

Exit code 0 means every contract held; 1 means at least one broke, and the
broken clauses are printed rather than swallowed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RESULT_KEYS = ["case_id", "status", "stages", "failures", "checkpoints", "artifacts", "reproduce",
               "sources", "uncertainty", "change_records", "steps_file", "steps"]
STAGE_NAMES = ["import", "clean", "stats", "figure", "report"]
STAGE_STATES = {"ok", "degraded", "failed", "skipped_failed_upstream", "skipped", "skipped_resume", "partial"}


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def check_package() -> dict:
    problems = []
    entry = ROOT / "SKILL.md"
    if not entry.exists():
        problems.append("SKILL.md missing at package root")
    else:
        text = entry.read_text(encoding="utf-8")
        if not text.startswith("---"):
            problems.append("SKILL.md has no frontmatter block")
        else:
            head = text.split("---")[1]
            if "name:" not in head:
                problems.append("SKILL.md frontmatter has no name")
            if "description:" not in head:
                problems.append("SKILL.md frontmatter has no description")
        if entry.stat().st_size > 8 * 1024:
            problems.append(f"SKILL.md is {entry.stat().st_size} bytes, over the 8KB budget")
    for relative in ["pipeline.py", "rules/schema.yaml", "rules/cleaning.yaml", "rules/stats.yaml",
                     "rules/report.yaml"]:
        if not (ROOT / relative).exists():
            problems.append(f"missing required file: {relative}")
    return {"contract": "package", "ok": not problems, "problems": problems}


def check_case(case_path: Path) -> dict:
    problems = []
    payload = {}
    if not case_path.exists():
        return {"contract": "case", "ok": False, "problems": [f"case file not found: {case_path}"]}
    try:
        payload = _read_json(case_path)
    except Exception as error:  # noqa: BLE001 - a broken case.json is the thing being checked
        return {"contract": "case", "ok": False, "problems": [f"case.json is not valid JSON: {error}"]}

    if not payload.get("case_id"):
        problems.append("case.json has no case_id")
    tables = payload.get("tables") or []
    if not tables:
        problems.append("case.json lists no tables")
    for index, table in enumerate(tables):
        # Two shapes are legal: a bare relative path, or {"path", "role"}.
        entry = {"path": table} if isinstance(table, str) else table
        raw = entry.get("path") if isinstance(entry, dict) else None
        if not raw:
            problems.append("a table entry has no path")
            continue
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = case_path.parent / raw
        if not candidate.exists():
            problems.append(f"table not found: {raw}")
        if entry.get("role") not in (None, "main", "aux"):
            problems.append(f"unknown table role: {entry.get('role')}")
        if index == 0 and entry.get("role") == "aux":
            problems.append("the first table must be the main table")
    return {"contract": "case", "ok": not problems, "problems": problems, "tables": len(tables)}


def check_result(out: Path) -> dict:
    problems = []
    path = out / "result.json"
    if not path.exists():
        return {"contract": "result", "ok": False, "problems": ["result.json was not written"]}
    payload = _read_json(path)
    for key in RESULT_KEYS:
        if key not in payload:
            problems.append(f"result.json misses key: {key}")
    stages = payload.get("stages") or {}
    for name in STAGE_NAMES:
        if name not in stages:
            problems.append(f"result.json does not report stage: {name}")
        elif stages[name] not in STAGE_STATES:
            problems.append(f"stage {name} has unknown state: {stages[name]}")
    status = payload.get("status")
    if status not in {"ok", "partial", "failed"}:
        problems.append(f"status outside the contract: {status}")
    checkpoint = payload.get("checkpoints") or {}
    if status == "ok" and checkpoint.get("verdict") != "pass":
        problems.append("status is ok while checkpoints did not pass")
    if status in {"partial", "failed"} and not ((payload.get("failures") or {}) or payload.get("degradation")):
        problems.append(f"status is {status} but failures/degradation is empty — the reason must be recorded")
    for name, raw in (payload.get("artifacts") or {}).items():
        if not Path(raw).exists():
            problems.append(f"artifact {name} points at a missing file: {raw}")
    return {"contract": "result", "ok": not problems, "problems": problems, "status": status}


def check_report(out: Path) -> dict:
    problems = []
    verify_path = out / "work" / "report_verify.json"
    report_path = out / "work" / "report.md"
    if not report_path.exists():
        return {"contract": "report", "ok": False, "problems": ["report.md was not written"]}
    if not verify_path.exists():
        return {"contract": "report", "ok": False, "problems": ["report_verify.json missing: numbers unverified"]}
    verify = _read_json(verify_path)
    if not (verify.get("verified") or verify.get("numbers_verified")):
        problems.append(f"report has untraceable numbers: {verify.get('untraceable')}")
    if not verify.get("allowed_number_count"):
        problems.append("no traceable numbers were found at all — the report is probably empty")
    text = report_path.read_text(encoding="utf-8")
    for required in ["## 数据与清洗", "## 统计方法", "## 结果"]:
        if required not in text:
            problems.append(f"report section missing: {required}")
    return {"contract": "report", "ok": not problems, "problems": problems,
            "numbers_found": verify.get("numbers_found"), "verified": verify.get("verified")}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="check the four contracts")
    parser.add_argument("--case", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--json", dest="json_path", default=None)
    args = parser.parse_args(argv)

    out = Path(args.out)
    results = [check_package(), check_case(Path(args.case)), check_result(out), check_report(out)]
    verdict = all(item["ok"] for item in results)
    payload = {"verdict": "pass" if verdict else "fail", "contracts": results}
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    for item in results:
        print(f"[contract] {item['contract']:<8} {'ok' if item['ok'] else 'FAIL'}")
        for problem in item["problems"]:
            print(f"           - {problem}")
    print(f"[contract] verdict={'pass' if verdict else 'fail'}")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())