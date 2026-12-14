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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import viz  # noqa: E402
from common import Stage, load_rules, read_json, update_manifest, write_json  # noqa: E402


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


def build_spec(stats_doc: dict, case: dict, profile: str) -> dict:
    rules = load_rules()
    exp = dict(rules.get("figure", {}).get("profiles", {}).get(profile, {})) if rules.get("figure") else {}
    exp.setdefault("width_mm", 89)
    exp.setdefault("height_mm", 62)
    exp.setdefault("dpi", 300)
    exp["formats"] = ["pdf", "svg", "png"]
    desc = stats_doc["descriptive"]
    if not desc:
        raise ValueError("stats.json has no descriptive block")
    control = stats_doc["structure"]["levels"][0] if stats_doc["structure"]["levels"] else None
    tested = stats_doc.get("test", {}).get("name") not in (None, "insufficient", "none")
    # No test means no letters: "a" on every bar would read as "no difference found",
    # which is not what an untested case can claim.
    letter_cfg = rules.get("stats", {}).get("figure_letters", {}) or {}
    letter_block = (letters_from_posthoc(stats_doc["structure"]["levels"], stats_doc["posthoc"], control,
                                         strategy=letter_cfg.get("strategy", "approximate"),
                                         note=letter_cfg.get("approximate_note", ""))
                    if tested else {"letters": {}, "approximate": False, "strategy": "none",
                                    "non_transitive": [], "note": "no test was performed; no letters"})
    letters = letter_block["letters"]
    # One summary per figure: a bar of a median next to a bar of a mean cannot be
    # compared by eye, so if any group fails normality the whole figure switches to
    # median + IQR. The per-group mean/SD stays in the report table.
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
    spec = {
        "spec_version": "1.0",
        "case_id": stats_doc.get("case_id", "case"),
        "chart": "bar_error",
        "values": values,
        "axes": {"y": {"limits": [0.0, y_max], "scale": "linear", "zero_baseline": True}},
        "export": exp,
        "labels": {
            "x": stats_doc["group_field"] or "",
            "y": stats_doc["outcome_field"],
        },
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
        "provenance": {"from": "stats.json", "descriptive_rows": len(desc)},
    }
    return spec


def run(work: Path, case: dict | None = None, profile: str = "single_column") -> dict:
    work = Path(work)
    case = case or {}
    stage = Stage("figure", work)
    src = work / "stats.json"
    stage.add_input(src)
    stats_doc = read_json(src)
    spec = build_spec(stats_doc, case, profile)
    spec_path = work / "figure_spec.json"
    write_json(spec_path, spec)
    stage.add_output(spec_path)
    figdir = work / "figures"
    output = viz.render_bar(spec, figdir)
    for item in output["files"]:
        stage.add_output(Path(item["path"]))
    meta = {"ok": True, "spec": str(spec_path), "figure": output,
            "primary_figure": next((f["path"] for f in output["files"] if f["format"] == "png"), None)}
    write_json(work / "figure_report.json", meta)
    stage.add_output(work / "figure_report.json")
    update_manifest(work, stage.finish("ok", rows_out=len(spec["values"])))
    print(f"[figure] {len(spec['values'])} bars, {output['dpi']} dpi, {len(output['files'])} formats")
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