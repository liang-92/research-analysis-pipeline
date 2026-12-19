"""Stage 1 — import, align fields, join tables.

Reads every table the case declares, normalises headers, infers types, assigns a
role to each column, aligns primary keys and writes:

    work/imported.csv      the joined, typed table
    work/field_map.json    one row per source column with its role and status
    work/import_report.json row counts per table, unmatched keys, join outcome

    python pipeline/s1_import.py --case case.json --work work
    python pipeline/s1_import.py --table data.csv --work work
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (FieldMissingError, Stage, load_rules, natural_sort, read_json, read_table,
                     update_manifest, write_json)  # noqa: E402


def load_case(case_path: Path | None) -> dict:
    if not case_path or not Path(case_path).exists():
        return {}
    return read_json(Path(case_path))


def case_tables(case: dict, explicit: str | None, base: Path | None = None) -> list[Path]:
    """Table paths are resolved against the case.json directory when relative."""
    if explicit:
        return [Path(explicit)]
    tables = case.get("tables") or case.get("inputs") or []
    paths = []
    for item in tables:
        candidate = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
        if candidate:
            path = Path(candidate)
            if not path.is_absolute() and base is not None:
                path = Path(base) / path
            paths.append(path)
    if not paths:
        for key in ("data_path", "data", "table"):
            value = case.get(key)
            if isinstance(value, str):
                path = Path(value)
                if not path.is_absolute() and base is not None:
                    path = Path(base) / path
                paths.append(path)
                break
    return paths


def normalise_headers(df: pd.DataFrame, schema: dict) -> tuple[pd.DataFrame, list[dict]]:
    cfg = schema["normalisation"]
    unit_re = re.compile(schema["unit_pattern"])
    meta, seen, renames = [], {}, {}
    for raw in df.columns:
        label = str(raw)
        if cfg["strip_bom"]:
            label = label.replace("\ufeff", "")
        label = label.strip()
        unit = ""
        if cfg["strip_unit_from_header"]:
            hit = unit_re.search(label)
            if hit:
                unit = hit.group(1).strip()
                label = label[: hit.start()].strip()
        key = label
        if cfg["collapse_spaces"]:
            key = re.sub(r"\s+", " ", key)
        if cfg["casefold"]:
            key = key.casefold()
        key = key or "unnamed"
        if key in seen:
            seen[key] += 1
            key = f"{key}_{seen[key]}"
        else:
            seen[key] = 1
        renames[raw] = key
        meta.append({"raw_label": str(raw).strip(), "key": key, "unit": unit, "type": "unknown",
                     "role": None, "status": "unused", "n_missing": 0, "n_unique": 0, "notes": []})
    return df.rename(columns=renames), meta


def _numeric(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    cleaned = series.astype(str).str.replace(r"[,\s%]", "", regex=True)
    return pd.to_numeric(cleaned, errors="coerce")


def infer_types(df: pd.DataFrame, meta: list[dict], schema: dict) -> tuple[pd.DataFrame, list[dict]]:
    ti = schema["type_inference"]
    out = df.copy()
    for col in meta:
        s = out[col["key"]]
        nonnull = s.notna().sum()
        col["n_missing"] = int(s.isna().sum())
        col["n_unique"] = int(s.nunique(dropna=True))
        if nonnull == 0:
            col["type"] = "empty"
            continue
        numeric = _numeric(s)
        if float(numeric.notna().sum()) / float(nonnull) >= ti["numeric_parse_ratio"]:
            out[col["key"]] = numeric
            col.update(type="numeric", n_unique=int(numeric.nunique(dropna=True)))
            continue
        parsed = pd.to_datetime(s, errors="coerce", format="mixed")
        if float(parsed.notna().sum()) / float(nonnull) >= ti["datetime_parse_ratio"] and col["n_unique"] > 2:
            out[col["key"]] = parsed
            col["type"] = "time"
            continue
        ratio = col["n_unique"] / max(int(nonnull), 1)
        col["type"] = "id" if ratio > ti["id_unique_ratio"] and col["n_unique"] > 12 else "nominal"
    return out, meta


def _strip_unit(text: str) -> str:
    return re.sub(r"\s*[（(][^)）]*[)）]\s*$", "", str(text)).strip().casefold()


def _norm_unit(text: str) -> str:
    """Standardise unit spelling before comparison.

    Handles case, micro signs, unicode minus/superscripts, spacing, middle dots,
    ``^`` and simple ``a/b`` vs ``a b-1`` notation. It deliberately does NOT convert
    between different prefixes (mg/L and g/L stay different): mismatches are kept
    as anomalies instead of inventing a numeric factor.
    """
    value = str(text or "").strip().casefold()
    value = value.replace("μ", "u").replace("µ", "u")
    value = value.replace("−", "-").replace("–", "-").replace("—", "-")
    for sup, digit in zip("⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "-0123456789"):
        value = value.replace(sup, digit)
    value = value.replace("^", "").replace("·", "").replace("_", "").replace(".", "")
    value = re.sub(r"\s+", "", value)
    if "/" in value and value.count("/") == 1:
        numerator, denominator = value.split("/")
        value = f"{numerator}{denominator}-1"
    return value


def check_units(case: dict, frame: pd.DataFrame, meta: list[dict]) -> dict:
    """Compare declared units with header units, recording mismatches as anomalies.

    The comparison normalises spelling variants first. Any remaining difference is
    recorded in ``mismatches`` and carried into result anomalies/uncertainty, but it
    does not block the inferential path: this restores the first-round baseline
    where a unit string difference is evidence, not a hard failure.
    """
    expected = (case or {}).get("expected_units") or {}
    checked, mismatches = [], []
    for declared_name, declared_unit in expected.items():
        resolved = _resolve_column(frame, str(declared_name))
        if resolved is None:
            mismatches.append({"column": str(declared_name), "declared": str(declared_unit),
                               "observed": None, "reason": "column not found"})
            continue
        column = next((item for item in meta if item["key"] == resolved), {})
        observed = column.get("unit", "")
        ok = _norm_unit(observed) == _norm_unit(declared_unit)
        checked.append({"column": resolved, "declared": str(declared_unit), "observed": observed,
                        "declared_normalized": _norm_unit(declared_unit),
                        "observed_normalized": _norm_unit(observed), "ok": ok})
        if not ok:
            mismatches.append({"column": resolved, "declared": str(declared_unit),
                               "observed": observed, "reason": "unit string differs after normalisation"})
    return {
        "ok": not mismatches,
        "policy": "record_and_continue",
        "checked": checked,
        "mismatches": mismatches,
        "note": "spelling variants are normalised; mismatches are recorded as anomalies and do not block the flow",
    }


def _resolve_column(df: pd.DataFrame, wanted: str) -> str | None:
    """Find the column a case names, tolerating case, spacing and units.

    A case written by a person says "Cultivar" or "Petal length (cm)" while the
    loader keys that column "cultivar"; demanding an exact key match throws the
    declaration away and silently falls back to guessing.
    """
    if wanted in df.columns:
        return wanted
    target = _strip_unit(wanted)
    for col in df.columns:
        if _strip_unit(col) == target:
            return col
    for col in df.columns:
        if _strip_unit(col).startswith(target):
            return col
    return None


def _alias_hit(alias: str, key: str) -> int:
    """Score an alias against a normalised header key.

    A prompt does not match a word: "id" is a substring of "width", so plain
    substring matching makes every measurement called *width* look like a primary
    key, and deduplicating on it deletes most of the table. Latin aliases therefore
    have to match a whole token; CJK aliases are matched as substrings because those
    headers rarely carry separators at all.
    """
    alias_c = alias.casefold()
    if alias_c.isascii() and "_" not in alias_c:
        tokens = [t for t in re.split(r"[^0-9a-z]+", key) if t]
        return len(alias_c) if alias_c in tokens else 0
    return len(alias_c) if alias_c in key else 0


def assign_roles(df: pd.DataFrame, meta: list[dict], schema: dict) -> dict:
    """Alias hit first, then a structural fallback. Deterministic either way."""
    roles = {}
    for role, aliases in schema["roles"].items():
        candidates = []
        for col in meta:
            if col["type"] in ("empty",):
                continue
            hit = max((_alias_hit(a, col["key"]) for a in aliases), default=0)
            if hit:
                candidates.append((hit, col))
        if candidates:
            candidates.sort(key=lambda pair: (-pair[0], pair[1]["key"]))
            roles[role] = candidates[0][1]["key"]
            for col in meta:
                if col["key"] == roles[role]:
                    col["role"] = role
    # structural fallback for whatever is still unassigned
    numeric_cols = [c for c in meta if c["type"] == "numeric" and not c["role"]]
    if "outcome" not in roles and numeric_cols:
        numeric_cols.sort(key=lambda c: (-c["n_unique"], c["key"]))
        best = numeric_cols[0]
        roles["outcome"] = best["key"]
        best["role"] = "outcome"
    nominal_cols = [c for c in meta if c["type"] == "nominal" and not c["role"]
                    and 2 <= c["n_unique"] <= schema["type_inference"]["nominal_max_unique"]]
    if "group" not in roles and nominal_cols:
        nominal_cols.sort(key=lambda c: (c["n_unique"], c["key"]))
        best = nominal_cols[0]
        roles["group"] = best["key"]
        best["role"] = "group"
    return roles


def mark_statuses(meta: list[dict], roles: dict) -> None:
    label = {"key": "used_as_key", "group": "used_as_group", "outcome": "used_as_outcome",
             "time": "used_as_time", "covariate": "used_as_covariate"}
    for col in meta:
        role = col.get("role")
        if role in label:
            col["status"] = label[role]
        elif col["type"] == "empty":
            col["status"] = "dropped_empty"
        elif col["n_unique"] <= 1:
            col["status"] = "dropped_constant"
        elif col["type"] in ("id",) and role != "key":
            col["status"] = "unused"
        elif col["type"] == "numeric" and col["n_unique"] == 0:
            col["status"] = "dropped_unparsable"
        else:
            col["status"] = "unused"


def run(case: dict, tables: list[Path], work: Path) -> dict:
    rules = load_rules()
    schema = rules["schema"]
    work.mkdir(parents=True, exist_ok=True)
    stage = Stage("import", work)
    nulls = {str(v).casefold() for v in schema["nulls"]}

    frames, reports, metas = [], [], []
    total_read = 0
    for index, path in enumerate(tables, start=1):
        stage.add_input(path)
        df, log = read_table(path, nulls=nulls)
        df, meta = normalise_headers(df, schema)
        df, meta = infer_types(df, meta, schema)
        for col in df.columns:
            df[col] = df[col].where(~df[col].astype(str).str.strip().str.casefold().isin(nulls), other=np.nan)
        frames.append(df)
        reports.append(log)
        metas.append(meta)
        total_read += int(len(df))
    # rows_in is the primary table, not the sum: joining two 24-row tables does not
    # make 48 observations.
    stage.rows_in = int(len(frames[0]))

    merged = frames[0]
    role_table = metas[0]
    if len(frames) > 1:
        base_roles = assign_roles(merged, role_table, schema)
        key = base_roles.get(schema["join"]["key_role"])
        if key:
            for extra, meta in zip(frames[1:], metas[1:]):
                extra_roles = assign_roles(extra, meta, schema)
                right_key = extra_roles.get(schema["join"]["key_role"]) or key
                if right_key != key:
                    extra = extra.rename(columns={right_key: key})
                before = len(merged)
                merged = merged.merge(extra, on=key, how=schema["join"]["how"], suffixes=("", "_t2"))
                matched = merged[merged[key].isin(extra[key])].shape[0]
                stage.notes.append(f"joined {len(frames[1])} rows on '{key}': {before} -> {len(merged)}, "
                                   f"{matched} matched keys")
                for col in meta:
                    col["notes"].append("from secondary table")
                role_table = role_table + [c for c in meta if c["key"] != key]
        else:
            stage.notes.append("multiple tables but no key column; kept the first table only")

    roles = assign_roles(merged, role_table, schema)
    # The caller (the agent) may overrule role detection; every overrule is recorded
    # so a disagreement between the model and the rules stays visible.
    overrides = (case or {}).get("overrides") or {}
    applied = []
    missing_overrides = []
    for role_name in ("outcome", "group"):
        wanted = overrides.get(role_name)
        if not wanted:
            continue
        resolved = _resolve_column(merged, wanted)
        if resolved is None:
            stage.notes.append(f"override for {role_name} ignored: column {wanted!r} not present")
            missing_overrides.append({"role": role_name, "requested": wanted,
                                      "columns_seen": [c["key"] for c in role_table]})
            continue
        roles[role_name] = resolved
        applied.append({"role": role_name, "column": resolved, "declared_as": wanted,
                        "source": "case.json#overrides"})
        if role_name == "group" and pd.api.types.is_numeric_dtype(merged[resolved]):
            n_levels = int(merged[resolved].nunique(dropna=True))
            stage.notes.append(
                f"group column {resolved!r} is numeric with {n_levels} distinct values; "
                "treated as that many levels because the case declares it as the grouping factor")
            roles["group_is_coded"] = True
    mark_statuses(role_table, roles)
    unit_check = check_units(case, merged, role_table)
    if not unit_check["ok"]:
        stage.notes.append(
            f"unit mismatch: {unit_check['mismatches']}; recorded as anomaly/uncertainty, "
            "inferential test continues under record_and_continue")
    if applied:
        stage.notes.append(f"overrides applied: {applied}")

    if missing_overrides:
        stage.finish("failed", rows_out=0, note=f"declared override column(s) missing: {missing_overrides}")
        update_manifest(work, stage.finish("failed", rows_out=0,
                                          note=f"declared override column(s) missing: {missing_overrides}"))
        write_json(work / "import_report.json", {"ok": False, "error": "missing_override_column",
                                                 "missing": missing_overrides,
                                                 "columns": [c["key"] for c in role_table],
                                                 "unit_check": unit_check})
        raise FieldMissingError(
            f"declared column(s) missing from table: {[m['requested'] for m in missing_overrides]}; "
            f"columns seen: {[c['key'] for c in role_table]}",
            missing=[m["requested"] for m in missing_overrides], missing_overrides=missing_overrides,
            columns_seen=[c["key"] for c in role_table], stage="import", action="rejected")

    required_missing = [r for r in schema["required_roles"] if r not in roles]
    if required_missing:
        entry = stage.finish("failed", rows_out=0,
                             note=f"missing required role(s): {required_missing}; "
                                  f"columns seen: {[c['key'] for c in role_table]}")
        update_manifest(work, entry)
        write_json(work / "import_report.json", {"ok": False, "error": "missing_required_role",
                                                 "missing": required_missing,
                                                 "columns": [c["key"] for c in role_table],
                                                 "unit_check": unit_check})
        columns_seen = [c["key"] for c in role_table]
        raise FieldMissingError(
            f"missing required role(s): {required_missing}; columns seen: {columns_seen}",
            missing=required_missing, columns_seen=columns_seen,
            missing_roles=required_missing, stage="import",
        )

    outcome = roles["outcome"]
    group = roles.get("group")
    if group:
        merged[group] = merged[group].astype(str).str.strip().replace({"nan": "unknown", "": "unknown"})
    merged = merged.sort_values(by=[group] if group else [outcome], key=lambda s: s.map(str), na_position="last")
    merged = merged.reset_index(drop=True)

    out_csv = work / "imported.csv"
    merged.to_csv(out_csv, index=False, encoding="utf-8")
    stage.add_output(out_csv, rows=len(merged))

    field_map = {
        "case_id": case.get("case_id", "case"),
        "roles": roles,
        "columns": role_table,
        "unit_check": unit_check,
        "contract_statuses": schema["field_map_contract"]["statuses"],
        "every_column_accounted": all(c["status"] in schema["field_map_contract"]["statuses"] for c in role_table),
    }
    write_json(work / "field_map.json", field_map)
    stage.add_output(work / "field_map.json")

    # The effective case (paths + overrides) rides along, so later stages can honour
    # an override without needing the caller to thread the dict through.
    write_json(work / "case.json", {"case_id": case.get("case_id", "case"),
                                    "overrides": (case or {}).get("overrides") or {},
                                    "tables": [str(t) for t in tables]})

    report = {
        "ok": True,
        "tables": reports,
        "rows_in": stage.rows_in,
        "rows_read_total": total_read,
        "rows_out": int(len(merged)),
        "roles": roles,
        "levels": {group: natural_sort(merged[group].dropna())} if group else {},
        "join": {"tables": len(frames), "how": schema["join"]["how"], "key": roles.get("key")},
        "overrides": applied,
        "unit_check": unit_check,
    }
    write_json(work / "import_report.json", report)
    stage.add_output(work / "import_report.json")
    write_json(work / "decisions.json", {
        "note": "每一步是规则自动判定还是被调用方覆盖，都在这里；模型只在这些点上做决策",
        "decisions": [
            {"step": "role_detection", "mode": "override" if applied else "rule",
             "applied": applied,
             "rule_source": "rules/schema.yaml#synonyms",
             "can_be_overridden_by": "case.json#overrides.outcome / .group"},
            {"step": "join_key", "mode": "rule", "chosen": roles.get("key"),
             "rule_source": "rules/schema.yaml#key_candidates"},
            {"step": "cleaning_order", "mode": "rule",
             "rule_source": "rules/cleaning.yaml#order",
             "can_be_overridden_by": "编辑 rules/cleaning.yaml"},
            {"step": "test_selection", "mode": "rule",
             "rule_source": "rules/stats.yaml#tests",
             "can_be_overridden_by": "case.json#overrides.test（强制指定，需在报告里说明）"},
            {"step": "figure_summary", "mode": "rule",
             "rule_source": "pipeline/s4_figure.py#build_spec（任一组非正态即全图改中位数）"},
        ],
    })
    stage.add_output(work / "decisions.json")
    update_manifest(work, stage.finish("ok", rows_out=int(len(merged))))
    print(f"[import] rows {stage.rows_in} -> {len(merged)}, roles {roles}")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage 1: import and align")
    ap.add_argument("--case", default=None)
    ap.add_argument("--table", default=None)
    ap.add_argument("--work", default="work")
    args = ap.parse_args(argv)
    case = load_case(Path(args.case) if args.case else None)
    tables = case_tables(case, args.table, Path(args.case).parent if args.case else None)
    if not tables:
        print("no table to read: pass --table or a case.json with tables[]", file=sys.stderr)
        return 2
    run(case, tables, Path(args.work))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
