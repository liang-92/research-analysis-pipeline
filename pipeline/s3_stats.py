"""Stage 3 — descriptive statistics, assumption checks, the chosen test.

The test is not chosen by taste: build_structure() reduces the data to a handful
of facts, rules/stats.yaml is a decision table, and every decision is written into
stats.json with the rule id that produced it. Nothing downstream may invent a
number that is not in this file.

    python pipeline/s3_stats.py --work work
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import Stage, load_rules, natural_sort, read_json, update_manifest, write_json  # noqa: E402


def _cond_ok(expected, actual) -> bool:
    if isinstance(expected, bool):
        return bool(actual) is expected
    if isinstance(expected, str) and expected[:2] in (">=", "<=", "==") and expected[0] in "<>=":
        op = expected[:2]
        num = float(expected[2:])
        value = float(actual)
        return {">=": value >= num, "<=": value <= num, "==": abs(value - num) < 1e-9}[op]
    return actual == expected


def build_structure(df: pd.DataFrame, outcome: str, group: str | None, cfg: dict) -> dict:
    levels = natural_sort(df[group].dropna()) if group else ["all"]
    counts, normality = {}, {}
    for level in levels:
        block = df if group is None else df[df[group].astype(str) == level]
        values = block[outcome].dropna().to_numpy(dtype=float)
        counts[level] = int(values.size)
        if values.size >= cfg["assumptions"]["normality"]["min_n"]:
            try:
                p = float(sps.shapiro(values).pvalue)
            except Exception:  # noqa: BLE001 - constant input makes shapiro undefined
                p = 0.0
            normality[level] = {"n": int(values.size), "p": _pfloat(p),
                                "normal": p >= cfg["assumptions"]["normality"]["alpha"]}
        else:
            normality[level] = {"n": int(values.size), "p": None, "normal": False,
                                "note": "n below the minimum, treated as non-normal"}
    groups = [df[outcome][df[group].astype(str) == lv].dropna().to_numpy(dtype=float) for lv in levels
              ] if group else [df[outcome].dropna().to_numpy(dtype=float)]
    variance_equal, levene = None, None
    usable = [g for g in groups if g.size >= 2]
    if len(usable) >= cfg["assumptions"]["variance"]["min_groups"]:
        try:
            levene = sps.levene(*usable, center="median")
            variance_equal = bool(levene.pvalue >= cfg["assumptions"]["variance"]["alpha"])
        except Exception:  # noqa: BLE001
            variance_equal = None
    return {
        "n_rows": int(len(df)),
        "n_groups": len(levels),
        "levels": levels,
        "counts": counts,
        "min_group_n": int(min(counts.values())) if counts else 0,
        "all_normal": bool(normality) and all(v["normal"] for v in normality.values()),
        "normality": normality,
        "variance_equal": variance_equal,
        "levene": {"stat": round(float(levene.statistic), 6), "p": _pfloat(levene.pvalue)}
        if levene is not None else None,
    }


def select_test(structure: dict, cfg: dict) -> dict:
    trace = []
    for rule in cfg["tests"]:
        ok = True
        for key, expected in rule["when"].items():
            actual = structure.get(key)
            if key == "variance_equal" and actual is None:
                actual = True
            hit = _cond_ok(expected, actual)
            trace.append({"rule": rule["id"], "clause": key, "expected": expected, "actual": actual, "pass": hit})
            if not hit:
                ok = False
                break
        if ok:
            return {"id": rule["id"], "test": rule["test"], "effect": rule.get("effect"),
                    "posthoc": rule.get("posthoc"), "report": rule.get("report"), "trace": trace}
    return {"id": "fallback", "test": "none", "effect": None, "posthoc": None, "trace": trace}


def _pfloat(value) -> float:
    """p-values keep 6 significant digits: rounding to 6 decimals would turn 4.0e-07 into 0."""
    v = float(value)
    return float(f"{v:.6g}")


def descriptive(df: pd.DataFrame, outcome: str, group: str | None, cfg: dict, structure: dict) -> list[dict]:
    rows = []
    level_list = structure["levels"] if group else ["all"]
    for level in level_list:
        block = df if group is None else df[df[group].astype(str) == level]
        values = block[outcome].dropna().to_numpy(dtype=float)
        if values.size == 0:
            rows.append({"level": level, "n": 0, "missing": int(block[outcome].isna().sum())})
            continue
        normal = structure["normality"].get(level, {}).get("normal", False)
        centre = float(values.mean()) if normal else float(np.median(values))
        sd = float(values.std(ddof=1)) if values.size > 1 else 0.0
        q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
        sem = sd / np.sqrt(values.size) if values.size > 1 else 0.0
        tcrit = float(sps.t.ppf(0.975, values.size - 1)) if values.size > 1 else 0.0
        spread = sd if normal else (q3 - q1)
        rows.append({
            "level": level,
            "n": int(values.size),
            "missing": int(block[outcome].isna().sum()),
            "centre": round(centre, cfg["determinism"]["float_digits"]),
            "centre_kind": "mean" if normal else "median",
            "spread": round(spread, cfg["determinism"]["float_digits"]),
            "spread_kind": "sd" if normal else "iqr",
            "sd": round(sd, 6),
            "sem": round(sem, 6),
            "ci95": [round(centre - tcrit * sem, 6), round(centre + tcrit * sem, 6)],
            "mean": round(float(values.mean()), 6),
            "median": round(float(np.median(values)), 6),
            "min": round(float(values.min()), 6),
            "max": round(float(values.max()), 6),
            "q1": round(q1, 6),
            "q3": round(q3, 6),
            "normal": normal,
        })
    return rows


def _bh(pvals: list[float]) -> list[float]:
    m = len(pvals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvals[i])
    out = [0.0] * m
    running = 1.0
    for rank, idx in enumerate(reversed(order), start=1):
        pos = m - rank + 1
        running = min(running, pvals[idx] * m / pos)
        out[idx] = min(1.0, running)
    return out


def run_test(df: pd.DataFrame, outcome: str, group: str | None, choice: dict, cfg: dict) -> dict:
    levels = natural_sort(df[group].dropna()) if group else ["all"]
    groups = [df[outcome][df[group].astype(str) == lv].dropna().to_numpy(dtype=float) for lv in levels] if group \
        else [df[outcome].dropna().to_numpy(dtype=float)]
    test = choice["test"]
    result = {"name": test, "stat": None, "p": None, "df": None, "df1": None, "df2": None,
              "effect": None, "effect_name": choice.get("effect"), "effect_ci": None, "note": None}

    if test == "none":
        result["note"] = choice.get("report", "no between-group test")
        return result
    if test == "insufficient":
        result.update(name="insufficient",
                      note=choice.get("report", "the inferential test was blocked; descriptive statistics only"),
                      effect=None, effect_name=None)
        return result
    if any(g.size < cfg["min_group_n"] for g in groups) or sum(g.size for g in groups) < cfg["min_total_n"]:
        result.update(name="insufficient", note="at least one group is below the minimum sample size; "
                                               "no p-value is reported", effect=None, effect_name=None)
        return result

    if test in ("student_t", "welch_t"):
        a, b = groups[0], groups[1]
        equal_var = test == "student_t"
        res = sps.ttest_ind(a, b, equal_var=equal_var)
        n1, n2 = a.size, b.size
        sd1, sd2 = a.std(ddof=1), b.std(ddof=1)
        if equal_var:
            dfree = n1 + n2 - 2
            pooled = np.sqrt(((n1 - 1) * sd1 ** 2 + (n2 - 1) * sd2 ** 2) / dfree)
        else:
            dfree = (sd1 ** 2 / n1 + sd2 ** 2 / n2) ** 2 / (
                (sd1 ** 2 / n1) ** 2 / (n1 - 1) + (sd2 ** 2 / n2) ** 2 / (n2 - 1))
            pooled = np.sqrt((sd1 ** 2 + sd2 ** 2) / 2)
        d = (a.mean() - b.mean()) / pooled if pooled else 0.0
        result.update(stat=round(float(res.statistic), 6), p=_pfloat(res.pvalue),
                      df=round(float(dfree), 3), effect=round(float(d), 6),
                      effect_name="cohens_d", groups=[levels[0], levels[1]])
    elif test == "mann_whitney_u":
        a, b = groups[0], groups[1]
        res = sps.mannwhitneyu(a, b, alternative="two-sided")
        r = 1 - 2 * float(res.statistic) / (a.size * b.size)
        result.update(stat=round(float(res.statistic), 6), p=_pfloat(res.pvalue),
                      effect=round(float(r), 6), effect_name="rank_biserial", groups=[levels[0], levels[1]])
    elif test in ("one_way_anova", "kruskal_wallis"):
        if test == "one_way_anova":
            res = sps.f_oneway(*groups)
            grand = np.concatenate(groups).mean()
            ss_between = sum(g.size * (g.mean() - grand) ** 2 for g in groups)
            ss_total = sum(((g - grand) ** 2).sum() for g in groups)
            k, n = len(groups), sum(g.size for g in groups)
            eta2 = ss_between / ss_total if ss_total else 0.0
            result.update(stat=round(float(res.statistic), 6), p=_pfloat(res.pvalue),
                          df1=k - 1, df2=n - k, effect=round(float(eta2), 6), effect_name="eta_squared")
        else:
            res = sps.kruskal(*groups)
            k, n = len(groups), sum(g.size for g in groups)
            eps2 = (float(res.statistic) - k + 1) / (n - k) if n > k else 0.0
            result.update(stat=round(float(res.statistic), 6), p=_pfloat(res.pvalue),
                          df=k - 1, effect=round(float(eps2), 6), effect_name="epsilon_squared")
    return result


def posthoc(df: pd.DataFrame, outcome: str, group: str, levels: list[str], choice: dict, cfg: dict) -> list[dict]:
    kind = choice.get("posthoc")
    if not kind:
        return []
    pairs, pvals = [], []
    for i in range(len(levels)):
        for j in range(i + 1, len(levels)):
            a = df[outcome][df[group].astype(str) == levels[i]].dropna().to_numpy(dtype=float)
            b = df[outcome][df[group].astype(str) == levels[j]].dropna().to_numpy(dtype=float)
            if min(a.size, b.size) < cfg["min_group_n"]:
                pairs.append({"a": levels[i], "b": levels[j], "method": "skipped", "p": None,
                              "note": "sample below minimum"})
                pvals.append(1.0)
                continue
            if kind == "pairwise_welch_bh":
                res = sps.ttest_ind(a, b, equal_var=False)
                method = "welch_t"
            else:
                res = sps.mannwhitneyu(a, b, alternative="two-sided")
                method = "mann_whitney_u"
            p = float(res.pvalue)
            pairs.append({"a": levels[i], "b": levels[j], "method": method,
                          "stat": round(float(res.statistic), 6), "p": _pfloat(p), "p_adj": None})
            pvals.append(p)
    if len(pvals) > cfg["multiplicity"]["max_comparisons"]:
        for pair in pairs:
            pair["note"] = "too many comparisons; reported uncorrected, treat as exploratory"
        return pairs
    adjusted = _bh(pvals)
    for pair, q in zip(pairs, adjusted):
        pair["p_adj"] = round(float(q), 6)
        pair["significant"] = bool(q < cfg["assumptions"]["normality"]["alpha"])
    return pairs


def run(work: Path) -> dict:
    cfg = load_rules()["stats"]
    work = Path(work)
    stage = Stage("stats", work)
    src = work / "clean.csv"
    stage.add_input(src)
    df = pd.read_csv(src)
    field_map = read_json(work / "field_map.json")
    roles = field_map["roles"]
    outcome, group = roles["outcome"], roles.get("group")
    unit_check = field_map.get("unit_check") or {"ok": True, "checked": [], "mismatches": []}
    stage.rows_in = int(len(df))
    if outcome not in df.columns:
        entry = stage.finish("failed", note=f"outcome column '{outcome}' missing from clean.csv")
        update_manifest(work, entry)
        raise SystemExit(2)

    structure = build_structure(df, outcome, group, cfg)
    structure["unit_check"] = unit_check
    choice = select_test(structure, cfg)
    if not unit_check.get("ok", True):
        # The import stage found a declared/observed unit mismatch. Stop the
        # inferential branch here, before any p-value is computed, and keep the
        # descriptive table: a p-value across mg/L and g/L would be a number for
        # neither quantity.
        choice = {"id": "unit_mismatch", "test": "insufficient", "effect": None,
                  "posthoc": None, "report": "unit mismatch: inferential test blocked; descriptive statistics only",
                  "trace": [{"rule": "unit_mismatch", "clause": "unit_check.ok", "expected": True,
                             "actual": False, "pass": False}]}
    # A caller may pin the test; the report keeps saying so, because a pinned test is
    # an assumption, not a finding.
    forced = (read_json(work / "case.json").get("overrides", {}) if (work / "case.json").exists() else {}).get("test")
    if forced and forced in cfg["forceable_tests"]:
        choice = {"id": f"override:{forced}", "test": forced, "effect": cfg["forceable_tests"][forced],
                  "posthoc": None, "report": "test pinned by case.json#overrides.test", "trace": choice["trace"]}
    elif forced:
        stage.notes.append(f"override for test ignored: {forced!r} not forceable")
    desc = descriptive(df, outcome, group, cfg, structure)
    test = run_test(df, outcome, group, choice, cfg)
    post = posthoc(df, outcome, group, structure["levels"], choice, cfg) if (
        group and structure["n_groups"] > 2) else []

    rationale = []
    for item in choice["trace"]:
        rationale.append({"decision": "test_selection", **item})
    rationale.append({"decision": "test_choice", "rule": choice["id"], "test": choice["test"]})
    if structure["normality"]:
        rationale.append({"decision": "normality", "chosen": cfg["assumptions"]["normality"]["test"],
                          "alpha": cfg["assumptions"]["normality"]["alpha"],
                          "result": {k: v["normal"] for k, v in structure["normality"].items()}})
    if structure["levene"]:
        rationale.append({"decision": "variance", "chosen": cfg["assumptions"]["variance"]["test"],
                          "alpha": cfg["assumptions"]["variance"]["alpha"],
                          "p": structure["levene"]["p"], "equal": structure["variance_equal"]})
    if post:
        rationale.append({"decision": "multiplicity", "chosen": cfg["multiplicity"]["correction"],
                          "comparisons": len(post)})
    if not unit_check.get("ok", True):
        rationale.append({"decision": "unit_check", "chosen": "block_inferential_test",
                          "mismatches": unit_check.get("mismatches", []),
                          "note": "no unit conversion was attempted"})

    uncertainty = []
    if structure["min_group_n"] < cfg["min_group_n"]:
        uncertainty.append("至少一组样本量低于下限，该组估计不稳定")
    if test.get("name") == "insufficient":
        uncertainty.append("样本量不足以做检验，只报描述统计")
    if structure["variance_equal"] is False:
        uncertainty.append("各组方差不齐，已改用 Welch / Kruskal 分支")
    if not unit_check.get("ok", True):
        mismatch = "、".join(f"{m['column']} 声明 {m['declared']}，表头 {m['observed']}"
                             for m in unit_check.get("mismatches", []))
        uncertainty.append(f"单位不一致（{mismatch}）；未做换算，组间检验已停，只报描述统计")
    flagged = int(df["outlier_flag"].sum()) if "outlier_flag" in df.columns else 0
    if flagged:
        uncertainty.append(f"{flagged} 个观测被标记为异常值，仍保留在分析中")

    stats_doc = {
        "case_id": field_map.get("case_id", "case"),
        "outcome_field": outcome,
        "group_field": group,
        "structure": structure,
        "descriptive": desc,
        "test": test,
        "posthoc": post,
        "assumptions": {"normality": cfg["assumptions"]["normality"],
                        "variance": cfg["assumptions"]["variance"]},
        "rationale": rationale,
        "uncertainty": uncertainty,
        "settings": {"alpha": cfg["assumptions"]["normality"]["alpha"],
                     "correction": cfg["multiplicity"]["correction"],
                     "ci_level": cfg["intervals"]["level"],
                     "min_group_n": cfg["min_group_n"],
                     "min_total_n": cfg["min_total_n"]},
    }
    out = work / "stats.json"
    write_json(out, stats_doc)
    stage.add_output(out)
    update_manifest(work, stage.finish("ok", rows_out=int(len(df))))
    print(f"[stats] {choice['test']} on {structure['n_groups']} group(s), p={test.get('p')}")
    return stats_doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage 3: statistics")
    ap.add_argument("--work", default="work")
    args = ap.parse_args(argv)
    doc = run(Path(args.work))
    return 0 if doc["test"].get("name") != "insufficient" else 4


if __name__ == "__main__":
    raise SystemExit(main())

