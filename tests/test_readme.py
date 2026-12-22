"""The README and findings: numbers match the tables and links work."""
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "reports" / "tables"
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_numbers_match_the_tables():
    q = pd.read_csv(TABLES / "price_index_quarterly.csv").query("segment == 'all'").set_index("quarter").loc["2026Q3"]
    assert f"look {q['naive_index'] - 100:.0f}% higher" in README and f"about {q['index'] - 100:.0f}%.**" in README
    land = 100 * pd.read_csv(TABLES / "mix_share_by_year.csv").set_index("year")["land"]
    assert f"In 2020, {land[2020]:.0f} of every 100" in README and f"in 2026, {land[2026]:.0f} were" in README
    s = pd.read_csv(TABLES / "model_sales_validation.csv").set_index(["model", "group", "method"])
    r = pd.read_csv(TABLES / "model_rent_validation.csv").set_index(["group", "method"])
    ours, naive = "gradient boosting (ours)", "district median"
    rows = [("Sale prices", s.loc[("sales", "all", ours)], s.loc[("sales", "all", naive)], "sales"),
            ("Flat prices", s.loc[("flats", "all", ours)], s.loc[("flats", "all", naive)], "sales"),
            ("Monthly rents", r.loc[("all", ours)], r.loc[("all", "simple median")], "listings")]
    for name, a, b, n in rows:
        line = next(x for x in README.splitlines() if x.startswith(f"| {name}"))
        for want in (f"{int(a[n]):,}", f"**{a['median_abs_error_pct']}%**", f"{b['median_abs_error_pct']}%", f"{a['inside_80pct_range']}%"):
            assert want in line, (name, want)
    assert s.loc[("sales", "land", ours), "median_abs_error_pct"] == s.loc[("sales", "land", naive), "median_abs_error_pct"] == 12.1
    assert f"({s.loc[('sales', 'single_home', ours), 'median_abs_error_pct']}% median error)" in README
    m = json.loads((ROOT / "site" / "data" / "meta.json").read_text(encoding="utf-8"))
    for want in (f"{m['sales_in_analysis']:,} sales", f"{m['flats_in_analysis']:,} flat sales", f"{m['rent_listings']:,} listings"):
        assert want in README


def test_links_point_to_real_files():
    for f in re.findall(r"\]\(([^)]+)\)", README):
        assert f.startswith("http") or (ROOT / f).exists(), f


def test_code_blocks_are_closed():
    assert len(re.findall(r"^```", README, flags=re.M)) % 2 == 0
