"""Render standalone reliability plots from the Phase 3 coverage tables."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

COLORS = {"original": "#596777", "cqr": "#2a5a9e", "adaptive": "#a34b2d"}
LABELS = {"original": "Timestral 28M", "cqr": "CQR", "adaptive": "Adaptive"}
NOMINALS = (0.5, 0.8, 0.9)


def _read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def reliability_plots(output):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = _read(output / "coverage_by_domain.csv")
    domains = sorted({row["domain"] for row in rows})
    fig, axes = plt.subplots(
        2, 2, figsize=(9, 8), sharex=True, sharey=True, layout="constrained"
    )
    for ax, domain in zip(axes.flat, domains, strict=True):
        ax.set_title(domain.replace("_", " ").title())
        x = [0.4, 1.0]
        ax.fill_between(
            x, [p - 0.03 for p in x], [p + 0.03 for p in x], color="#e4e9ee"
        )
        ax.plot(x, x, color="#adb8c4", linewidth=1)
        for method, color in COLORS.items():
            subset = sorted(
                (float(row["nominal"]), float(row["empirical"]), int(row["n"]))
                for row in rows
                if row["domain"] == domain
                and row["lead"] == "all"
                and row["method"] == method
            )
            nominal, empirical, count = zip(*subset, strict=True)
            ax.plot(nominal, empirical, "o-", color=color, label=LABELS[method])
            ax.set_title(f"{domain.replace('_', ' ').title()} · n = {count[0]:,}")
        ax.set(xlim=(0.43, 0.96), ylim=(0.25, 1.02), xticks=NOMINALS)
        ax.grid(axis="y", alpha=0.2)
    axes.flat[0].legend(loc="lower right", frameon=False)
    fig.supxlabel("Nominal coverage")
    fig.supylabel("Empirical coverage")
    fig.savefig(output / "reliability_by_domain.png", dpi=160)
    plt.close(fig)

    _lead_plot(output, rows, "domain", "reliability_by_domain_lead.png")
    _lead_plot(
        output,
        _read(output / "coverage_by_series.csv"),
        "dataset",
        "reliability_by_lead.png",
    )


def _lead_plot(output, rows, group, filename):
    import matplotlib.pyplot as plt

    series = sorted({row[group] for row in rows})
    fig, axes = plt.subplots(
        len(series),
        len(NOMINALS),
        figsize=(12, 2.0 * len(series)),
        sharey=True,
        squeeze=False,
        layout="constrained",
    )
    for index, (name, panels) in enumerate(zip(series, axes, strict=True)):
        for ax, level in zip(panels, NOMINALS, strict=True):
            ax.axhspan(-3, 3, color="#e4e9ee")
            ax.axhline(0, color="#adb8c4", linewidth=1)
            for method, color in COLORS.items():
                subset = sorted(
                    (int(row["lead"]), float(row["error_pp"]), int(row["n"]))
                    for row in rows
                    if row[group] == name
                    and row["lead"] != "all"
                    and float(row["nominal"]) == level
                    and row["method"] == method
                )
                leads, errors, count = zip(*subset, strict=True)
                ax.plot(
                    leads,
                    errors,
                    ".-",
                    color=color,
                    linewidth=1.1,
                    label=LABELS[method],
                )
            ax.set_title(f"{level:.0%}" if index == 0 else "", fontsize=10)
            ax.set_xlim(0.5, max(leads) + 0.5)
        sample = (
            f"{min(count):,}"
            if min(count) == max(count)
            else f"{min(count):,}-{max(count):,}"
        )
        panels[0].set_ylabel(f"{name}\nn = {sample}", fontsize=9)
    handles, labels = axes[0, -1].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncols=3, frameon=False)
    fig.supxlabel("Forecast lead (steps)")
    fig.supylabel("Empirical minus nominal coverage (percentage points)")
    fig.savefig(output / filename, dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    reliability_plots(args.output)


if __name__ == "__main__":
    main()
