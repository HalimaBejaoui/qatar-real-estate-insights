"""Slim copy of the Property Finder listings file: only the fields the analysis needs.

Reads   data/property finder/propertyfinder_qa_listings_powerbi.csv (1.5 GB, 279 columns)
Writes  data/raw/listings/<capture date>/propertyfinder.parquet

Only listing facts are kept. No agent, broker or client fields, no titles,
descriptions, links or images (they can hold names and phone numbers).
Neither file is in the repository; only medians and model estimates are.

Steps (counts printed when run):
  - One property posted by several brokers counts once: same offer, type,
    bedrooms, price, size (rounded m2) and position (4 decimals, about 10 m).
  - Each listing is placed by its coordinates in the official PSA district
    (data/raw/open/qat_admin_boundaries.geojson.zip, admin level 3), which gives
    the same district key and zone as the registered sales.

clean_pf() gives the residential homes used for rents and yields: plausible ranges only
(monthly rent 1,000 to 300,000 QAR, sale price at least 100,000 QAR, size 15 to 5,000 m2),
without outliers (|robust z| above 4 on price per m2 by purpose, home type and area).

Run:  .venv/Scripts/python -X utf8 src/listings_pf.py
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from matplotlib.path import Path as Polygon

sys.path.insert(0, str(Path(__file__).resolve().parent))
from labels import normalize_ar  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "property finder" / "propertyfinder_qa_listings_powerbi.csv"
BOUNDARIES = ROOT / "data" / "raw" / "open" / "qat_admin_boundaries.geojson.zip"
PF_HOME = {"Apartment": "flat", "Penthouse": "flat", "Duplex": "flat", "Villa": "villa", "Townhouse": "villa",
           "Compound": "villa"}
PF_FILE = ROOT / "data" / "raw" / "listings" / "2026-12-17" / "propertyfinder.parquet"

SQL = """
SELECT id AS listing_id,
       CASE WHEN offering_type LIKE '%Rent' THEN 'rent' ELSE 'sale' END AS purpose,
       CASE WHEN offering_type LIKE 'Commercial%' THEN 'commercial' ELSE 'residential' END AS market,
       property_type,
       try_cast("price.value" AS DOUBLE) AS price_qar,
       "price.period" AS price_period,
       bedrooms AS bedrooms_raw, bathrooms AS bathrooms_raw,
       try_cast("size.value" AS DOUBLE) AS area_m2, "size.unit" AS size_unit,
       furnished, completion_status,
       is_direct_from_developer = 'True' AS from_developer,
       try_cast(listed_date AS TIMESTAMP) AS listed_date,
       try_cast(first_seen AS TIMESTAMP) AS captured_at,
       try_cast("location.coordinates.lat" AS DOUBLE) AS lat,
       try_cast("location.coordinates.lon" AS DOUBLE) AS lon,
       "location.type" AS location_type, "location.path_name" AS location_path,
       "location.name" AS location_name,
       amenities
FROM read_csv('{src}', header=true, all_varchar=true, max_line_size=10000000)
"""


def to_int(s: pd.Series) -> pd.Series:
    s = s.fillna("").astype(str).str.strip().str.lower()
    out = pd.to_numeric(s.str.extract(r"(\d+)")[0], errors="coerce")
    return out.mask(s.eq("studio"), 0)


def place(d: pd.DataFrame) -> pd.DataFrame:
    """District and zone of each listing from the official polygons."""
    with zipfile.ZipFile(BOUNDARIES) as z:
        feats = json.loads(z.read("qat_admin3.geojson"))["features"]
    pts = d[["lon", "lat"]].to_numpy()
    hit = np.full(len(d), -1)
    for i, ft in enumerate(feats):
        g = ft["geometry"]
        for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]):
            free = hit < 0
            inside = Polygon(np.array(poly[0])).contains_points(pts[free])
            hit[np.where(free)[0][inside]] = i
    props = [feats[i]["properties"] if i >= 0 else {} for i in hit]
    d["district_key"] = [normalize_ar(p["adm3_name1"]) if p else None for p in props]
    d["district_en"] = [p.get("adm3_name") for p in props]
    d["zone"] = [int(p["adm3_srcid"][6:9]) if p else np.nan for p in props]
    return d


def drop_outliers(d: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """|robust z| > 4 on log price per m2 within groups of 30 or more."""
    lp = np.log(d["ppm2"])
    g = d.assign(lp=lp).groupby(by)["lp"]
    mad = g.transform(lambda x: (x - x.median()).abs().median() * 1.4826)
    z = (lp - g.transform("median")) / mad.replace(0, np.nan)
    out = z.abs().gt(4) & g.transform("size").ge(30)
    return d[~out]


def clean_pf() -> pd.DataFrame:
    d = pd.read_parquet(PF_FILE)
    d = d[(d["market"] == "residential")].copy()
    d["home"] = d["property_type"].map(PF_HOME)
    d = d[d["home"].notna()]
    print(f"\nproperty finder, residential homes (repeats already dropped): {len(d):,}")
    d["area_name"] = np.where(d["pearl"], "The Pearl", d["city"])
    ok = d["area_m2"].between(15, 5000) & np.where(
        d["purpose"].eq("rent"), d["price_qar"].between(1000, 300000), d["price_qar"].ge(100000))
    print(f"outside plausible ranges: {int((~ok).sum()):,}")
    d = d[ok].assign(ppm2=lambda x: x["price_qar"] / x["area_m2"])
    n = len(d)
    d = drop_outliers(d, ["purpose", "home", "area_name"])
    print(f"outliers flagged: {n - len(d):,}; used: {len(d):,}")
    return d


def main() -> int:
    d = duckdb.connect().execute(SQL.format(src=SRC.as_posix())).df()
    print(f"listings read: {len(d):,}")
    assert d["listing_id"].is_unique
    assert set(d["size_unit"].dropna()) <= {"sqm"}, "sizes not all in m2"
    d["bedrooms"], d["bathrooms"] = to_int(d.pop("bedrooms_raw")), to_int(d.pop("bathrooms_raw"))
    d["city"] = d["location_path"].str.split(",").str[0].str.strip()
    d["pearl"] = d["location_path"].fillna("").str.contains("pearl", case=False)
    key = pd.DataFrame({"p": d["purpose"], "m": d["market"], "t": d["property_type"], "b": d["bedrooms"],
                        "v": d["price_qar"], "a": d["area_m2"].round(), "y": d["lat"].round(4),
                        "x": d["lon"].round(4)})
    rep = key.duplicated()
    print(f"same property posted again (dropped): {int(rep.sum()):,}")
    d = place(d[~rep].copy())
    print(f"kept: {len(d):,}; placed in an official district: {d['district_key'].notna().mean():.2%} "
          f"({d['district_key'].nunique()} districts, {d['zone'].nunique()} zones)")
    print(d.groupby(["market", "purpose"]).size().to_string())
    date = d["captured_at"].min().strftime("%Y-%m-%d")
    out = ROOT / "data" / "raw" / "listings" / date / "propertyfinder.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    d.drop(columns="size_unit").to_parquet(out, index=False)
    print(f"saved: {out.relative_to(ROOT).as_posix()}  (captured {d['captured_at'].min()} to {d['captured_at'].max()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
