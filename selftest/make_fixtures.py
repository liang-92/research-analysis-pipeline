"""Create the two failure fixtures outside the package.

    python selftest/make_fixtures.py --out %TEMP%\\bohrium-failure

The output directory is scratch space. Nothing is written into the package.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


def write_case(base: Path, case_id: str, header: list[str], rows: list[list],
               expected_units: dict | None = None) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    with open(base / "data.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    case = {"case_id": case_id, "tables": ["data.csv"]}
    if expected_units:
        case["expected_units"] = expected_units
    path = base / "case.json"
    path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build(base: Path) -> dict:
    missing = write_case(
        base / "failure_matrix" / "missing_field", "missing_field",
        ["sample_id", "label"],
        [["s1", "alpha"], ["s2", "beta"], ["s3", "gamma"]],
    )
    unit_rows = []
    for group, start in (("A", 10.0), ("B", 12.0), ("C", 14.0)):
        for index in range(4):
            unit_rows.append([f"{group}{index}", start + index * 0.5, group])
    unit = write_case(
        base / "failure_matrix" / "unit_mismatch", "unit_mismatch",
        ["sample_id", "value(mg/L)", "group"], unit_rows,
        expected_units={"value": "g/L"},
    )
    return {"missing_field": str(missing), "unit_mismatch": str(unit)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="create failure fixtures outside the package")
    parser.add_argument("--out", default=str(Path.cwd() / "_failure_fixtures"))
    args = parser.parse_args(argv)
    paths = build(Path(args.out))
    print(json.dumps({"ok": True, "out": str(Path(args.out)), "cases": paths}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())