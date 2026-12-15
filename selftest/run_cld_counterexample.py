"""Counterexample: non-transitive pairwise results, where letters cannot be exact.

A≈B, B≈C, but A≠C. Any single-letter partition would lie about at least one pair,
so the honest outputs are: approximate letters plus a flag, or no letters at all.

    python selftest/run_cld_counterexample.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "pipeline"))

import s4_figure  # noqa: E402

LEVELS = ["A", "B", "C"]
# p_adj >= 0.05 means "not different"; the triple below is deliberately intransitive.
POSTHOC = [
    {"a": "A", "b": "B", "method": "mann_whitney_u", "p": 0.40, "p_adj": 0.40, "significant": False},
    {"a": "B", "b": "C", "method": "mann_whitney_u", "p": 0.35, "p_adj": 0.35, "significant": False},
    {"a": "A", "b": "C", "method": "mann_whitney_u", "p": 0.004, "p_adj": 0.012, "significant": True},
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    approx = s4_figure.letters_from_posthoc(LEVELS, POSTHOC, "A", strategy="approximate",
                                            note="字母为近似解")
    refuse = s4_figure.letters_from_posthoc(LEVELS, POSTHOC, "A", strategy="refuse",
                                            note="存在非传递比较，已改为逐对标注")
    pairwise = s4_figure.letters_from_posthoc(LEVELS, POSTHOC, "A", strategy="pairwise",
                                              note="逐对标注")

    # What a naive control-relative labelling would have produced: one letter each.
    naive = {"A": "a", "B": "b", "C": "c"}

    checks = {
        "detects_non_transitive": bool(approx["non_transitive"]),
        "approx_flagged": approx["approximate"] is True,
        "approx_letters_valid": approx["letters"]["A"] != approx["letters"]["C"]
        and set(approx["letters"]["A"]) & set(approx["letters"]["B"])
        and set(approx["letters"]["B"]) & set(approx["letters"]["C"]),
        "refuse_withholds_letters": refuse["letters"] == {} and refuse["approximate"] is False,
        "pairwise_withholds_letters": pairwise["letters"] == {},
        "naive_would_be_wrong": len(set(naive.values())) == 3,
    }
    payload = {
        "verdict": "pass" if all(checks.values()) else "fail",
        "input": {"levels": LEVELS, "posthoc": POSTHOC},
        "checks": checks,
        "approximate": approx,
        "refuse": refuse,
        "pairwise": pairwise,
        "naive_control_relative": naive,
        "note": "非传递来自 A≈B、B≈C、A≠C；近似解让 A 与 C 无共同字母，同时保留 A≈B、B≈C 的共享字母",
    }
    out = Path(args.out) if args.out else ROOT / "selftest" / "cld_counterexample.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=list), encoding="utf-8")
    for key, value in checks.items():
        print(f"[cld] {key:<26} {'ok' if value else 'FAIL'}")
    print(f"[cld] verdict={payload['verdict']} -> {out}")
    return 0 if payload["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())