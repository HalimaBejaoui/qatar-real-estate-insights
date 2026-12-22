"""First exploration of the cleaned data: the numbers the project design will rest on.

Writes small tables to reports/tables/ and prints the headline numbers.
Every headline number is recomputed independently by src/recheck.py.

Run:  .venv/Scripts/python -X utf8 src/explore.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

ROOT = Path(__file__).resolve().parents[1]
CLEAN, RAW, OUT = ROOT / "data" / "clean", ROOT / "data" / "raw", ROOT / "reports" / "tables"

BASE_QUARTER = "2020Q3"   # first quarter of the bulletin (Jul to Sep 2020) = 100


def load() -> pd.DataFrame:
    s = pd.read_parquet(CLEAN / "sales.parquet")
    s = s[s["in_analysis"]].copy()
    s["quarter"] = s["date"].dt.to_period("Q").astype(str)
    s["year"] = s["date"].dt.year
    s["log_ppm2"] = np.log(s["price_per_m2"])
    s["log_area"] = np.log(s["area_m2"])
    return s


def hedonic_index(s: pd.DataFrame, label: str) -> pd.DataFrame:
    """Constant-quality index: log price per m2 on quarter, district, segment, usage and size.

    The quarter effects, relative to the base quarter, are the index. 95% intervals
    come from heteroskedasticity-robust (HC1) standard errors.
    """
    formula = ("log_ppm2 ~ C(quarter, Treatment(reference='%s')) + C(district_key) "
               "+ C(segment) + C(usage_group) + log_area + I(log_area**2) + is_share_sale"
               % BASE_QUARTER)
    if s["segment"].nunique() == 1:
        formula = formula.replace(" + C(segment)", "")
    fit = smf.ols(formula, data=s).fit(cov_type="HC1")
    rows = [{"quarter": BASE_QUARTER, "index": 100.0, "low": 100.0, "high": 100.0}]
    for name, coef in fit.params.items():
        if name.startswith("C(quarter"):
            q = name.split("[T.")[1].rstrip("]")
            se = fit.bse[name]
            rows.append({"quarter": q, "index": 100 * np.exp(coef),
                         "low": 100 * np.exp(coef - 1.96 * se), "high": 100 * np.exp(coef + 1.96 * se)})
    idx = pd.DataFrame(rows).sort_values("quarter").reset_index(drop=True)
    idx["sales"] = idx["quarter"].map(s.groupby("quarter").size())
    idx["segment"] = label
    print(f"  {label:<6} n={int(fit.nobs):>6}  R2={fit.rsquared:.3f}")
    return idx, fit


def naive_index(s: pd.DataFrame, label: str) -> pd.DataFrame:
    med = s.groupby("quarter")["price_per_m2"].median()
    return pd.DataFrame({"quarter": med.index, "naive_index": 100 * med.values / med[BASE_QUARTER],
                         "median_ppm2": med.values, "segment": label})


def cpi_quarterly() -> pd.DataFrame:
    c = pd.read_csv(RAW / "consumer-price-index-cpi-by-expenditure-group-monthly.csv", encoding="utf-8-sig")
    c["date"] = pd.to_datetime(c["year"].astype(str) + "-" + c["month"], format="%Y-%b")
    c["quarter"] = c["date"].dt.to_period("Q").astype(str)
    p = c[c["group_code"].isin([0, 4])].pivot_table(index="quarter", columns="group_code", values="cpi_index")
    p.columns = ["cpi_general", "cpi_housing"]
    return p.reset_index()


def rates_quarterly() -> pd.DataFrame:
    r = pd.read_csv(RAW / "monthly-weighted-average-interest-rates-on-credit-facilities-in-qatari-riyal.csv",
                    encoding="utf-8-sig")
    r = r[r["type_of_credit_facility"] == "Loans for Three Years and Above"].copy()
    r["date"] = pd.to_datetime(r["year"].astype(str) + "-" + r["month"], format="%Y-%B")
    r["quarter"] = r["date"].dt.to_period("Q").astype(str)
    return r.groupby("quarter")["interest_rate"].mean().rename("loan_rate_3y_plus").reset_index()


def supply_yearly() -> pd.DataFrame:
    frames = []
    for kind, pattern in (("permits", "building-permits-issued-by-type-of-permit-and-month-*.csv"),
                          ("completions", "building-completion-certificates-issued-by-type-of-certificate-and-month-*.csv")):
        for f in RAW.glob(pattern):
            d = pd.read_csv(f, encoding="utf-8-sig")
            type_col = [c for c in d.columns if c.startswith("type_of")][0]
            d = d[d[type_col].str.strip().str.lower() == "new building"]
            frames.append(d.groupby("year")["number"].sum().rename(kind).reset_index()
                          .assign(municipality=f.stem.split("-month-")[1]))
    sup = pd.concat(frames)
    sup["year"] = pd.to_numeric(sup["year"], errors="coerce").astype("Int64")
    sup = sup.groupby("year")[["permits", "completions"]].sum(min_count=1)
    return sup.reset_index()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    s = load()
    print(f"rows in analysis: {len(s)}")

    # 1. Mix: what sells changes over time.
    mix = (s.groupby(["year", "segment"]).size().unstack(fill_value=0))
    mix_share = mix.div(mix.sum(axis=1), axis=0).round(4)
    mix_share.to_csv(OUT / "mix_share_by_year.csv")
    print("\nshare of sales by segment and year:\n", (100 * mix_share).round(1).to_string())

    # 2. Constant-quality index vs naive median, for all, land and homes.
    print("\nhedonic models:")
    segments = {"all": s, "land": s[s["segment"] == "land"],
                "homes": s[s["segment"] == "single_home"]}
    idx_frames, naive_frames = [], []
    for label, part in segments.items():
        idx, _ = hedonic_index(part, label)
        idx_frames.append(idx)
        naive_frames.append(naive_index(part, label))
    index = pd.concat(idx_frames).merge(pd.concat(naive_frames), on=["quarter", "segment"], how="left")

    # 3. Real terms and rates.
    index = index.merge(cpi_quarterly(), on="quarter", how="left").merge(rates_quarterly(), on="quarter", how="left")
    base_cpi = index.loc[index["quarter"] == BASE_QUARTER, "cpi_general"].iloc[0]
    index["real_index"] = index["index"] / (index["cpi_general"] / base_cpi)
    index.to_csv(OUT / "price_index_quarterly.csv", index=False)

    last_full = "2026Q3"
    print(f"\nindex (base {BASE_QUARTER} = 100), selected quarters:")
    show = index[index["quarter"].isin([BASE_QUARTER, "2021Q4", "2022Q4", "2023Q4", "2024Q4", "2025Q4", last_full])]
    print(show[["segment", "quarter", "index", "low", "high", "naive_index", "real_index", "sales"]]
          .round(1).to_string(index=False))

    # 4. Flats.
    u = pd.read_parquet(CLEAN / "units.parquet")
    u = u[u["in_analysis"]]
    flats = (u.groupby("district_en").agg(sales=("price_per_m2", "size"), median_ppm2=("price_per_m2", "median"),
                                          median_value=("property_value_qar", "median"), median_area=("area_m2", "median"))
             .query("sales >= 20").sort_values("sales", ascending=False).round(0))
    flats.to_csv(OUT / "flats_by_district.csv")
    print("\nflats by district (>= 20 sales):\n", flats.to_string())

    # 5. Land prices by district, raw medians (descriptive only).
    land = s[s["segment"] == "land"]
    by_year = land[land["year"].isin([2021, 2025])].groupby(["district_en", "year"])["price_per_m2"].agg(["size", "median"])
    wide = by_year.unstack("year")
    wide = wide[(wide[("size", 2021)] >= 30) & (wide[("size", 2025)] >= 30)]
    wide.columns = [f"{a}_{b}" for a, b in wide.columns]
    wide["change_pct"] = 100 * (wide["median_2025"] / wide["median_2021"] - 1)
    wide = wide.sort_values("change_pct")
    wide.round(1).to_csv(OUT / "land_districts_2021_vs_2025.csv")
    print("\nland price per m2 by district, 2021 vs 2025 (raw medians, >= 30 sales each year):\n",
          wide.round(0).to_string())

    # 6. Supply.
    sup = supply_yearly()
    sales_year = s.groupby("year").size().rename("sales_in_analysis")
    sales_year.index = sales_year.index.astype("Int64")
    sup = sup.merge(sales_year, on="year", how="outer").sort_values("year")
    sup.to_csv(OUT / "supply_vs_sales_yearly.csv", index=False)
    print("\nnew-building permits and completions (sum of the 8 municipality files) vs sales:\n",
          sup.to_string(index=False))

    # 0. Raw-file facts quoted in the findings (rechecked by recheck.py with SQL).
    raw = pd.read_csv(RAW / "weekly-real-estates-sales-bulletin.csv", encoding="utf-8-sig")
    facts = pd.DataFrame([
        {"fact": "raw_rows", "value": len(raw)},
        {"fact": "empty_land_labelled_two_separate_villas",
         "value": int(((raw["nw_l_qr"] == "أرض فضاء") & (raw["property_type"] == "Two separate villas")).sum())},
    ])
    facts.to_csv(OUT / "headline_facts.csv", index=False)
    print("\nraw facts:\n", facts.to_string(index=False))

    # 7. Volume and value per year.
    allrows = pd.read_parquet(CLEAN / "sales.parquet")
    dated = allrows[allrows["date"].notna()]
    vol = dated.groupby(dated["date"].dt.year).agg(sales=("parcel_id", "size"),
                                                   value_changed_hands_bn=("share_value_qar", lambda v: v.sum() / 1e9),
                                                   median_value=("property_value_qar", "median"))
    vol.round(2).to_csv(OUT / "volume_value_yearly.csv")
    print("\nall dated sales per year (incl. flagged rows):\n", vol.round(2).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
