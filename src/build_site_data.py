"""Small, public-safe files for the website (site/data/), built from the pipeline.

What goes in
  - Published tables from reports/tables (index, mix, volume, flats and land by
    district, coverage, model test results).
  - Lookups for the checker: districts with their Arabic names, municipality,
    zone, and how many sales each segment has; rent districts with a central
    map position (median of the listings there).
  - Comparable sales: portal rows only (data.gov.qa, CC BY 4.0), last 36 months.
    Rows from the publisher's files are never written here: those files are used
    for analysis only.
  - Asking-rent medians from Property Finder (17 Dec 2026), groups of 20 or more.

Never written: single listings, agent or broker details, rows from the publisher's own files.

Run:  .venv/Scripts/python -X utf8 src/build_site_data.py
"""
from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from labels import normalize_ar  # noqa: E402
from listings_pf import clean_pf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TABLES, CLEAN, META = ROOT / "reports" / "tables", ROOT / "data" / "clean", ROOT / "data" / "meta"
OUT = ROOT / "site" / "data"
COMPARABLE_MONTHS = 36

COPY = ["price_index_quarterly", "mix_share_by_year", "volume_value_yearly", "flats_by_district",
        "land_districts_2021_vs_2025", "check_coverage_vs_official", "model_sales_validation",
        "model_rent_validation"]


def boundary_names() -> dict:
    with zipfile.ZipFile(ROOT / "data" / "raw" / "open" / "qat_admin_boundaries.geojson.zip") as z:
        feats = json.loads(z.read("qat_admin3.geojson"))["features"]
    return {normalize_ar(f["properties"]["adm3_name1"]): f["properties"]["adm3_name1"] for f in feats}


def sale_lookup(s: pd.DataFrame, d: pd.DataFrame) -> pd.DataFrame:
    recent = s[s["date"] >= s["date"].max() - pd.DateOffset(months=COMPARABLE_MONTHS)]
    n = recent.groupby(["district_key", "segment"]).size().unstack(fill_value=0)
    n.columns = [f"n_{c}" for c in n.columns]
    usage = s.groupby(["district_key", "segment"])["usage_group"].agg(lambda x: x.mode().iat[0]).unstack()
    usage.columns = [f"usage_{c}" for c in usage.columns]
    out = d[["district_key", "district_en", "district_ar", "municipality_key", "municipality_en", "zone_number"]] \
        .drop_duplicates("district_key").set_index("district_key").join(n, how="inner").join(usage)
    return out.reset_index()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in COPY:
        shutil.copy(TABLES / f"{name}.csv", OUT / f"{name}.csv")

    s = pd.read_parquet(CLEAN / "sales.parquet")
    s = s[s["in_analysis"]].copy()
    s["type_stable"] = s["property_group"].replace({"villa": "single_home", "house": "single_home"})
    d = pd.read_csv(META / "districts.csv")
    look = sale_lookup(s, d)
    types = s.groupby("segment")["type_stable"].agg(lambda x: x.mode().iat[0])
    look.to_csv(OUT / "sale_districts.csv", index=False)
    types.rename("type_stable").reset_index().to_csv(OUT / "segment_types.csv", index=False)

    cutoff = s["date"].max() - pd.DateOffset(months=COMPARABLE_MONTHS)
    comp = s[(s["source"] == "portal") & (s["date"] >= cutoff)]
    comp = comp[["date", "district_key", "district_en", "segment", "area_m2", "price_per_m2", "property_value_qar"]]
    comp.to_parquet(OUT / "comparables_sales.parquet", index=False)

    u = pd.read_parquet(CLEAN / "units.parquet")
    u = u[u["in_analysis"]].copy()
    flats = u.groupby(["district_key", "district_en", "municipality_key"]).size().rename("n").reset_index()
    flats = flats.sort_values("n", ascending=False).drop_duplicates("district_key")
    flats.to_csv(OUT / "flat_districts.csv", index=False)
    u[u["source"] == "portal"][["date", "district_key", "district_en", "area_m2", "price_per_m2",
                                 "property_value_qar"]].to_parquet(OUT / "comparables_flats.parquet", index=False)

    ar = boundary_names()
    p = clean_pf()
    r = p[(p["purpose"] == "rent") & p["bedrooms"].notna()]
    rd = r.groupby("district_key").agg(district_en=("district_en", "first"), area_name=("area_name", lambda x: x.mode().iat[0]),
                                       zone=("zone", "median"), lat=("lat", "median"), lon=("lon", "median"),
                                       n=("price_qar", "size"), n_flat=("home", lambda x: int((x == "flat").sum())),
                                       n_villa=("home", lambda x: int((x == "villa").sum()))).reset_index()
    rd["district_ar"] = rd["district_key"].map(ar)
    rd = rd[rd["n"] >= 20]
    rd.to_csv(OUT / "rent_districts.csv", index=False)
    beds = (r.assign(bedrooms=r["bedrooms"].clip(upper=5).astype(int))
            .groupby(["area_name", "home", "bedrooms"])
            .agg(listings=("price_qar", "size"), median_rent_month=("price_qar", "median"),
                 median_size_m2=("area_m2", "median")).reset_index())
    beds[beds["listings"] >= 20].to_csv(OUT / "rent_by_beds_pf.csv", index=False)
    ptypes = r.groupby("home")["property_type"].agg(lambda x: sorted(x.unique())).to_dict()

    meta = {"sales_to": str(s["date"].max().date()), "sales_from": str(s["date"].min().date()),
            "sales_in_analysis": int(len(s)), "flats_to": str(u["date"].max().date()),
            "flats_in_analysis": int(len(u)), "pf_captured": "2026-12-17", "rent_listings": int(len(r)),
            "comparable_months": COMPARABLE_MONTHS, "property_types": ptypes}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"site data: {len(look)} sale districts, {len(flats)} flat districts, {len(rd)} rent districts, "
          f"{len(comp):,} comparable sales (portal only), meta {meta['sales_to']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
