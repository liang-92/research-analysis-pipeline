"""Stage 2 — clean, and record what cleaning did to the data.

Every rule in rules/cleaning.yaml runs in the declared order and writes one
ledger row: rows before, rows after, what was removed, and how the outcome
distribution moved. A rule that removes more than the allowed fraction stops the
run as `partial` instead of quietly halving the dataset.

    python pipeline/s2_clean.py --work work
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (DuplicatePrimaryKeyError, Stage, ValueParseError, load_rules, natural_sort,
                      read_json, update_manifest, write_json)  # noqa: E402


def _distribution(df: pd.DataFrame, outcome: str, group: str | None) -> dict:
    if group is None or group not in df.columns:
        values = pd.to_numeric(df[outcome], errors="coerce").dropna().to_numpy(dtype=float)
        return {"n": int(values.size),
                "mean": round(float(values.mean()), 6) if values.size else None,
                "median": round(float(np.median(values)), 6) if values.size else None}
    out = {}
    for level, block in df.groupby(group, sort=False):
        values = pd.to_numeric(block[outcome], errors="coerce").dropna().to_numpy(dtype=float)
        out[str(level)] = {"n": int(values.size),
                           "mean": round(float(values.mean()), 6) if values.size else None,
                           "median": round(float(np.median(values)), 6) if values.size else None}
    return out


def _flag_outliers(df: pd.DataFrame, outcome: str, group: str | None, cfg: dict) -> tuple[pd.Series, list[dict]]:
    """MAD (or IQR) per level. Flags only; removing data is never automatic."""
    flags = pd.Series(False, index=df.index)
    detail = []
    blocks = [(None, df)] if group is None or group not in df.columns else list(df.groupby(group, sort=False))
    for level, block in blocks:
        values = block[outcome].dropna()
        if values.size < 3:
            continue
        array = values.to_numpy(dtype=float)
        if cfg["method"] == "mad":
            median = float(np.median(array))
            mad = float(np.median(np.abs(array - median)))
            scale = 1.4826 * mad
            if scale == 0:
                continue
            z = 0.6745 * (array - median) / mad if mad else np.zeros_like(array)
            mask = np.abs(z) > cfg["mad_threshold"]
        else:
            q1, q3 = np.percentile(array, [25, 75])
            iqr = q3 - q1
            if iqr == 0:
                continue
            mask = (array < q1 - cfg["iqr_multiplier"] * iqr) | (array > q3 + cfg["iqr_multiplier"] * iqr)
        flagged = values.index[mask]
        if len(flagged):
            flags.loc[flagged] = True
            detail.append({"level": str(level) if level is not None else "all",
                           "count": int(len(flagged)),
                           "values": [round(float(v), 6) for v in values.loc[flagged].to_numpy()]})
    return flags, detail



def _near_duplicates(df: pd.DataFrame, outcome: str) -> dict:
    """Flag (never delete) near-duplicate rows differing only by a tiny outcome delta."""
    if len(df) > 2000 or outcome not in df.columns:
        return {"flagged_pairs": 0, "examples": [], "rule": "skipped_large_or_missing_outcome",
                "action": "flag_only"}
    other_cols = [c for c in df.columns if c not in (outcome, "outlier_flag")]
    buckets: dict[tuple, list[tuple[int, float]]] = {}
    for idx, row in df.iterrows():
        key = tuple("" if pd.isna(row[c]) else str(row[c]).strip().casefold() for c in other_cols)
        try:
            val = float(row[outcome])
        except (TypeError, ValueError):
            continue
        if pd.isna(val):
            continue
        buckets.setdefault(key, []).append((int(idx), val))
    count, examples = 0, []
    for key, rows in buckets.items():
        if len(rows) < 2:
            continue
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                vi, vj = rows[i][1], rows[j][1]
                scale = max(abs(vi), abs(vj), 1e-12)
                if vi != vj and abs(vi - vj) / scale <= 0.005:
                    count += 1
                    if len(examples) < 10:
                        examples.append({"row_a": rows[i][0], "row_b": rows[j][0],
                                         "outcome_a": vi, "outcome_b": vj,
                                         "key": list(key)})
    return {"flagged_pairs": count, "examples": examples,
            "rule": "same non-outcome fields + relative outcome delta <= 0.005",
            "action": "flag_only"}

def run(work: Path, case: dict | None = None) -> dict:
    rules = load_rules()
    cleaning = rules["cleaning"]
    work = Path(work)
    stage = Stage("clean", work)
    src = work / "imported.csv"
    stage.add_input(src)
    df = pd.read_csv(src)
    field_map = read_json(work / "field_map.json")
    roles = field_map["roles"]
    outcome = roles["outcome"]
    group = roles.get("group")
    key = roles.get("key")

    ledger: list[dict] = []
    before = {"rows": int(len(df)), "distribution": _distribution(df, outcome, group)}
    stage.rows_in = int(len(df))
    key_dedupe = {"key": key, "attempted": False, "applied": False, "refused": False}

    for rule in cleaning["order"]:
        rows_before = int(len(df))
        detail = {}
        if rule == "coerce_types":
            raw = df[outcome]
            parsed = pd.to_numeric(raw, errors="coerce")
            invalid_mask = raw.notna() & parsed.isna() & raw.astype(str).str.strip().ne("")
            if invalid_mask.any():
                bad = [i for i, flag in enumerate(invalid_mask.tolist()) if flag]
                rows = [int(i) + 1 for i in bad]
                lines = [int(i) + 2 for i in bad]
                values = [str(raw.iloc[i]) for i in bad]
                raise ValueParseError(
                    f"outcome column '{outcome}' has {len(bad)} non-numeric value(s) "
                    f"at data rows {rows[:10]} (file lines {lines[:10]})",
                    column=outcome, column_name=outcome, rows=rows, row_numbers=rows,
                    lines=lines, invalid_values=values[:10], count=len(bad),
                )
            df[outcome] = parsed
            unparsable = int(parsed.isna().sum())
            detail = {"outcome_missing_or_unparsable": unparsable, "coerced_numeric": True}
        elif rule == "drop_empty_columns":
            empties = [c for c in df.columns if df[c].isna().all()]
            df = df.drop(columns=empties)
            detail = {"dropped": empties}
        elif rule == "drop_constant_columns":
            constants = [c for c in df.columns
                         if df[c].nunique(dropna=True) < cleaning["constants"]["min_distinct_for_variation"]]
            constants = [c for c in constants if c not in {key, group, outcome, "outlier_flag"}]
            df = df.drop(columns=constants)
            detail = {"dropped": constants}
        elif rule == "drop_duplicate_keys":
            key_is_measure = key in (outcome, group) if key else False
            if key and key in df.columns and not key_is_measure:
                key_dedupe["attempted"] = True
                dup_mask = df.duplicated(subset=[key], keep="first")
                removed_n = int(dup_mask.sum())
                # Refuse a dedupe that would take out more than the allowed fraction:
                # a "key" that repeats this often is a measurement, not an identifier.
                dup_limit = cleaning["duplicates"]["max_drop_fraction"]
                if removed_n / max(len(df), 1) > dup_limit:
                    key_dedupe.update(refused=True, action="rejected", would_remove=removed_n)
                    dup_keys = list(dict.fromkeys(
                        str(v) for v in df.loc[df.duplicated(subset=[key], keep=False), key].dropna().tolist()
                    ))
                    raise DuplicatePrimaryKeyError(
                        f"duplicate primary key '{key}': {removed_n} of {len(df)} rows repeat "
                        f"keys {dup_keys[:20]} above the {dup_limit:.0%} limit; rejected",
                        keys=dup_keys[:50], keys_total=len(dup_keys), action="rejected",
                        key=key, key_column=key, would_remove=removed_n, rows=int(len(df)),
                        limit=dup_limit,
                    )
                else:
                    key_dedupe["applied"] = True
                    removed = df.loc[dup_mask, key].astype(str).tolist()[:20]
                    df = df.loc[~dup_mask]
                    detail = {"duplicates_removed": removed_n, "example_keys": removed}
            else:
                detail = {"duplicates_removed": 0,
                          "note": "no identifier column" if not key else "key column is a measurement"}
        elif rule == "drop_duplicate_rows":
            dup_mask = df.duplicated(keep="first")
            df = df.loc[~dup_mask]
            detail = {"duplicates_removed": int(dup_mask.sum())}
        elif rule == "drop_missing_outcome":
            missing = df[outcome].isna()
            dropped = int(missing.sum())
            df = df.loc[~missing]
            detail = {"dropped": dropped,
                      "fraction": round(dropped / max(rows_before, 1), 4),
                      "limit": cleaning["missing"]["max_drop_fraction"]}
        elif rule == "flag_outliers":
            flags, detail_rows = _flag_outliers(
                df, outcome, group if group and group in df.columns else None, cleaning["outliers"])
            df["outlier_flag"] = flags.fillna(False)
            detail = {"flagged": int(df["outlier_flag"].sum()), "by_level": detail_rows,
                      "rule": f"{cleaning['outliers']['method']} {cleaning['outliers'].get('mad_threshold', '')}",
                      "action": cleaning["outliers"]["action"]}
        rows_after = int(len(df))
        if outcome not in df.columns:
            # A rule can drop the outcome itself (a constant column is dropped before the
            # measurement rules see it). Say so by name instead of dying inside groupby.
            raise KeyError(f"outcome column '{outcome}' was removed by rule '{rule}'")
        ledger.append({
            "rule": rule,
            "rows_before": rows_before,
            "rows_after": rows_after,
            "rows_removed": rows_before - rows_after,
            "detail": detail,
            "distribution_after": _distribution(
                df, outcome, group if group and group in df.columns else None) if rows_after else {},
        })

    near_duplicates = _near_duplicates(df, outcome)
    out = work / "clean.csv"
    df.to_csv(out, index=False, encoding="utf-8")
    stage.add_output(out, rows=len(df))

    drop_fraction = 1 - (len(df) / max(before["rows"], 1))
    status = "partial" if drop_fraction > cleaning["missing"]["max_drop_fraction"] else "ok"
    report = {
        "ok": status == "ok",
        "status": status,
        "outcome": outcome,
        "group": group,
        "before": before,
        "after": {"rows": int(len(df)),
                  "distribution": _distribution(df, outcome, group if group and group in df.columns else None)},
        "ledger": ledger,
        "outliers": {"flagged": int(df["outlier_flag"].sum()) if "outlier_flag" in df else 0,
                     "method": cleaning["outliers"]["method"],
                     "action": cleaning["outliers"]["action"]},
        "duplicates": key_dedupe,
        "near_duplicates": near_duplicates,
        "flags": {"approximate_duplicates": near_duplicates},
        "levels": natural_sort(df[group].dropna()) if group and group in df.columns else [],
        "drop_fraction": round(drop_fraction, 4),
    }
    write_json(work / "clean_report.json", report)
    stage.add_output(work / "clean_report.json")
    update_manifest(work, stage.finish(status, rows_out=len(df),
                                       note=None if status == "ok" else
                                       f"dropped {drop_fraction:.0%} of rows, above the "
                                       f"{cleaning['missing']['max_drop_fraction']:.0%} limit"))
    print(f"[clean] {before['rows']} -> {len(df)} rows, {report['outliers']['flagged']} outliers flagged")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage 2: clean")
    ap.add_argument("--work", default="work")
    args = ap.parse_args(argv)
    report = run(Path(args.work))
    return 0 if report["status"] == "ok" else 3


if __name__ == "__main__":
    raise SystemExit(main())