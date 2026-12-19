"""Stage 4 — figure spec and render.

The figure only knows what stats.json says: centres, spreads, sample sizes and
the significance letters derived from the post-hoc table. It computes nothing on
its own, so a bar cannot disagree with the table in the report.

    python pipeline/s4_figure.py --work work
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import viz  # noqa: E402
from common import (Stage, UnsupportedChartError, load_rules, natural_sort, read_json,  # noqa: E402
                    update_manifest, write_json)


def _maximal_cliques(levels: list[str], adjacency: dict) -> list[list[str]]:
    """Bron–Kerbosch with pivoting, sized for the handful of groups a figure has."""
    found: list[list[str]] = []

    def expand(current: set, candidates: set, excluded: set) -> None:
        if not candidates and not excluded:
            found.append(sorted(current, key=levels.index))
            return
        pivot = next(iter(candidates | excluded))
        for node in sorted(candidates - adjacency[pivot], key=levels.index):
            expand(current | {node}, candidates & adjacency[node], excluded & adjacency[node])
            candidates = candidates - {node}
            excluded = excluded | {node}

    expand(set(), set(levels), set())
    # Keep only maximal cliques: a letter for a subset would imply a distinction
    # that the pairwise table does not support.
    maximal = [c for c in found if not any(set(c) < set(other) for other in found)]
    uniq = {tuple(c) for c in maximal}
    return [list(c) for c in sorted(uniq, key=lambda c: (levels.index(c[0]), -len(c)))]


def _non_transitive_triples(levels: list[str], adjacency: dict) -> list[dict]:
    """Find A≈B, B≈C but A≠C — the case where no consistent letter display exists.

    This is the known hard corner of compact letter display: the "not different"
    relation must be an equivalence for a partition into letters to be exact.
    """
    found = []
    for i, a in enumerate(levels):
        for j in range(i + 1, len(levels)):
            b = levels[j]
            if b not in adjacency[a]:
                continue  # A and B differ; no "not different" chain can start here
            for c in levels:
                if c in (a, b):
                    continue
                if c in adjacency[b] and c not in adjacency[a]:
                    found.append({"a": a, "b": b, "c": c,
                                  "says": f"{a}≈{b}, {b}≈{c}, but {a}≠{c}"})
    return found


def letters_from_posthoc(levels: list[str], posthoc: list[dict], control: str | None = None,
                         strategy: str = "approximate", note: str = "") -> dict:
    """Compact letter display: two groups sharing a letter are not significantly different.

    Built from the post-hoc table alone, with maximal cliques of the
    "not different" graph. When that graph is non-transitive the maximum-clique
    labelling is an approximation, and `letters_approximate` says so instead of
    pretending the partition is exact.
    """
    if not levels:
        return {"letters": {}, "approximate": False, "strategy": strategy,
                "non_transitive": [], "note": ""}
    tested = {frozenset((p["a"], p["b"])): p for p in posthoc if p.get("p_adj") is not None}
    adjacency = {level: set() for level in levels}
    for i, a in enumerate(levels):
        for b in levels[i + 1:]:
            pair = tested.get(frozenset((a, b)))
            # Untested pairs are not "different": leave them connected so they can
            # still share a letter, and surface the gap in the caption instead.
            if pair is None or float(pair["p_adj"]) >= 0.05:
                adjacency[a].add(b)
                adjacency[b].add(a)

    triples = _non_transitive_triples(levels, adjacency)
    if strategy == "refuse" and triples:
        return {"letters": {}, "approximate": False, "strategy": strategy,
                "non_transitive": triples, "note": note or "non-transitive comparisons; letters withheld"}
    if strategy == "pairwise":
        return {"letters": {}, "approximate": False, "strategy": strategy,
                "non_transitive": triples, "note": note or "pairwise annotation instead of letters"}

    cliques = _maximal_cliques(levels, adjacency)
    letters: dict[str, str] = {}
    for index, clique in enumerate(cliques):
        letter = chr(ord("a") + index)
        for level in clique:
            letters[level] = letters.get(level, "") + letter
    return {"letters": letters, "approximate": bool(triples), "strategy": strategy,
            "non_transitive": triples, "note": note if triples else ""}


SUPPORTED_CHARTS = ("bar_error", "bar", "time_series", "scatter", "correlation_heatmap", "boxplot")


def _requested_chart(case: dict | None) -> str | None:
    case = case or {}
    raw = (case.get("overrides") or {}).get("chart") or case.get("chart")
    if raw:
        return str(raw).strip().lower()
    text_parts = []
    for key in ("task", "task_text", "question", "prompt", "instruction", "request"):
        if case.get(key):
            text_parts.append(str(case[key]))
    text = " ".join(text_parts).casefold()
    if any(token in text for token in ("箱线图", "盒须图", "boxplot", "box plot")):
        return "boxplot"
    if any(token in text for token in ("散点图", "scatter")):
        return "scatter"
    if any(token in text for token in ("相关热图", "相关性热图", "correlation heatmap", "correlation_heatmap")):
        return "correlation_heatmap"
    if any(token in text for token in ("时间序列", "折线图", "time series", "time_series")):
        return "time_series"
    return None


def _select_chart(stats_doc: dict, clean_df, field_map: dict | None,
                  requested_chart: str | None = None) -> dict:
    rules = load_rules().get("stats", {}).get("figure", {})
    columns = (field_map or {}).get("columns") or []
    outcome = stats_doc.get("outcome_field")
    group = stats_doc.get("group_field")
    key = ((field_map or {}).get("roles") or {}).get("key")
    time_cols = [c.get("key") for c in columns if c.get("type") == "time"]
    technical = {"outlier_flag"}
    numeric_cols = [c.get("key") for c in columns
                    if c.get("type") == "numeric" and c.get("key") not in technical]
    if clean_df is not None:
        for col in clean_df.columns:
            if col not in numeric_cols and col not in (group,) and col not in technical:
                if pd.api.types.is_numeric_dtype(clean_df[col]) and col != key:
                    numeric_cols.append(col)
            if col not in time_cols and pd.api.types.is_datetime64_any_dtype(clean_df[col]):
                time_cols.append(col)
    numeric_cols = [c for c in dict.fromkeys(numeric_cols)
                    if c in (clean_df.columns if clean_df is not None else numeric_cols)
                    and c not in ({group, key} - {None})]
    desc = {"n_rows": int(stats_doc.get("structure", {}).get("n_rows", 0)),
            "n_numeric": len(numeric_cols), "n_numeric_columns": numeric_cols,
            "has_time": bool(time_cols), "time_columns": time_cols,
            "has_group": bool(group), "group": group, "outcome": outcome,
            "requested_chart": requested_chart}
    if requested_chart:
        canonical = requested_chart
        if canonical in ("box", "box_plot", "箱线图", "box-plot"):
            canonical = "boxplot"
        if canonical not in SUPPORTED_CHARTS:
            return {"chart": "__unsupported__", "rule": "requested_chart_unsupported",
                    "reason": f"requested chart {requested_chart!r} is not implemented; supported: {list(SUPPORTED_CHARTS)}",
                    "trace": [{"rule": "requested_chart", "clause": "chart", "expected": list(SUPPORTED_CHARTS),
                               "actual": requested_chart, "pass": False}],
                    "descriptors": desc, "unsupported": True, "requested_chart": requested_chart}
        preconditions = {
            "boxplot": (bool(group) and bool(outcome), "boxplot requires an outcome and a group column"),
            "bar_error": (bool(group) and bool(outcome), "bar_error requires an outcome and a group column"),
            "bar": (bool(group) and bool(outcome), "bar requires an outcome and a group column"),
            "time_series": (bool(outcome), "time_series requires an outcome column"),
            "scatter": (bool(outcome) and len(numeric_cols) >= 2, "scatter requires two numeric measures"),
            "correlation_heatmap": (bool(outcome) and len(numeric_cols) >= 3, "correlation_heatmap requires three numeric measures"),
        }
        ok, why = preconditions.get(canonical, (False, "chart not implemented"))
        if not ok:
            return {"chart": "__unsupported__", "rule": "requested_chart_precondition_failed",
                    "reason": why, "trace": [{"rule": "requested_chart", "clause": "precondition",
                                               "expected": why, "actual": requested_chart, "pass": False}],
                    "descriptors": desc, "unsupported": True, "requested_chart": requested_chart}
        rule_by_chart = {r.get("chart"): r for r in (rules.get("chart_selection") or [])}
        base = rule_by_chart.get(canonical) or {}
        return {"chart": canonical, "rule": f"requested_{canonical}",
                "reason": base.get("reason") or f"explicit chart override: {canonical}",
                "trace": [{"rule": "requested_chart", "clause": "chart", "expected": canonical,
                           "actual": requested_chart, "pass": True}], "descriptors": desc,
                "requested_chart": requested_chart}
    selection_rules = rules.get("chart_selection") or []
    # Time series takes precedence once a temporal axis exists; correlation heatmap
    # only when there is no temporal axis and at least three measures.
    ordered = []
    for rule in selection_rules:
        if rule.get("id") == "boxplot_requested" and desc["requested_chart"] != "boxplot":
            ordered.append({**rule, "skipped": f"requested_chart={desc['requested_chart']!r}"})
            continue
        if rule.get("id") == "correlation_heatmap" and desc["has_time"]:
            ordered.append({**rule, "skipped": "time axis present"})
            continue
        if rule.get("id") == "time_series" and not desc["has_time"]:
            ordered.append({**rule, "skipped": "no time column"})
            continue
        if rule.get("id") == "scatter_xy" and (desc["has_time"] or desc["n_numeric"] != 2):
            ordered.append({**rule, "skipped": "time axis present" if desc["has_time"]
                            else f"n_numeric={desc['n_numeric']}"})
            continue
        if rule.get("id") == "correlation_heatmap" and desc["n_numeric"] < 3:
            ordered.append({**rule, "skipped": f"n_numeric={desc['n_numeric']}"})
            continue
        if rule.get("id") == "bar_error" and not desc["has_group"]:
            ordered.append({**rule, "skipped": "no group column"})
            continue
        ordered.append(rule)
        chart = rule["chart"]
        if chart == "time_series" and desc["has_time"] and desc["outcome"] in (clean_df.columns if clean_df is not None else []):
            pass
        elif chart == "scatter" and desc["n_numeric"] < 2:
            continue
        elif chart == "correlation_heatmap" and desc["n_numeric"] < 3:
            continue
        elif chart == "bar_error" and not desc["has_group"]:
            continue
        return {"chart": chart, "rule": rule["id"], "reason": rule["reason"], "trace": ordered,
                "descriptors": desc}
    return {"chart": "bar_error", "rule": "bar_error_fallback",
            "reason": "no richer structure matched; grouped summary bar retained",
            "trace": ordered, "descriptors": desc}


def _bar_spec(stats_doc: dict, profile: str, selection: dict) -> dict:
    rules = load_rules()
    exp = dict(rules.get("stats", {}).get("figure", {}).get("profiles", {}).get(profile, {}))
    exp.setdefault("width_mm", 89)
    exp.setdefault("height_mm", 62)
    exp.setdefault("dpi", 300)
    exp["formats"] = ["pdf", "svg", "png"]
    desc = stats_doc["descriptive"]
    if not desc:
        raise ValueError("stats.json has no descriptive block")
    control = stats_doc["structure"]["levels"][0] if stats_doc["structure"]["levels"] else None
    tested = stats_doc.get("test", {}).get("name") not in (None, "insufficient", "none")
    letter_cfg = rules.get("stats", {}).get("figure_letters", {}) or {}
    letter_block = (letters_from_posthoc(stats_doc["structure"]["levels"], stats_doc["posthoc"], control,
                                         strategy=letter_cfg.get("strategy", "approximate"),
                                         note=letter_cfg.get("approximate_note", ""))
                    if tested else {"letters": {}, "approximate": False, "strategy": "none",
                                    "non_transitive": [], "note": "no test was performed; no letters"})
    letters = letter_block["letters"]
    error_mode = "iqr" if any(not row.get("normal", True) for row in desc) else "sd"
    values = []
    for row in desc:
        if error_mode == "iqr":
            centre, lower, upper = row["median"], row["q1"], row["q3"]
        else:
            centre = row["mean"]
            lower, upper = round(centre - row["sd"], 6), round(centre + row["sd"], 6)
        values.append({"level": row["level"], "centre": centre, "n": row["n"],
                       "lower": lower, "upper": upper,
                       "error_mode": error_mode, "letter": letters.get(row["level"])})
    top = max(v["upper"] for v in values)
    y_max = round(top * 1.18, 6) if top > 0 else round(top + 1.0, 6)
    return {
        "spec_version": "1.1", "case_id": stats_doc.get("case_id", "case"),
        "chart": "bar_error", "chart_selection": selection,
        "values": values,
        "axes": {"y": {"limits": [0.0, y_max], "scale": "linear", "zero_baseline": True}},
        "export": exp,
        "labels": {"x": stats_doc["group_field"] or "", "y": stats_doc["outcome_field"]},
        "annotations": {
            "error_bar": {"kind": error_mode,
                          "definition": "bar height = median, whisker spans q1 to q3"
                          if error_mode == "iqr" else "bar height = mean, whisker spans ±1 SD",
                          "rule": "one summary for the whole figure: sd if every group is normal, otherwise iqr"},
            "significance": {"tested": tested, "control": control, "letters": letters,
                             "approximate": letter_block["approximate"],
                             "strategy": letter_block["strategy"],
                             "non_transitive": letter_block["non_transitive"],
                             "note": letter_block["note"],
                             "correction": stats_doc["settings"]["correction"],
                             "alpha": stats_doc["settings"]["alpha"]},
        },
        "provenance": {"from": "stats.json", "descriptive_rows": len(desc),
                       "selection_rule": selection.get("rule")},
    }


def _time_spec(stats_doc: dict, clean_df, field_map: dict, profile: str, selection: dict) -> dict:
    rules = load_rules()
    exp = dict(rules.get("stats", {}).get("figure", {}).get("profiles", {}).get(profile, {}))
    exp.setdefault("width_mm", 89); exp.setdefault("height_mm", 62); exp.setdefault("dpi", 300)
    exp["formats"] = ["pdf", "svg", "png"]
    outcome = stats_doc.get("outcome_field")
    group = stats_doc.get("group_field")
    time_col = (selection.get("descriptors") or {}).get("time_columns", [None])[0]
    limits = []
    work = clean_df.copy()
    if time_col and time_col in work.columns:
        parsed = pd.to_datetime(work[time_col], errors="coerce")
        work = work.loc[parsed.notna()].copy()
        work["__time"] = parsed.loc[parsed.notna()]
    elif group and group in work.columns:
        work["__time"] = work[group].astype(str)
        time_col, group = group, None
    else:
        work["__time"] = list(range(len(work)))
        time_col = "index"
    levels = natural_sort(work[group].dropna()) if group and group in work.columns else ["all"]
    if len(levels) > 8:
        limits.append({"code": "too_many_series", "detail": f"{len(levels)} series exceed 8; grouped to table-only limit"})
    series = []
    grouped = work.groupby(["__time"] + ([group] if group and group in work.columns else []), dropna=True)
    for key, block in grouped:
        if group and group in work.columns:
            t, lvl = key
        else:
            t, lvl = key, "all"
        vals = block[outcome].dropna().astype(float).to_numpy()
        if vals.size == 0:
            continue
        series.append({"time": pd.Timestamp(t).strftime("%Y-%m-%d %H:%M:%S") if isinstance(t, pd.Timestamp)
                       else str(t), "level": str(lvl), "mean": round(float(vals.mean()), 6),
                       "n": int(vals.size), "sd": round(float(vals.std(ddof=1)), 6) if vals.size > 1 else 0.0})
    series.sort(key=lambda r: (r["level"], r["time"]))
    spec = {
        "spec_version": "1.1", "case_id": stats_doc.get("case_id", "case"),
        "chart": "time_series", "chart_selection": selection,
        "values": series, "series_levels": [str(x) for x in levels],
        "labels": {"x": str(time_col or "time"), "y": str(outcome)},
        "axes": {"x": {"scale": "time", "field": str(time_col)},
                 "y": {"scale": "linear", "zero_baseline": False}},
        "export": exp, "annotations": {"error_bar": None, "significance": {"tested": False}},
        "limits": limits,
        "provenance": {"from": "clean.csv aggregated to time x group means",
                       "descriptive_rows": len(stats_doc.get("descriptive") or []),
                       "selection_rule": selection.get("rule")},
    }
    if limits:
        spec["partial"] = True
    return spec


def _scatter_spec(stats_doc: dict, clean_df, field_map: dict, profile: str, selection: dict) -> dict:
    rules = load_rules()
    exp = dict(rules.get("stats", {}).get("figure", {}).get("profiles", {}).get(profile, {}))
    exp.setdefault("width_mm", 89); exp.setdefault("height_mm", 62); exp.setdefault("dpi", 300)
    exp["formats"] = ["pdf", "svg", "png"]
    nums = [c for c in (selection.get("descriptors") or {}).get("n_numeric_columns", [])
            if c in clean_df.columns]
    if stats_doc.get("outcome_field") in nums and nums[0] != stats_doc["outcome_field"]:
        nums = [nums[0], stats_doc["outcome_field"]] + [c for c in nums if c not in (nums[0], stats_doc["outcome_field"])]
    x_col, y_col = nums[0], nums[1]
    points = []
    for _, row in clean_df.iterrows():
        try:
            xv, yv = float(row[x_col]), float(row[y_col])
        except (TypeError, ValueError):
            continue
        if pd.isna(xv) or pd.isna(yv):
            continue
        points.append({"x": round(xv, 6), "y": round(yv, 6)})
    if not points:
        raise ValueError("scatter selection produced no numeric pairs")
    return {
        "spec_version": "1.1", "case_id": stats_doc.get("case_id", "case"),
        "chart": "scatter", "chart_selection": selection,
        "values": points, "x_field": x_col, "y_field": y_col,
        "labels": {"x": x_col, "y": y_col},
        "axes": {"x": {"scale": "linear", "field": x_col},
                 "y": {"scale": "linear", "field": y_col}},
        "export": exp, "annotations": {"error_bar": None, "significance": {"tested": False}},
        "provenance": {"from": "clean.csv numeric pairs",
                       "descriptive_rows": len(stats_doc.get("descriptive") or []),
                       "selection_rule": selection.get("rule")},
    }


def _heatmap_spec(stats_doc: dict, clean_df, profile: str, selection: dict) -> dict:
    rules = load_rules()
    exp = dict(rules.get("stats", {}).get("figure", {}).get("profiles", {}).get(profile, {}))
    exp.setdefault("width_mm", 120); exp.setdefault("height_mm", 100); exp.setdefault("dpi", 300)
    exp["formats"] = ["pdf", "svg", "png"]
    nums = [c for c in (selection.get("descriptors") or {}).get("n_numeric_columns", [])
            if c in clean_df.columns]
    corr = clean_df[nums].apply(pd.to_numeric, errors="coerce").corr(method="pearson")
    matrix = [[round(float(corr.iloc[i, j]), 6) if pd.notna(corr.iloc[i, j]) else None
               for j in range(len(nums))] for i in range(len(nums))]
    return {
        "spec_version": "1.1", "case_id": stats_doc.get("case_id", "case"),
        "chart": "correlation_heatmap", "chart_selection": selection,
        "values": {"fields": nums, "matrix": matrix},
        "labels": {"x": "numeric measures", "y": "numeric measures"},
        "axes": {"x": {"scale": "nominal", "fields": nums}, "y": {"scale": "nominal", "fields": nums}},
        "export": exp, "annotations": {"error_bar": None, "significance": {"tested": False}},
        "provenance": {"from": "clean.csv Pearson correlation",
                       "descriptive_rows": len(stats_doc.get("descriptive") or []),
                       "selection_rule": selection.get("rule")},
    }


def _box_spec(stats_doc: dict, clean_df, profile: str, selection: dict) -> dict:
    rules = load_rules()
    exp = dict(rules.get("stats", {}).get("figure", {}).get("profiles", {}).get(profile, {}))
    exp.setdefault("width_mm", 89); exp.setdefault("height_mm", 62); exp.setdefault("dpi", 300)
    exp["formats"] = ["pdf", "svg", "png"]
    desc = stats_doc.get("descriptive") or []
    if not desc:
        raise ValueError("stats.json has no descriptive block")
    outcome = stats_doc.get("outcome_field")
    group = stats_doc.get("group_field")
    levels = list(stats_doc.get("structure", {}).get("levels") or [])
    if not levels:
        levels = [row.get("level") for row in desc]
    desc_by = {row.get("level"): row for row in desc}
    control = levels[0] if levels else None
    tested = stats_doc.get("test", {}).get("name") not in (None, "insufficient", "none")
    letter_cfg = rules.get("stats", {}).get("figure_letters", {}) or {}
    letter_block = (letters_from_posthoc(levels, stats_doc.get("posthoc") or [], control,
                                         strategy=letter_cfg.get("strategy", "approximate"),
                                         note=letter_cfg.get("approximate_note", ""))
                    if tested else {"letters": {}, "approximate": False, "strategy": "none",
                                    "non_transitive": [], "note": "no test was performed; no letters"})
    letters = letter_block["letters"]
    values = []
    all_points = []
    for level in levels:
        row = desc_by.get(level)
        if row is None:
            continue
        if clean_df is not None and outcome in clean_df.columns and group in clean_df.columns:
            raw = clean_df.loc[clean_df[group].astype(str) == str(level), outcome].dropna().astype(float).tolist()
        else:
            raw = []
        q1, q3 = float(row.get("q1")), float(row.get("q3"))
        iqr = q3 - q1
        lo_fence, hi_fence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        inside = [v for v in raw if lo_fence <= v <= hi_fence]
        fliers = sorted(round(v, 6) for v in raw if v < lo_fence or v > hi_fence)
        whislo = min(inside) if inside else float(row.get("min"))
        whishi = max(inside) if inside else float(row.get("max"))
        values.append({
            "level": level, "n": int(row.get("n") or 0),
            "mean": float(row.get("mean")), "median": float(row.get("median")),
            "q1": q1, "q3": q3, "whislo": round(whislo, 6), "whishi": round(whishi, 6),
            "fliers": fliers, "min": float(row.get("min")), "max": float(row.get("max")),
            "letter": letters.get(level),
        })
        all_points.extend([whislo, whishi] + fliers)
    if not values:
        raise ValueError("boxplot selection produced no groups")
    y_min, y_max = min(all_points), max(all_points)
    pad = max(0.05 * (y_max - y_min), 0.1)
    return {
        "spec_version": "1.1", "case_id": stats_doc.get("case_id", "case"),
        "chart": "boxplot", "chart_selection": selection,
        "values": values,
        "axes": {"y": {"limits": [round(y_min - pad, 6), round(y_max + pad, 6)],
                       "scale": "linear", "zero_baseline": False},
                 "x": {"scale": "nominal", "field": group}},
        "export": exp,
        "labels": {"x": stats_doc.get("group_field") or "", "y": str(outcome)},
        "annotations": {
            "error_bar": {"kind": "boxplot",
                          "definition": "box spans q1 to q3, centre line is median, whiskers are 1.5*IQR fences; fliers flagged",
                          "rule": "Tukey boxplot summarized from stats.json descriptive quantiles and raw clean.csv observations"},
            "significance": {"tested": tested, "control": control, "letters": letters,
                             "approximate": letter_block["approximate"],
                             "strategy": letter_block["strategy"],
                             "non_transitive": letter_block["non_transitive"],
                             "note": letter_block["note"],
                             "correction": stats_doc["settings"]["correction"],
                             "alpha": stats_doc["settings"]["alpha"]},
        },
        "provenance": {"from": "stats.json descriptive quantiles + clean.csv raw boxes",
                       "descriptive_rows": len(desc),
                       "selection_rule": selection.get("rule")},
    }


def build_spec(stats_doc: dict, case: dict, profile: str, clean_df=None, field_map: dict | None = None) -> dict:
    requested = _requested_chart(case)
    selection = _select_chart(stats_doc, clean_df, field_map, requested_chart=requested)
    chart = selection["chart"]
    if clean_df is not None and chart == "time_series":
        return _time_spec(stats_doc, clean_df, field_map or {}, profile, selection)
    if clean_df is not None and chart == "scatter":
        return _scatter_spec(stats_doc, clean_df, field_map or {}, profile, selection)
    if clean_df is not None and chart == "correlation_heatmap":
        return _heatmap_spec(stats_doc, clean_df, profile, selection)
    if clean_df is not None and chart == "boxplot":
        return _box_spec(stats_doc, clean_df, profile, selection)
    if chart not in SUPPORTED_CHARTS:
        raise UnsupportedChartError(
            f"chart {chart!r} is not rendered by stage 4; supported charts: {list(SUPPORTED_CHARTS)}",
            requested_chart=selection.get("requested_chart", chart),
            selected_chart=chart,
            selection_rule=selection.get("rule"),
            supported_charts=list(SUPPORTED_CHARTS),
        )
    return _bar_spec(stats_doc, profile, selection)


def run(work: Path, case: dict | None = None, profile: str = "single_column") -> dict:
    work = Path(work)
    case = case or {}
    stage = Stage("figure", work)
    src = work / "stats.json"
    stage.add_input(src)
    stats_doc = read_json(src)
    field_map = read_json(work / "field_map.json") if (work / "field_map.json").exists() else {}
    clean_df = pd.read_csv(work / "clean.csv") if (work / "clean.csv").exists() else None
    spec = build_spec(stats_doc, case, profile, clean_df=clean_df, field_map=field_map)
    spec_path = work / "figure_spec.json"
    write_json(spec_path, spec)
    stage.add_output(spec_path)
    figdir = work / "figures"
    output = viz.render_figure(spec, figdir)
    for item in output["files"]:
        stage.add_output(Path(item["path"]))
    limits = list(spec.get("limits") or [])
    if output.get("errors"):
        limits.append({"code": "export_failed", "details": output["errors"]})
    status = "partial" if limits or spec.get("partial") else "ok"
    meta = {"ok": status == "ok", "status": status, "spec": str(spec_path), "figure": output,
            "chart": spec["chart"], "selection": spec.get("chart_selection"),
            "limits": limits,
            "primary_figure": next((f["path"] for f in output["files"] if f["format"] == "png"), None)}
    write_json(work / "figure_report.json", meta)
    stage.add_output(work / "figure_report.json")
    update_manifest(work, stage.finish(status, rows_out=len(spec.get("values") or [])))
    print(f"[figure] {spec['chart']} ({spec.get('chart_selection', {}).get('rule')}), "
          f"{output['dpi']} dpi, {len(output['files'])} formats")
    return meta

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage 4: figure")
    ap.add_argument("--work", default="work")
    ap.add_argument("--profile", default="single_column")
    args = ap.parse_args(argv)
    run(Path(args.work), profile=args.profile)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())