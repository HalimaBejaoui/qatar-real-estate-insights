"""Data checks: coverage, zones and Eid dates. Writes reports/tables/check_*.csv.

1. Coverage: our sales count and value per year and quarter against the officially
   announced totals (press reports, data/meta/official_totals.csv; flats
   are reported separately there, so they are left out here).
2. Zones: each district's zone against the official PSA boundaries (admin level 3;
   the zone is in the source id).
3. Eid: the hard-coded first days of Eid against the Umm al-Qura calendar, and the
   working days around each Eid with no registrations in the sales data.

Run:  .venv/Scripts/python -X utf8 src/checks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from hijridate import Hijri

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clean import EID_FIRST_DAYS  # noqa: E402
from labels import normalize_ar  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TABLES, META = ROOT / "reports" / "tables", ROOT / "data" / "meta"


def coverage(s: pd.DataFrame) -> pd.DataFrame:
    s = s[s["date"].notna()].copy()
    s["value"] = s["share_value_qar"].fillna(s["property_value_qar"])
    off = pd.read_csv(META / "official_totals.csv", dtype={"period": str})
    rows = []
    for r in off.itertuples():
        per = s["date"].dt.to_period("Q" if "Q" in r.period else "Y").astype(str)
        part = s[per == r.period]
        rows.append({"period": r.period, "official_deals": r.deals, "our_sales": len(part),
                     "deals_coverage_pct": round(100 * len(part) / r.deals, 1) if pd.notna(r.deals) else None,
                     "official_value_bn": r.value_qr_bn, "our_value_bn": round(part["value"].sum() / 1e9, 3),
                     "value_coverage_pct": round(100 * part["value"].sum() / 1e9 / r.value_qr_bn, 1),
                     "source": r.url})
    return pd.DataFrame(rows)


def zones() -> pd.DataFrame:
    b = pd.read_excel(ROOT / "data" / "raw" / "open" / "qat_admin_boundaries.xlsx", sheet_name="qat_admin3")
    b["key"] = b["adm3_name1"].map(normalize_ar)
    b["zone"] = b["adm3_srcid"].str[6:9].astype(int)
    official = b.groupby("key")["zone"].agg(lambda z: sorted(set(z)))
    d = pd.read_csv(META / "districts.csv")
    d["official_zones"] = d["district_key"].map(official)
    d["agrees"] = [z in o if isinstance(o, list) and pd.notna(z) else pd.NA
                   for z, o in zip(d["zone_number"], d["official_zones"])]
    return d


def eid(s: pd.DataFrame) -> pd.DataFrame:
    daily = s[s["date"].notna()].groupby("date").size()
    rows = []
    for y in range(1441, 1449):
        for name, (m, day) in {"Eid al-Fitr": (10, 1), "Eid al-Adha": (12, 10)}.items():
            g = Hijri(y, m, day).to_gregorian()
            g = pd.Timestamp(g.year, g.month, g.day)
            if g < daily.index.min() or g > daily.index.max():
                continue
            ours = min(EID_FIRST_DAYS, key=lambda x: abs((x - g).days))
            window = pd.date_range(g - pd.Timedelta(days=4), g + pd.Timedelta(days=9))
            zero = [x for x in window if x.day_of_week in (6, 0, 1, 2, 3) and daily.get(x, 0) == 0]
            rows.append({"eid": name, "umm_al_qura": g.date(), "ours": ours.date(), "diff_days": (ours - g).days,
                         "zero_sale_workdays_nearby": len(zero),
                         "first_zero": min(zero).date() if zero else None,
                         "last_zero": max(zero).date() if zero else None})
    return pd.DataFrame(rows)


def main() -> int:
    s = pd.read_parquet(ROOT / "data" / "clean" / "sales.parquet")
    c = coverage(s)
    c.to_csv(TABLES / "check_coverage_vs_official.csv", index=False)
    print("1. coverage against the announced totals (sales, flats excluded):")
    print(c.drop(columns="source").to_string(index=False))

    d = zones()
    d[["district_key", "district_en", "municipality_en", "zone_number", "zone_match", "official_zones",
       "agrees", "rows"]].to_csv(TABLES / "check_zones.csv", index=False)
    linked = d.loc[d["zone_number"].notna(), "rows"].sum()
    both = d[d["agrees"].notna()]
    ok = both.loc[both["agrees"].astype(bool), "rows"].sum()
    print(f"\n2. zones: {linked:,} of {d['rows'].sum():,} sales linked to a zone "
          f"({100 * linked / d['rows'].sum():.1f}%); where the official boundaries know the name, "
          f"the zone is one of theirs for {ok:,} of {both['rows'].sum():,} ({100 * ok / both['rows'].sum():.2f}%)")
    top = d.sort_values("rows", ascending=False).head(40)
    print(f"   top 40 districts ({100 * top['rows'].sum() / d['rows'].sum():.0f}% of sales): "
          f"{int(top['zone_number'].notna().sum())} linked; not linked (name spans several zones): "
          + ", ".join(top.loc[top["zone_number"].isna(), "district_en"]))

    e = eid(s)
    e.to_csv(TABLES / "check_eid.csv", index=False)
    print("\n3. Eid first days against the Umm al-Qura calendar:")
    print(e.to_string(index=False))
    bad = int((e["diff_days"] != 0).sum())
    print(f"   {len(e) - bad} of {len(e)} match")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
