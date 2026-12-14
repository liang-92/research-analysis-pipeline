"""Minimal deterministic renderer for stage 4.

This is not a general plotting library: it draws exactly one thing, a group
comparison with a dispersion whisker and letters, and it draws it from a spec
dict so the numbers on the picture can be traced back to stats.json.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402

FONT_CANDIDATES = ["Source Han Sans SC", "Microsoft YaHei", "SimHei", "Arial", "DejaVu Sans"]
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9"]


def font_chain() -> list[str]:
    have = {f.name for f in font_manager.fontManager.ttflist}
    chain = [f for f in FONT_CANDIDATES if f in have]
    if "Arial" not in chain:
        chain.append("DejaVu Sans")
    # A list, not "sans-serif": only a list gives per-glyph fallback for CJK.
    return chain[:1] + [f for f in chain[1:] if f != chain[0]]


def apply_style() -> None:
    plt.rcParams.update({
        "font.family": font_chain(),
        "axes.unicode_minus": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "font.size": 7,
        "axes.labelsize": 8,
        "axes.titlesize": 9,
        "legend.fontsize": 7,
        "axes.linewidth": 0.75,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.major.width": 0.75,
        "ytick.major.width": 0.75,
        "figure.dpi": 120,
    })


def render_bar(spec: dict, outdir: Path) -> dict:
    apply_style()
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    width_in = spec["export"]["width_mm"] / 25.4
    height_in = spec["export"]["height_mm"] / 25.4
    fig, ax = plt.subplots(figsize=(width_in, height_in))
    levels = [r["level"] for r in spec["values"]]
    centres = [r["centre"] for r in spec["values"]]
    lower = [max(r["centre"] - r["lower"], 0.0) for r in spec["values"]]
    upper = [max(r["upper"] - r["centre"], 0.0) for r in spec["values"]]
    positions = np.arange(len(levels))
    ax.bar(positions, centres, width=0.62, color=PALETTE[0], edgecolor="black", linewidth=0.6,
           yerr=np.vstack([lower, upper]), capsize=2.0,
           error_kw={"elinewidth": 0.9, "ecolor": "black"})
    ax.set_xticks(positions)
    # n rides on the tick label: inside the plot it would collide with the axis
    # line and with the bar edge.
    ax.set_xticklabels([f"{lv}\nn={row['n']}" if row.get("n") else lv
                        for lv, row in zip(levels, spec["values"])])
    ax.set_xlabel(spec["labels"]["x"])
    ax.set_ylabel(spec["labels"]["y"])
    ax.set_ylim(*spec["axes"]["y"]["limits"])
    ax.set_xlim(-0.7, len(levels) - 0.3)
    ax.grid(axis="y", alpha=0.25, linewidth=0.4)
    ax.set_axisbelow(True)
    top = max(c + u for c, u in zip(centres, upper))
    for i, row in enumerate(spec["values"]):
        letter = row.get("letter")
        if letter:
            ax.text(i, top * 1.02 if top else top + 0.02, letter, ha="center", va="bottom", fontsize=7)
    fig.tight_layout(pad=0.4)
    files = []
    for fmt in spec["export"]["formats"]:
        target = outdir / f"{spec['case_id']}_{spec['chart']}.{fmt}"
        kwargs = {"dpi": spec["export"]["dpi"]} if fmt in ("png", "tiff") else {}
        fig.savefig(target, format=fmt, **kwargs)
        files.append({"format": fmt, "path": str(target), "bytes": target.stat().st_size})
    plt.close(fig)
    return {"files": files, "dpi": spec["export"]["dpi"],
            "pixel": [int(round(width_in * spec["export"]["dpi"])), int(round(height_in * spec["export"]["dpi"]))]}
