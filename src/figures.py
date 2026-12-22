"""Static figures for the README and the findings note.

Run:  .venv/Scripts/python -X utf8 src/figures.py
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TABLES, FIGS = ROOT / "reports" / "tables", ROOT / "reports" / "figures"

# Reference palette, light mode (categorical slots 1 and 2, text and grid inks).
SURFACE, TEXT, TEXT_2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
SERIES_1, SERIES_2 = "#8a1538", "#8b929c"      # the website's maroon and grey
SOURCE = "Source: official weekly sales bulletins, Qatar Open Data Portal (data.gov.qa), CC BY 4.0"


def index_vs_median() -> Path:
    idx = pd.read_csv(TABLES / "price_index_quarterly.csv")
    a = idx[idx["segment"] == "all"].sort_values("quarter").reset_index(drop=True)
    a = a[a["quarter"] <= "2026Q3"]            # 2026Q4 is incomplete
    x = range(len(a))
    mix = pd.read_csv(TABLES / "mix_share_by_year.csv").set_index("year")
    land, homes = 100 * mix.loc[2020, "land"], 100 * (mix.loc[2026, "single_home"] + mix.loc[2026, "multi_home"])

    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=150, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ax.axhline(100, color=TEXT_2, lw=1.5, ls=(0, (6, 4)), zorder=1)

    ax.fill_between(x, a["low"], a["high"], color=SERIES_1, alpha=0.15, lw=0, zorder=2)
    ax.plot(x, a["naive_index"], color=SERIES_2, lw=2, solid_capstyle="round", zorder=3)
    ax.plot(x, a["index"], color=SERIES_1, lw=2, solid_capstyle="round", zorder=4)

    last = len(a) - 1
    ax.annotate("Jul to Sep 2020 = 100", (last, 100), xytext=(20, 0), textcoords="offset points",
                va="center", fontsize=9, color=TEXT_2)
    for col, name in (("naive_index", "Simple median"), ("index", "Like-for-like")):
        v = a[col].iloc[-1]
        ax.plot([last], [v], "o", ms=6, color=SERIES_2 if col == "naive_index" else SERIES_1,
                mec=SURFACE, mew=2, zorder=5)
        ax.annotate(f"{name}: {v:.0f}", (last, v), xytext=(20, 0), textcoords="offset points",
                    va="center", fontsize=10, color=TEXT)

    ticks = [i for i, q in enumerate(a["quarter"]) if q.endswith("Q1")]
    ax.set_xticks(ticks, [a["quarter"].iloc[i][:4] for i in ticks])
    ax.set_xlim(-0.5, last + 0.5)
    ax.grid(axis="y", color=GRID, lw=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, labelsize=9, length=0)

    fig.text(0.06, 0.95, "Qatar property prices: the simple median says +19%, like-for-like says +4%",
             fontsize=14, color=TEXT, weight="bold")
    fig.text(0.06, 0.905, "Quarterly price per m², all registered sales except flats; shaded band = 95% range of the like-for-like index.\n"
             f"The median rises because the mix moved from land ({land:.0f}% of sales in 2020) to homes ({homes:.0f}% in 2026),\n"
             "not because the same kind of property got dearer.",
             fontsize=9.5, color=TEXT_2, va="top")
    fig.text(0.06, 0.02, SOURCE + ". Like-for-like = hedonic regression on district, segment, usage and size.",
             fontsize=7.5, color=TEXT_2)
    fig.subplots_adjust(left=0.06, right=0.80, top=0.76, bottom=0.10)

    FIGS.mkdir(parents=True, exist_ok=True)
    out = FIGS / "index_vs_median.png"
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    return out


if __name__ == "__main__":
    print(index_vs_median())
