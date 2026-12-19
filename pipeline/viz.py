"""Minimal deterministic renderer for stage 4.

This is not a general plotting library: it renders the declared chart families
(grouped bar, time series, scatter, correlation heatmap, boxplot) directly from a
spec dict so the numbers on the picture can be traced back to stats.json.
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
    files, errors = _save_formats(fig, spec, outdir)
    plt.close(fig)
    return {"files": files, "errors": errors, "ok": not errors, "dpi": spec["export"]["dpi"],
            "pixel": [int(round(width_in * spec["export"]["dpi"])), int(round(height_in * spec["export"]["dpi"]))]}

def _save_formats(fig, spec: dict, outdir: Path) -> tuple[list[dict], list[dict]]:
    files, errors = [], []
    for fmt in spec["export"]["formats"]:
        target = Path(outdir) / f"{spec['case_id']}_{spec['chart']}.{fmt}"
        try:
            kwargs = {"dpi": spec["export"]["dpi"]} if fmt in ("png", "tiff") else {}
            fig.savefig(target, format=fmt, **kwargs)
            files.append({"format": fmt, "path": str(target), "bytes": target.stat().st_size})
        except Exception as exc:  # noqa: BLE001 - keep other formats
            errors.append({"format": fmt, "error": f"{type(exc).__name__}: {exc}"})
    return files, errors


def _render_time_series(spec: dict, outdir: Path, fig) -> dict:
    ax = fig.add_subplot(111)
    rows = spec.get("values") or []
    levels = spec.get("series_levels") or sorted({str(r.get("level")) for r in rows})
    times = sorted({str(r.get("time")) for r in rows})
    for idx, level in enumerate(levels):
        block = [r for r in rows if str(r.get("level")) == level]
        if not block:
            continue
        lookup = {str(r.get("time")): r for r in block}
        y = [lookup.get(t, {}).get("mean") for t in times]
        ax.plot(times, y, marker="o", markersize=3, linewidth=1.2,
                color=PALETTE[idx % len(PALETTE)], label=str(level))
    ax.set_xlabel(spec["labels"]["x"])
    ax.set_ylabel(spec["labels"]["y"])
    ax.grid(axis="y", alpha=0.25, linewidth=0.4)
    if len(levels) > 1:
        ax.legend(frameon=False)
    step = max(1, len(times) // 8)
    ax.set_xticks(times[::step])
    ax.tick_params(axis="x", labelrotation=30)
    return {"points": len(rows), "series": len(levels)}


def _render_scatter(spec: dict, outdir: Path, fig) -> dict:
    ax = fig.add_subplot(111)
    pts = spec.get("values") or []
    ax.scatter([p["x"] for p in pts], [p["y"] for p in pts], s=18, color=PALETTE[0],
               edgecolor="black", linewidth=0.4)
    ax.set_xlabel(spec["labels"]["x"])
    ax.set_ylabel(spec["labels"]["y"])
    ax.grid(alpha=0.25, linewidth=0.4)
    return {"points": len(pts)}


def _render_heatmap(spec: dict, outdir: Path, fig) -> dict:
    ax = fig.add_subplot(111)
    payload = spec.get("values") or {}
    fields = payload.get("fields") or []
    matrix = np.asarray([[np.nan if v is None else float(v) for v in row]
                         for row in payload.get("matrix") or []], dtype=float)
    im = ax.imshow(matrix, vmin=-1.0, vmax=1.0, cmap="RdBu_r")
    ax.set_xticks(range(len(fields)))
    ax.set_yticks(range(len(fields)))
    ax.set_xticklabels(fields, rotation=30, ha="right")
    ax.set_yticklabels(fields)
    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            if np.isfinite(matrix[i, j]):
                ax.text(j, i, f"{matrix[i, j]:.2f}", ha="center", va="center", fontsize=6)
    fig.colorbar(im, ax=ax, shrink=0.85, label="Pearson r")
    return {"fields": len(fields)}


def _render_boxplot(spec: dict, outdir: Path, fig) -> dict:
    ax = fig.add_subplot(111)
    values = spec.get("values") or []
    stats = []
    for row in values:
        stats.append({
            "label": str(row.get("level")),
            "med": float(row["median"]), "q1": float(row["q1"]), "q3": float(row["q3"]),
            "whislo": float(row["whislo"]), "whishi": float(row["whishi"]),
            "fliers": [float(v) for v in (row.get("fliers") or [])],
            "mean": float(row.get("mean")),
        })
    positions = np.arange(1, len(stats) + 1)
    box = ax.bxp(stats, positions=positions, widths=0.55, showfliers=True, showmeans=True,
                 patch_artist=True,
                 boxprops={"facecolor": PALETTE[0], "edgecolor": "black", "linewidth": 0.6, "alpha": 0.85},
                 medianprops={"color": "black", "linewidth": 0.9},
                 meanprops={"marker": "D", "markerfacecolor": "white", "markeredgecolor": "black",
                            "markersize": 3},
                 whiskerprops={"linewidth": 0.8}, capprops={"linewidth": 0.8},
                 flierprops={"marker": "o", "markersize": 2.5, "markeredgecolor": "black",
                             "markerfacecolor": "none"})
    ax.set_xticks(positions)
    ax.set_xticklabels([f"{row.get('level')}\nn={row.get('n')}" for row in values])
    ax.set_xlim(0.3, len(stats) + 0.7)
    y_limits = (spec.get("axes") or {}).get("y", {}).get("limits")
    if y_limits and y_limits[0] is not None and y_limits[1] is not None:
        ax.set_ylim(float(y_limits[0]), float(y_limits[1]))
        span = float(y_limits[1]) - float(y_limits[0])
    else:
        span = 1.0
    ax.set_xlabel(spec["labels"]["x"])
    ax.set_ylabel(spec["labels"]["y"])
    ax.grid(axis="y", alpha=0.25, linewidth=0.4)
    ax.set_axisbelow(True)
    for idx, row in enumerate(values):
        letter = row.get("letter")
        if letter:
            top = max(float(row.get("whishi") or row["q3"]), float(row["q3"])) + 0.025 * span
            ax.text(positions[idx], top, str(letter), ha="center", va="bottom", fontsize=7)
    return {"groups": len(values), "samples": int(sum(int(row.get("n") or 0) for row in values)),
            "medians": [round(float(row["median"]), 6) for row in values],
            "quartiles": [[round(float(row["q1"]), 6), round(float(row["q3"]), 6)] for row in values]}


def render_figure(spec: dict, outdir: Path) -> dict:
    """Render the selected chart family and save all declared formats."""
    apply_style()
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    width_in = spec["export"]["width_mm"] / 25.4
    height_in = spec["export"]["height_mm"] / 25.4
    fig = plt.figure(figsize=(width_in, height_in))
    chart = spec.get("chart")
    if chart in ("bar_error", "bar"):
        plt.close(fig)
        result = render_bar(spec, outdir)
        result.update({"chart": chart})
        return result
    draw = {"time_series": _render_time_series, "scatter": _render_scatter,
            "correlation_heatmap": _render_heatmap, "boxplot": _render_boxplot}.get(chart)
    errors = []
    if draw is None:
        plt.close(fig)
        return {"files": [], "errors": [{"format": "all", "error": f"unsupported chart type: {chart}"}],
                "ok": False, "dpi": spec["export"]["dpi"],
                "pixel": [int(round(width_in * spec["export"]["dpi"])),
                          int(round(height_in * spec["export"]["dpi"]))], "chart": chart}
    inventory = draw(spec, outdir, fig)
    fig.tight_layout(pad=0.4)
    files, errors = _save_formats(fig, spec, outdir)
    plt.close(fig)
    return {"files": files, "errors": errors, "ok": not errors,
            "dpi": spec["export"]["dpi"], "chart": chart, "inventory": inventory,
            "pixel": [int(round(width_in * spec["export"]["dpi"])),
                      int(round(height_in * spec["export"]["dpi"]))]}

