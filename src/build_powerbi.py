"""Build the Power BI executive dashboard as a PBIP project, all in code.

Writes
  powerbi/data/*.csv                       tidy, public-safe tables the model loads
  powerbi/qatar-real-estate.pbip           open this in Power BI Desktop
  powerbi/qatar-real-estate.SemanticModel  star schema, relationships, measures (TMDL)
  powerbi/qatar-real-estate.Report         five executive pages (PBIR)

Aggregates only: sales are summed per month, municipality and type, exactly as
registered: no sale is held back or moved.
District tables need 20+ sales; listing figures are medians of 20+ listings.

Time comparisons use only "like months": months whose data is complete in both
the selected year and the year before (no missing weekly report, not the first or last month).

The CSV folder is a Power Query parameter (DataFolder), set to this project's
powerbi/data folder; change it in Power BI if the project moves.

Run:  .venv/Scripts/python -X utf8 src/build_powerbi.py
"""
from __future__ import annotations

import json
import shutil
import sys
import uuid
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
CLEAN, META, TABLES, SITE = ROOT / "data" / "clean", ROOT / "data" / "meta", ROOT / "reports" / "tables", ROOT / "site" / "data"
PBI = ROOT / "powerbi"
DATA = PBI / "data"
NAME = "qatar-real-estate"
BASE_THEME = "Fluent2-CY26SU10"
LISTINGS_DATE = "2026-12-17"

SEGMENTS = [("land", "Land", "أرض", "Land"), ("single_home", "Single homes", "مساكن", "Homes"),
            ("multi_home", "Several homes on one plot", "عدة مساكن على قطعة", "Homes"),
            ("residential_building", "Residential buildings", "عمارات سكنية", "Buildings and commercial"),
            ("commercial", "Commercial", "تجاري", "Buildings and commercial"),
            ("other", "Other", "أخرى", "Buildings and commercial")]
TYPE_GROUPS = ["Land", "Homes", "Buildings and commercial"]
MUNICIPALITIES = [("Doha", "الدوحة"), ("Al Rayyan", "الريان"), ("Al Daayen", "الظعاين"), ("Al Wakra", "الوكرة"),
                  ("Umm Slal", "أم صلال"), ("Al Khor and Al Thakhira", "الخور والذخيرة"), ("Al Shamal", "الشمال"),
                  ("Al Shahniya", "الشحانية")]
INDEX_SERIES = {"all": "All property", "land": "Land", "homes": "Single homes"}
SEG_NAME = {k: n for k, n, *_ in SEGMENTS}
AREA_AR = {"All Qatar": "كل قطر", "Doha": "الدوحة", "Lusail": "لوسيل", "The Pearl": "اللؤلؤة", "Al Wakra": "الوكرة",
           "Al Khor": "الخور", "Al Shamal": "الشمال", "Umm Salal Mohammed": "أم صلال محمد", "Al Daayen": "الظعاين"}


# ================================================================ data
def build_data() -> dict:
    if DATA.exists():
        shutil.rmtree(DATA)
    DATA.mkdir(parents=True)
    s = pd.read_parquet(CLEAN / "sales.parquet")
    dated = s[s["date"].notna()].copy()
    first, last = dated["date"].min(), dated["date"].max()

    # ---- calendar: one row per day, full years; month flags
    weeks = pd.read_csv(CLEAN / "weeks.csv", parse_dates=["week_start"])
    # a month is incomplete if any working day (Sun-Thu) of a week with a missing bulletin falls in it:
    # missing_run = several zero weeks in a row; low_unexplained = a single zero week outside Eid
    gap_weeks = weeks.loc[weeks["status"].isin(["missing_run", "low_unexplained"]), "week_start"]
    gap_months = {(w + pd.Timedelta(days=d)).to_period("M") for w in gap_weeks for d in range(5)}
    months = pd.period_range(f"{first.year}-01", f"{last.year}-12", freq="M")
    complete = {p: bool(p.start_time >= first and p.end_time < last + pd.Timedelta(days=1) and p not in gap_months)
                for p in months}
    like = {p: complete[p] and complete.get(p - 12, False) for p in months}

    def like_text(year: int) -> str:
        """'like months Feb, Apr–Sep': the compared months, runs joined with a dash."""
        ms = [p.month for p in months if p.year == year and like[p]]
        runs, out = [], []
        for m in ms:
            if runs and m == runs[-1][-1] + 1:
                runs[-1].append(m)
            else:
                runs.append([m])
        name = lambda m: pd.Timestamp(2000, m, 1).strftime("%b")
        for r in runs:
            out.append(name(r[0]) if len(r) == 1 else f"{name(r[0])}–{name(r[-1])}")
        if not ms:
            return ""
        if len(ms) < MIN_LIKE:
            return f"no % change vs last year: only {', '.join(out)} comparable"
        return "like months " + ", ".join(out)
    like_txt = {y: like_text(y) for y in range(first.year, last.year + 1)}
    days = pd.date_range(f"{first.year}-01-01", f"{last.year}-12-31")
    per = days.to_period("M")
    cal = pd.DataFrame({
        "Date": days.date, "Year": days.year, "Quarter": "Q" + days.quarter.astype(str),
        "Year Quarter": days.year.astype(str) + " Q" + days.quarter.astype(str),
        "Year Quarter Order": days.year * 4 + days.quarter,
        "Quarter Start": days.to_period("Q").start_time.date,
        "Month": days.strftime("%b"), "Month No": days.month, "Month Year": days.strftime("%b %Y"),
        "Year Month Order": days.year * 12 + days.month, "Month Start": per.start_time.date,
        "Month Complete": [complete[p] for p in per], "Like Month": [like[p] for p in per],
        "Like Months Text": [like_txt[y] for y in days.year]})
    cal.to_csv(DATA / "date.csv", index=False)

    # ---- sales fact: month x municipality x type
    dated["Month Start"] = dated["date"].dt.to_period("M").dt.start_time.dt.date
    a = dated["in_analysis"]
    dated = dated.assign(**{"Deal Count": 1,
                            "Value QAR": dated["share_value_qar"], "Analysis Deal Count": a.astype(int),
                            "Analysis Value QAR": dated["property_value_qar"].where(a, 0.0),
                            "Analysis Area m2": dated["area_m2"].where(a, 0.0)})
    keys = ["Month Start", "Municipality", "Segment Key"]
    cells = (dated.rename(columns={"municipality_en": "Municipality", "segment": "Segment Key"})
             .groupby(keys, as_index=False)[["Deal Count", "Value QAR", "Analysis Deal Count",
                                             "Analysis Value QAR", "Analysis Area m2"]].sum())
    fact = cells.copy()
    fact[["Deal Count", "Analysis Deal Count"]] = fact[["Deal Count", "Analysis Deal Count"]].astype(int)
    fact.round(2).to_csv(DATA / "sales_monthly.csv", index=False)
    assert set(fact["Municipality"]) <= {n for n, _ in MUNICIPALITIES}

    # ---- price index
    idx = pd.read_csv(TABLES / "price_index_quarterly.csv")
    qp = pd.PeriodIndex(idx["quarter"], freq="Q")
    idx["Quarter Start"] = qp.start_time.date
    idx["Quarter Complete"] = qp.end_time < last + pd.Timedelta(days=1)
    idx = idx.assign(Series=idx["segment"].map(INDEX_SERIES)).rename(columns={
        "index": "Index", "low": "Index Low", "high": "Index High", "naive_index": "Simple Median Index",
        "real_index": "Real Index", "sales": "Index Sales", "median_ppm2": "Median Price m2"})
    idx[["Quarter Start", "Quarter Complete", "Series", "Index", "Index Low", "Index High", "Simple Median Index",
         "Real Index", "Index Sales", "Median Price m2"]].round(6).to_csv(DATA / "price_index.csv", index=False)

    # ---- dimensions
    pd.DataFrame([{"Segment Key": k, "Segment": n, "Segment (Arabic)": ar, "Segment Order": i, "Type Group": g,
                   "Type Group Order": TYPE_GROUPS.index(g) + 1}
                  for i, (k, n, ar, g) in enumerate(SEGMENTS, 1)]).to_csv(DATA / "segment.csv", index=False)
    pd.DataFrame([{"Municipality": n, "Municipality (Arabic)": ar, "Municipality Order": i}
                  for i, (n, ar) in enumerate(MUNICIPALITIES, 1)]
                 ).to_csv(DATA / "municipality.csv", index=False)

    # ---- districts, last 36 months
    since = last - pd.DateOffset(months=36)
    dname = pd.read_csv(META / "districts.csv")[["district_key", "district_ar"]].drop_duplicates("district_key")
    an = s[s["in_analysis"] & (s["date"] >= since)]
    dp = (an.groupby(["district_key", "district_en", "municipality_en", "segment"])
          .agg(**{"Deal Count": ("price_per_m2", "size"), "Median Price m2": ("price_per_m2", "median"),
                  "Median Size m2": ("area_m2", "median")}).reset_index())
    dp = dp[dp["Deal Count"] >= 20].sort_values("Deal Count", ascending=False).groupby("segment").head(10)
    dp = dp.merge(dname, on="district_key", how="left").drop(columns="district_key").rename(columns={
        "district_en": "District", "district_ar": "District (Arabic)", "municipality_en": "Municipality",
        "segment": "Segment Key"})
    dp.round(0).to_csv(DATA / "district_prices.csv", index=False)

    rec = dated[dated["date"] >= since].copy()
    rec["district_key"] = rec["district_key"].fillna("")
    da = (rec.groupby(["district_key", "municipality_en"], as_index=False)
          .agg(District=("district_en", "first"), **{"Deal Count": ("Deal Count", "sum"),
                                                     "Value QAR": ("Value QAR", "sum")}))
    top = da[(da["Deal Count"] >= 20) & (da["district_key"] != "")].nlargest(10, "Value QAR")
    rest = (da.drop(top.index).groupby("municipality_en", as_index=False)[["Deal Count", "Value QAR"]].sum()
            .assign(District="Other districts", district_key=""))
    da = pd.concat([top, rest], ignore_index=True).merge(dname, on="district_key", how="left")
    da["District (Arabic)"] = da["district_ar"].fillna("مناطق أخرى")
    da["Top 10"] = da["District"] != "Other districts"
    da = da.rename(columns={"municipality_en": "Municipality"})[
        ["District", "District (Arabic)", "Municipality", "Top 10", "Deal Count", "Value QAR"]]
    assert abs(da["Value QAR"].sum() - rec["Value QAR"].sum()) < 1
    da.round(2).to_csv(DATA / "district_activity.csv", index=False)

    fl = pd.read_csv(TABLES / "flats_by_district.csv").rename(columns={
        "district_en": "District", "sales": "Deal Count", "median_ppm2": "Median Price m2",
        "median_value": "Median Price QAR", "median_area": "Median Size m2"})
    u = pd.read_parquet(CLEAN / "units.parquet")
    fl["District (Arabic)"] = fl["District"].map(u.drop_duplicates("district_en").set_index("district_en")["district_key"])
    fl = fl.nlargest(10, "Deal Count")
    fl.to_csv(DATA / "flats_by_district.csv", index=False)

    # ---- rents and gross rental yield (Property Finder asking prices)
    rb = pd.read_csv(SITE / "rent_by_beds_pf.csv")
    rb = rb.assign(**{"Home": rb["home"].map({"flat": "Flat", "villa": "Villa"}),
                      "Bedrooms": rb["bedrooms"].map(lambda b: "Studio" if b == 0 else ("5+ bed" if b >= 5 else f"{b} bed")),
                      "Bedrooms Order": rb["bedrooms"], "Area (Arabic)": rb["area_name"].map(AREA_AR)})
    rb = rb.rename(columns={"area_name": "Area", "listings": "Listing Count", "median_rent_month": "Median Rent QAR",
                            "median_size_m2": "Median Size m2"})
    rb[["Area", "Area (Arabic)", "Home", "Bedrooms", "Bedrooms Order", "Listing Count", "Median Rent QAR",
        "Median Size m2"]].to_csv(DATA / "rents.csv", index=False)

    from listings_pf import clean_pf
    pf = clean_pf()

    # like with like: rents against ready homes for sale; off-plan homes cannot be rented yet, and
    # in Al Khor a branded off-plan project would otherwise double the price per m2
    pf = pf[(pf["purpose"] == "rent") | pf["completion_status"].isin(["completed", "completed_primary"])]

    def yld(g: pd.DataFrame) -> pd.Series:
        r, b = g[g["purpose"] == "rent"], g[g["purpose"] == "sale"]
        return pd.Series({"Rent Listings": len(r), "Sale Listings": len(b),
                          "Median Rent per m2": r["ppm2"].median(), "Median Price per m2": b["ppm2"].median()})
    by_area = pf.groupby(["area_name", "home"]).apply(yld, include_groups=False).reset_index()
    allq = pf.groupby("home").apply(yld, include_groups=False).reset_index().assign(area_name="All Qatar")
    ry = pd.concat([allq, by_area], ignore_index=True)
    ry = ry[(ry["Rent Listings"] >= 20) & (ry["Sale Listings"] >= 20)].copy()
    ry["Gross Yield"] = (12 * ry["Median Rent per m2"] / ry["Median Price per m2"]).round(4)
    ry = ry.assign(Home=ry["home"].map({"flat": "Flat", "villa": "Villa"}), **{
        "Area (Arabic)": ry["area_name"].map(AREA_AR)}).rename(columns={"area_name": "Area"})
    ry[["Rent Listings", "Sale Listings"]] = ry[["Rent Listings", "Sale Listings"]].astype(int)
    ry[["Area", "Area (Arabic)", "Home", "Rent Listings", "Sale Listings", "Median Rent per m2",
        "Median Price per m2", "Gross Yield"]].round({"Median Rent per m2": 2, "Median Price per m2": 0}).to_csv(
        DATA / "rental_yield.csv", index=False)

    # ---- data trust
    cov = pd.read_csv(TABLES / "check_coverage_vs_official.csv").rename(columns={
        "period": "Period", "official_deals": "Official Deals", "our_sales": "Deals In Data",
        "deals_coverage_pct": "Deals Coverage %", "official_value_bn": "Official Value QAR bn",
        "our_value_bn": "Value In Data QAR bn", "value_coverage_pct": "Value Coverage %", "source": "Source"})
    cov["Period Order"] = range(1, len(cov) + 1)
    cov.to_csv(DATA / "coverage.csv", index=False)

    sv = pd.read_csv(TABLES / "model_sales_validation.csv")
    sv["Checker"] = sv["model"].map({"sales": "Sale price", "flats": "Flat price"})
    rv = pd.read_csv(TABLES / "model_rent_validation.csv").rename(columns={"listings": "sales"})
    rv["Checker"] = "Monthly rent"
    acc = pd.concat([sv, rv], ignore_index=True)
    acc = acc[~acc["method"].str.contains("test only")]
    acc["Method Kind"] = acc["method"].map({"gradient boosting (ours)": "Our model", "district median": "Simple median",
                                            "simple median": "Simple median"}).fillna("Other method")
    acc["Group"] = acc["group"].map(lambda g: SEG_NAME.get(g, g)).replace({"all": "All"})
    acc = acc.rename(columns={"method": "Method", "sales": "Test Count", "median_abs_error_pct": "Median Error %",
                              "within_10pct": "Within 10 %", "inside_80pct_range": "Inside 80% Range %"})
    acc[["Checker", "Group", "Method", "Method Kind", "Test Count", "Median Error %", "Within 10 %",
         "Inside 80% Range %"]].to_csv(DATA / "model_accuracy.csv", index=False)

    pd.DataFrame([{"Last Sale Date": last.date(), "Listings Date": LISTINGS_DATE,
                   "First Sale Date": first.date()}]).to_csv(DATA / "refresh_info.csv", index=False)

    facts = {"last_day": last, "first_day": first, "areas": [a for a in ry["Area"].unique() if a != "All Qatar"],
             "top_districts": top["District"].tolist()}
    print(f"powerbi data: {len(cal)} days, {len(fact)} sales cells, "
          f"{len(da)} district-activity rows, {len(ry)} yield groups; sales {len(dated):,} to {last.date()}")
    print(f"like months: {sum(like.values())} of {len(months)}; incomplete months in range: "
          + ", ".join(str(p) for p in months if not complete[p] and p.end_time >= first))
    return facts


# ================================================================ helpers
def gid(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "qatar-real-estate/" + "/".join(parts)))


def hid(*parts: str) -> str:
    return gid(*parts).replace("-", "")[:20]


def q(name: str) -> str:
    return f"'{name}'" if any(c in name for c in " ()%&-0123456789") or not name.isidentifier() else name


# ================================================================ semantic model (TMDL)
H = ["isHidden"]
# table: (file, description, table extras, columns); column: (name, type, format, description, extras)
TABLES_SPEC = {
    "Date": ("date.csv", "Calendar, one row per day, full years. Marked as the date table. Month Complete and Like "
             "Month drive every year-on-year measure.", ["dataCategory: Time"], [
        ("Date", "dateTime", "dd mmm yyyy", "Calendar date. Related to every dated fact.", ["isKey"]),
        ("Year", "int64", "0", "Calendar year.", []),
        ("Quarter", "string", None, "Q1 to Q4.", []),
        ("Year Quarter", "string", None, "e.g. 2026 Q3.", ["sortByColumn: 'Year Quarter Order'"]),
        ("Year Quarter Order", "int64", "0", "Sort order.", H),
        ("Quarter Start", "dateTime", "yyyy", "First day of the quarter; use on trend axes.", []),
        ("Month", "string", None, "Jan to Dec.", ["sortByColumn: 'Month No'"]),
        ("Month No", "int64", "0", "1 to 12.", H),
        ("Month Year", "string", None, "e.g. Sep 2026.", ["sortByColumn: 'Year Month Order'"]),
        ("Year Month Order", "int64", "0", "Sort order.", H),
        ("Month Start", "dateTime", "mmm yyyy", "First day of the month.", H),
        ("Month Complete", "boolean", None, "True when the data covers the whole month: false for Jul 2020 "
         "(data starts 5 Jul), Dec 2026 (to date) and every month with a missing weekly report.", []),
        ("Like Month", "boolean", None, "True when this month and the same month a year earlier are both "
         "complete. Year-on-year measures use only these months.", []),
        ("Like Months Text", "string", None, "The like months of this row's year in words, for labels.", []),
    ]),
    "Sales Monthly": ("sales_monthly.csv", "Registered property sales (land, homes, buildings; flats are separate) "
                      "summed per month, municipality and type, from the weekly registered-sales bulletins.", [], [
        ("Month Start", "dateTime", "mmm yyyy", "Month. Related to Date.", H),
        ("Municipality", "string", None, "Related to Municipality.", H),
        ("Segment Key", "string", None, "Related to Segment.", H),
        ("Deal Count", "int64", "#,0", "Registered sales (parcel rows).", H),
        ("Value QAR", "double", "#,0", "Value of the shares actually sold, QAR.", H),
        ("Analysis Deal Count", "int64", "#,0", "Sales used for price per m² (no outliers).", H),
        ("Analysis Value QAR", "double", "#,0", "Full property value of the analysis sales, QAR.", H),
        ("Analysis Area m2", "double", "#,0", "Plot area of the analysis sales, m².", H),
    ]),
    "Segment": ("segment.csv", "Property types and their three executive groups.", [], [
        ("Segment Key", "string", None, "Type key.", ["isKey", "isHidden"]),
        ("Segment", "string", None, "Property type.", ["sortByColumn: 'Segment Order'"]),
        ("Segment (Arabic)", "string", None, "نوع العقار", []),
        ("Segment Order", "int64", "0", "Sort order.", H),
        ("Type Group", "string", None, "Land, Homes, or Buildings and commercial.", ["sortByColumn: 'Type Group Order'"]),
        ("Type Group Order", "int64", "0", "Sort order.", H),
    ]),
    "Municipality": ("municipality.csv", "Municipalities of Qatar.", [], [
        ("Municipality", "string", None, "Municipality.", ["isKey", "sortByColumn: 'Municipality Order'"]),
        ("Municipality (Arabic)", "string", None, "البلدية", []),
        ("Municipality Order", "int64", "0", "Sort order.", H),
    ]),
    "Price Index": ("price_index.csv", "Quarterly like-for-like (hedonic) price index, Jul-Sep 2020 = 100, with 95% "
                    "range, next to the simple median price per m² on the same base.", [], [
        ("Quarter Start", "dateTime", "yyyy-mm-dd", "Quarter. Related to Date.", H),
        ("Quarter Complete", "boolean", None, "True when the quarter has ended in the data.", H),
        ("Series", "string", None, "All property, Land or Single homes.", []),
        ("Index", "double", "0.0", "Like-for-like index.", H),
        ("Index Low", "double", "0.0", "Lower end of the 95% range.", H),
        ("Index High", "double", "0.0", "Upper end of the 95% range.", H),
        ("Simple Median Index", "double", "0.0", "Simple median price per m², same base.", H),
        ("Real Index", "double", "0.0", "Index after inflation (general CPI); ends Dec 2025.", H),
        ("Index Sales", "int64", "#,0", "Sales used that quarter.", H),
        ("Median Price m2", "double", "#,0", "Simple median QAR per m².", H),
    ]),
    "District Prices": ("district_prices.csv", "Median price per m² over the last 36 months: the 10 busiest "
                        "districts of each type, at least 20 sales each.", [], [
        ("District", "string", None, "District.", []),
        ("District (Arabic)", "string", None, "المنطقة", []),
        ("Municipality", "string", None, "Related to Municipality.", H),
        ("Segment Key", "string", None, "Related to Segment.", H),
        ("Deal Count", "int64", "#,0", "Sales in the 36 months.", H),
        ("Median Price m2", "double", "#,0", "Median QAR per m².", H),
        ("Median Size m2", "double", "#,0", "Median plot size, m².", H),
    ]),
    "District Activity": ("district_activity.csv", "Value traded over the last 36 months: the 10 districts with "
                          "the most value (20+ sales), and all other districts per municipality.", [], [
        ("District", "string", None, "District, or Other districts.", []),
        ("District (Arabic)", "string", None, "المنطقة", []),
        ("Municipality", "string", None, "Related to Municipality.", H),
        ("Top 10", "boolean", None, "True for the 10 districts with the most value.", H),
        ("Deal Count", "int64", "#,0", "Sales in the 36 months.", H),
        ("Value QAR", "double", "#,0", "Value traded, QAR.", H),
    ]),
    "Flats by District": ("flats_by_district.csv", "Registered flat sales since Aug 2025, districts with 20 or "
                          "more sales.", [], [
        ("District", "string", None, "District.", []),
        ("Deal Count", "int64", "#,0", "Flat sales.", H),
        ("Median Price m2", "double", "#,0", "Median QAR per m².", H),
        ("Median Price QAR", "double", "#,0", "Median price, QAR.", H),
        ("Median Size m2", "double", "#,0", "Median size, m².", H),
        ("District (Arabic)", "string", None, "المنطقة", []),
    ]),
    "Rents": ("rents.csv", "Median advertised monthly rent, Property Finder listings captured 17 Dec 2026, "
              "groups of 20 or more listings.", [], [
        ("Area", "string", None, "Area.", []),
        ("Area (Arabic)", "string", None, "المنطقة", []),
        ("Home", "string", None, "Flat or villa.", []),
        ("Bedrooms", "string", None, "Studio to 5+ bedrooms.", ["sortByColumn: 'Bedrooms Order'"]),
        ("Bedrooms Order", "int64", "0", "Sort order.", H),
        ("Listing Count", "int64", "#,0", "Listings in the group.", H),
        ("Median Rent QAR", "double", "#,0", "Median asking rent per month, QAR.", H),
        ("Median Size m2", "double", "#,0", "Median size, m².", H),
    ]),
    "Rental Yield": ("rental_yield.csv", "Gross rental yield from Property Finder asking prices of ready homes (17 Dec 2026): "
                     "12 x median monthly rent per m² / median asking price per m², by area and home type, "
                     "20+ rent and 20+ sale listings. Before costs, vacancy and service charges.", [], [
        ("Area", "string", None, "Area, or All Qatar.", []),
        ("Area (Arabic)", "string", None, "المنطقة", []),
        ("Home", "string", None, "Flat or villa.", []),
        ("Rent Listings", "int64", "#,0", "Rent listings behind the median.", H),
        ("Sale Listings", "int64", "#,0", "Sale listings behind the median.", H),
        ("Median Rent per m2", "double", "#,0.0", "Median asking rent per m² per month, QAR.", H),
        ("Median Price per m2", "double", "#,0", "Median asking price per m², QAR.", H),
        ("Gross Yield", "double", "0.0%", "Annual rent / price.", H),
    ]),
    "Coverage": ("coverage.csv", "Deals and value in this data against the officially announced totals "
                 "(press reports).", [], [
        ("Period", "string", None, "Year or quarter.", ["sortByColumn: 'Period Order'"]),
        ("Official Deals", "double", "#,0", "Deals announced.", []),
        ("Deals In Data", "int64", "#,0", "Registered sales in this data.", []),
        ("Deals Coverage %", "double", "0.0", "Deals in data as % of announced.", []),
        ("Official Value QAR bn", "double", "0.00", "Value announced, QAR bn.", []),
        ("Value In Data QAR bn", "double", "0.00", "Value in this data, QAR bn.", []),
        ("Value Coverage %", "double", "0.0", "Value in data as % of announced.", []),
        ("Source", "string", None, "Article with the announced figures.", []),
        ("Period Order", "int64", "0", "Sort order.", H),
    ]),
    "Model Accuracy": ("model_accuracy.csv", "Fair-price and fair-rent checker tested on data it never learned "
                       "from, next to simple methods.", [], [
        ("Checker", "string", None, "Sale price, Flat price or Monthly rent.", []),
        ("Group", "string", None, "All, or a type, bedroom group or area.", []),
        ("Method", "string", None, "Method name.", []),
        ("Method Kind", "string", None, "Our model, Simple median or Other method.", []),
        ("Test Count", "int64", "#,0", "Sales or listings tested.", H),
        ("Median Error %", "double", "0.0", "Half of estimates were closer than this.", H),
        ("Within 10 %", "double", "0.0", "% of estimates within 10%.", H),
        ("Inside 80% Range %", "double", "0.0", "% of real prices inside the 80% range.", H),
    ]),
    "Refresh Info": ("refresh_info.csv", "Dates of the data in this model.", ["isHidden"], [
        ("Last Sale Date", "dateTime", "d mmm yyyy", "Last registered sale in the data.", []),
        ("Listings Date", "dateTime", "d mmm yyyy", "Property Finder capture date.", []),
        ("First Sale Date", "dateTime", "d mmm yyyy", "First registered sale in the data.", []),
    ]),
}

SM = "'Sales Monthly'"
LIKE = "KEEPFILTERS ( 'Date'[Like Month] = TRUE () )"
LIKE_PY = "CALCULATETABLE ( SAMEPERIODLASTYEAR ( 'Date'[Date] ), 'Date'[Like Month] = TRUE () )"
ONE_YEAR = "HASONEVALUE ( 'Date'[Year] )"
MIN_LIKE = 3  # fewer comparable months than this: no year-on-year % for the year
COMPARABLE = (f"{ONE_YEAR} && ( HASONEVALUE ( 'Date'[Month Start] ) || "
              f"CALCULATE ( DISTINCTCOUNT ( 'Date'[Month Start] ), 'Date'[Like Month] = TRUE () ) >= {MIN_LIKE} )")
PCT = "+0.0%;-0.0%;0.0%"


def yoy(cur: str, py: str) -> str:
    return (f"VAR cur = {cur} VAR py = {py} RETURN IF ( {COMPARABLE} && NOT ISBLANK ( cur ) && NOT ISBLANK ( py ), "
            "DIVIDE ( cur - py, py ) )")


def index_at(series: str, column: str = "Index", when: str = "q") -> str:
    return (f"CALCULATE ( AVERAGE ( 'Price Index'[{column}] ), REMOVEFILTERS ( 'Date' ), "
            f"'Price Index'[Series] = \"{series}\", 'Price Index'[Quarter Start] = {when} )")


def index_yoy(series: str) -> str:
    return (f"VAR q = [Index Quarter] VAR cur = {index_at(series)} VAR ago = {index_at(series, when='EDATE ( q, -12 )')} "
            "RETURN IF ( NOT ISBLANK ( cur ) && NOT ISBLANK ( ago ), DIVIDE ( cur, ago ) - 1 )")


def acc(checker: str, kind: str = "Our model") -> str:
    return (f"DIVIDE ( CALCULATE ( MAX ( 'Model Accuracy'[Median Error %] ), 'Model Accuracy'[Checker] = \"{checker}\", "
            f"'Model Accuracy'[Group] = \"All\", 'Model Accuracy'[Method Kind] = \"{kind}\" ), 100 )")


VAL = f"SUM ( {SM}[Value QAR] )"
MEASURES = [
    # (name, expression, format, folder, description)
    ("Value Traded (QAR bn)", f"DIVIDE ( {VAL}, 1e9 )", "#,0.0", "01 Value",
     "Value of the property shares sold in the selection, QAR billion."),
    ("Value Traded PY (QAR bn)", "CALCULATE ( [Value Traded (QAR bn)], SAMEPERIODLASTYEAR ( 'Date'[Date] ) )",
     "#,0.0", "01 Value", "Same period one year earlier."),
    ("Value Like Months (QAR bn)", f"CALCULATE ( [Value Traded (QAR bn)], {LIKE} )", "#,0.0", "01 Value",
     "Value in the like months of the selection (complete this year and last year)."),
    ("Value Like Months PY (QAR bn)", f"CALCULATE ( [Value Traded (QAR bn)], {LIKE_PY} )", "#,0.0", "01 Value",
     "Value in the same like months one year earlier."),
    ("Value YoY %", yoy("[Value Like Months (QAR bn)]", "[Value Like Months PY (QAR bn)]"), PCT, "01 Value",
     "Change in value vs last year over like months only. Blank unless one year is selected."),
    ("Value YoY Change (QAR bn)", "VAR cur = [Value Like Months (QAR bn)] VAR py = [Value Like Months PY (QAR bn)] "
     f"RETURN IF ( {COMPARABLE} && NOT ( ISBLANK ( cur ) && ISBLANK ( py ) ), cur - py )", "+#,0.00;-#,0.00;0.00",
     "01 Value",
     "Change in value vs last year over like months, QAR billion."),

    ("Deals", f"SUM ( {SM}[Deal Count] )", "#,0", "02 Deals", "Registered sales (parcel rows)."),
    ("Deals PY", "CALCULATE ( [Deals], SAMEPERIODLASTYEAR ( 'Date'[Date] ) )", "#,0", "02 Deals",
     "Same period one year earlier."),
    ("Deals YoY %", yoy(f"CALCULATE ( [Deals], {LIKE} )", f"CALCULATE ( [Deals], {LIKE_PY} )"), PCT, "02 Deals",
     "Change in deals vs last year over like months only."),
    ("Average Deal Size (QAR m)", f"DIVIDE ( {VAL}, [Deals] ) / 1e6", "#,0.00", "02 Deals",
     "Value traded / deals, QAR million."),
    ("Average Deal Size YoY %", yoy(f"CALCULATE ( [Average Deal Size (QAR m)], {LIKE} )",
                                    f"CALCULATE ( [Average Deal Size (QAR m)], {LIKE_PY} )"), PCT, "02 Deals",
     "Change in average deal size vs last year over like months."),

    ("Average Price per m2 (QAR)", f"DIVIDE ( SUM ( {SM}[Analysis Value QAR] ), SUM ( {SM}[Analysis Area m2] ) )",
     "#,0", "03 Prices", "Total value / total area of the analysis sales. Moves with the mix of what sells; use the "
     "like-for-like index for price change."),
    ("Average Price per m2 YoY %", yoy(f"CALCULATE ( [Average Price per m2 (QAR)], {LIKE} )",
                                       f"CALCULATE ( [Average Price per m2 (QAR)], {LIKE_PY} )"), PCT, "03 Prices",
     "Change in average price per m² vs last year over like months."),
    ("Index", "IF ( HASONEVALUE ( 'Price Index'[Series] ), AVERAGE ( 'Price Index'[Index] ) )", "0.0", "03 Prices",
     "Like-for-like price index (Jul-Sep 2020 = 100). One series at a time."),
    ("Index Low", "IF ( HASONEVALUE ( 'Price Index'[Series] ), AVERAGE ( 'Price Index'[Index Low] ) )", "0.0",
     "03 Prices", "Lower end of the 95% range."),
    ("Index High", "IF ( HASONEVALUE ( 'Price Index'[Series] ), AVERAGE ( 'Price Index'[Index High] ) )", "0.0",
     "03 Prices", "Upper end of the 95% range."),
    ("Simple Median Index", "IF ( HASONEVALUE ( 'Price Index'[Series] ), AVERAGE ( 'Price Index'[Simple Median Index] ) )",
     "0.0", "03 Prices", "Simple median price per m² on the same base: moves with the mix."),
    ("Index Change vs Year Earlier %", "VAR cur = [Index] VAR ago = CALCULATE ( [Index], DATEADD ( 'Date'[Date], -1, YEAR ) ) "
     "RETURN IF ( NOT ISBLANK ( cur ) && NOT ISBLANK ( ago ), DIVIDE ( cur, ago ) - 1 )", PCT, "03 Prices",
     "Like-for-like index vs the same quarter a year earlier. One series at a time."),
    ("Index Quarter", "CALCULATE ( MAX ( 'Price Index'[Quarter Start] ), 'Price Index'[Quarter Complete] = TRUE () )",
     "yyyy-mm-dd", "03 Prices", "Last complete quarter in the selection."),
    ("Index Quarter Label", "VAR q = [Index Quarter] RETURN IF ( NOT ISBLANK ( q ), "
     "FORMAT ( q, \"yyyy\" ) & \" Q\" & ROUNDUP ( MONTH ( q ) / 3, 0 ) )", None, "03 Prices",
     "e.g. 2026 Q3."),
    ("Index Latest (All Property)", f"VAR q = [Index Quarter] RETURN {index_at('All property')}", "0.0", "03 Prices",
     "Like-for-like index, all property, last complete quarter of the selection."),
    ("Price Change YoY % (All Property)", index_yoy("All property"), PCT, "03 Prices",
     "Like-for-like price change, all property: last complete quarter vs a year earlier."),
    ("Price Change YoY % (Land)", index_yoy("Land"), PCT, "03 Prices", "Like-for-like price change, land."),
    ("Price Change YoY % (Single Homes)", index_yoy("Single homes"), PCT, "03 Prices",
     "Like-for-like price change, single homes."),
    ("Index Latest (Land)", f"VAR q = [Index Quarter] RETURN {index_at('Land')}", "0.0", "03 Prices",
     "Like-for-like index, land."),
    ("Index Latest (Single Homes)", f"VAR q = [Index Quarter] RETURN {index_at('Single homes')}", "0.0", "03 Prices",
     "Like-for-like index, single homes."),
    ("Simple Median Latest (All Property)", f"VAR q = [Index Quarter] RETURN {index_at('All property', 'Simple Median Index')}",
     "0.0", "03 Prices", "Simple median index, all property, same quarter."),
    ("Simple Median Change YoY %", "VAR q = [Index Quarter] VAR cur = "
     f"{index_at('All property', 'Simple Median Index')} VAR ago = "
     f"{index_at('All property', 'Simple Median Index', 'EDATE ( q, -12 )')} RETURN IF ( NOT ISBLANK ( cur ) && "
     "NOT ISBLANK ( ago ), DIVIDE ( cur, ago ) - 1 )", PCT, "03 Prices",
     "Simple median vs a year earlier: shows how far the mix of what sells moves the headline price."),
    ("Real Index Quarter", "VAR q = [Index Quarter] RETURN CALCULATE ( MAX ( 'Price Index'[Quarter Start] ), "
     "REMOVEFILTERS ( 'Date' ), NOT ISBLANK ( 'Price Index'[Real Index] ), 'Price Index'[Quarter Start] <= q )",
     "yyyy-mm-dd", "03 Prices", "Last quarter with inflation data up to the selection (CPI ends Dec 2025)."),
    ("Index After Inflation (Latest)", f"VAR q = [Real Index Quarter] RETURN {index_at('All property', 'Real Index')}",
     "0.0", "03 Prices", "Like-for-like index after general CPI inflation, all property."),
    ("Index Ref (All Property)", "VAR i = [Index Latest (All Property)] RETURN IF ( NOT ISBLANK ( i ), "
     "[Index Quarter Label] & \"  ·  index \" & FORMAT ( i, \"0.0\" ) )", None, "07 Labels",
     "Card line: latest complete quarter and index level."),
    ("Index Ref (Land)", "VAR i = [Index Latest (Land)] RETURN IF ( NOT ISBLANK ( i ), "
     "[Index Quarter Label] & \"  ·  index \" & FORMAT ( i, \"0.0\" ) )", None, "07 Labels",
     "Card line: latest complete quarter and land index level."),
    ("Index Ref (Single Homes)", "VAR i = [Index Latest (Single Homes)] RETURN IF ( NOT ISBLANK ( i ), "
     "[Index Quarter Label] & \"  ·  index \" & FORMAT ( i, \"0.0\" ) )", None, "07 Labels",
     "Card line: latest complete quarter and single-homes index level."),
    ("Simple Median Ref", "VAR i = [Simple Median Latest (All Property)] RETURN IF ( NOT ISBLANK ( i ), "
     "[Index Quarter Label] & \"  ·  index \" & FORMAT ( i, \"0.0\" ) )", None, "07 Labels",
     "Card line: latest complete quarter and simple-median index level."),
    ("Real Index Quarter Label", "VAR q = [Real Index Quarter] RETURN IF ( NOT ISBLANK ( q ), "
     "FORMAT ( q, \"yyyy\" ) & \" Q\" & ROUNDUP ( MONTH ( q ) / 3, 0 ) )", None, "03 Prices",
     "Quarter of the after-inflation index."),
    ("District Median Price per m2", "IF ( HASONEVALUE ( 'District Prices'[District] ), "
     "SUM ( 'District Prices'[Median Price m2] ) )", "#,0", "03 Prices", "Median QAR per m², last 36 months."),
    ("District (Arabic)", "SELECTEDVALUE ( 'District Prices'[District (Arabic)] )", None, "03 Prices",
     "Arabic name of the district."),
    ("Flat Median Price per m2", "IF ( HASONEVALUE ( 'Flats by District'[District] ), "
     "SUM ( 'Flats by District'[Median Price m2] ) )", "#,0", "03 Prices", "Median QAR per m² for flats."),
    ("Flat District (Arabic)", "SELECTEDVALUE ( 'Flats by District'[District (Arabic)] )", None, "03 Prices",
     "Arabic name of the district."),

    ("Share of Value by Type %", "DIVIDE ( [Value Traded (QAR bn)], CALCULATE ( [Value Traded (QAR bn)], "
     "ALLSELECTED ( Segment ) ) )", "0.0%", "04 Mix and Concentration", "Share of the selected value by type."),
    ("Land Share of Value %", "DIVIDE ( CALCULATE ( [Value Traded (QAR bn)], REMOVEFILTERS ( Segment ), "
     "Segment[Type Group] = \"Land\" ), CALCULATE ( [Value Traded (QAR bn)], REMOVEFILTERS ( Segment ) ) )",
     "0.0%", "04 Mix and Concentration", "Land as a share of all value traded in the selection."),
    ("Land Share of Value PY %", "CALCULATE ( [Land Share of Value %], SAMEPERIODLASTYEAR ( 'Date'[Date] ) )",
     "0.0%", "04 Mix and Concentration", "Land share a year earlier."),
    ("Top 2 Municipalities Share %", "VAR t = TOPN ( 2, ALL ( Municipality[Municipality] ), [Value Traded (QAR bn)], DESC ) "
     "RETURN DIVIDE ( CALCULATE ( [Value Traded (QAR bn)], REMOVEFILTERS ( Municipality ), t ), "
     "CALCULATE ( [Value Traded (QAR bn)], REMOVEFILTERS ( Municipality ) ) )", "0.0%", "04 Mix and Concentration",
     "Share of value in the two municipalities with the most value."),
    ("Top 2 Municipalities", "VAR t = TOPN ( 2, ALL ( Municipality[Municipality] ), [Value Traded (QAR bn)], DESC ) "
     "RETURN CONCATENATEX ( t, Municipality[Municipality], \" + \", [Value Traded (QAR bn)], DESC )", None,
     "04 Mix and Concentration", "Names of the two municipalities with the most value."),
    ("District Value 36m (QAR bn)", "DIVIDE ( SUM ( 'District Activity'[Value QAR] ), 1e9 )", "#,0.00",
     "04 Mix and Concentration", "Value traded in the last 36 months, QAR billion."),
    ("Top 10 Districts Share %", "DIVIDE ( CALCULATE ( SUM ( 'District Activity'[Value QAR] ), "
     "'District Activity'[Top 10] = TRUE () ), SUM ( 'District Activity'[Value QAR] ) )", "0.0%",
     "04 Mix and Concentration", "Share of the last 36 months' value in the 10 districts with the most value."),
    ("District Activity (Arabic)", "SELECTEDVALUE ( 'District Activity'[District (Arabic)] )", None,
     "04 Mix and Concentration", "Arabic name of the district."),

    ("Gross Rental Yield %", "IF ( HASONEVALUE ( 'Rental Yield'[Area] ) && HASONEVALUE ( 'Rental Yield'[Home] ), "
     "SUM ( 'Rental Yield'[Gross Yield] ) )", "0.0%", "05 Rents and Yield",
     "Annual asking rent / asking price (per m² medians), Property Finder 17 Dec 2026. Before costs."),
    ("Gross Yield Flats (All Qatar)", "CALCULATE ( SUM ( 'Rental Yield'[Gross Yield] ), 'Rental Yield'[Area] = "
     "\"All Qatar\", 'Rental Yield'[Home] = \"Flat\" )", "0.0%", "05 Rents and Yield", "Gross yield, all flats."),
    ("Gross Yield Villas (All Qatar)", "CALCULATE ( SUM ( 'Rental Yield'[Gross Yield] ), 'Rental Yield'[Area] = "
     "\"All Qatar\", 'Rental Yield'[Home] = \"Villa\" )", "0.0%", "05 Rents and Yield", "Gross yield, all villas."),
    ("Yield Listings", "SUM ( 'Rental Yield'[Rent Listings] ) + SUM ( 'Rental Yield'[Sale Listings] )", "#,0",
     "05 Rents and Yield", "Listings behind the yield."),
    ("Yield Rent Listings", "SUM ( 'Rental Yield'[Rent Listings] )", "#,0", "05 Rents and Yield",
     "Listings for rent behind the yield."),
    ("Yield Sale Listings", "SUM ( 'Rental Yield'[Sale Listings] )", "#,0", "05 Rents and Yield",
     "Ready homes for sale behind the yield."),
    ("Rent Listings (All Qatar)", "CALCULATE ( [Yield Rent Listings], 'Rental Yield'[Area] = \"All Qatar\" )", "#,0",
     "05 Rents and Yield", "Flats and villas listed for rent, all Qatar (17 Dec 2026)."),
    ("Ready Sale Listings (All Qatar)", "CALCULATE ( [Yield Sale Listings], 'Rental Yield'[Area] = \"All Qatar\" )", "#,0",
     "05 Rents and Yield", "Ready flats and villas listed for sale, all Qatar (17 Dec 2026)."),
    ("Yield Area (Arabic)", "SELECTEDVALUE ( 'Rental Yield'[Area (Arabic)] )", None, "05 Rents and Yield",
     "Arabic name of the area."),
    ("Median Rent (QAR per month)", "IF ( HASONEVALUE ( Rents[Area] ) && HASONEVALUE ( Rents[Bedrooms] ) "
     "&& HASONEVALUE ( Rents[Home] ), SUM ( Rents[Median Rent QAR] ) )", "#,0", "05 Rents and Yield",
     "Median advertised monthly rent, Property Finder, 17 Dec 2026."),
    ("Median Rent Display", "VAR x = [Median Rent (QAR per month)] RETURN IF ( ISBLANK ( x ), \"–\", "
     "FORMAT ( x, \"#,0\" ) )", None, "07 Labels", "Rent for the table; a dash where fewer than 20 listings."),
    ("Rent Listings", "SUM ( Rents[Listing Count] )", "#,0", "05 Rents and Yield", "Listings behind the median."),
    ("Area (Arabic)", "SELECTEDVALUE ( Rents[Area (Arabic)] )", None, "05 Rents and Yield", "Arabic name of the area."),

    ("Sale Checker Median Error %", acc("Sale price"), "0.0%", "06 Data Trust",
     "Sale-price checker: half of its estimates on 2026 sales it never saw were closer than this."),
    ("Rent Checker Median Error %", acc("Monthly rent"), "0.0%", "06 Data Trust",
     "Rent checker: half of its estimates on unseen buildings were closer than this."),
    ("Sale Simple Median Error %", acc("Sale price", "Simple median"), "0.0%", "06 Data Trust",
     "The same test for a simple district median, for comparison."),
    ("Rent Simple Median Error %", acc("Monthly rent", "Simple median"), "0.0%", "06 Data Trust",
     "The same test for a simple median rent, for comparison."),
    ("Median Error %", "DIVIDE ( AVERAGE ( 'Model Accuracy'[Median Error %] ), 100 )", "0.0%", "06 Data Trust",
     "Median error of the method in context."),
    ("Deals Coverage 2024 %", "DIVIDE ( CALCULATE ( MAX ( Coverage[Deals Coverage %] ), Coverage[Period] = \"2024\" ), 100 )",
     "0.0%", "06 Data Trust", "Deals in this data as a share of the announced 2024 total."),

    ("Like Months Label", f"IF ( {ONE_YEAR}, VAR t = MAX ( 'Date'[Like Months Text] ) RETURN IF ( t <> \"\", t ) )",
     None, "07 Labels", "Which months the year-on-year figures compare, e.g. 'like months Feb, Apr–Sep'."),
    ("Report Period Label", "VAR last = MAX ( 'Refresh Info'[Last Sale Date] ) VAR y = IF ( " + ONE_YEAR +
     ", FORMAT ( MAX ( 'Date'[Year] ), \"0\" ), FORMAT ( MIN ( 'Date'[Year] ), \"0\" ) & \"–\" & "
     "FORMAT ( MAX ( 'Date'[Year] ), \"0\" ) ) VAR lm = [Like Months Label] RETURN \"Year \" & y & "
     "IF ( NOT ISBLANK ( lm ), \"  ·  \" & IF ( LEFT ( lm, 4 ) = \"like\", \"vs last year on \" ) & lm ) & "
     "\"  ·  registered sales to \" & "
     "FORMAT ( last, \"d mmm yyyy\" )", None, "07 Labels", "Header line: selected year, compared months, data date."),
]

RELATIONSHIPS = [
    ("Sales Monthly", "Month Start", "Date", "Date"),
    ("Sales Monthly", "Segment Key", "Segment", "Segment Key"),
    ("Sales Monthly", "Municipality", "Municipality", "Municipality"),
    ("Price Index", "Quarter Start", "Date", "Date"),
    ("District Prices", "Segment Key", "Segment", "Segment Key"),
    ("District Prices", "Municipality", "Municipality", "Municipality"),
    ("District Activity", "Municipality", "Municipality", "Municipality"),
]

M_TYPE = {"string": "type text", "int64": "Int64.Type", "double": "type number", "dateTime": "type date",
          "boolean": "type logical"}


def table_tmdl(name: str, spec: tuple) -> str:
    file, desc, textra, cols = spec
    lines = [f"/// {desc}", f"table {q(name)}", f"\tlineageTag: {gid('table', name)}"]
    lines += [f"\t{e}" for e in textra] + [""]
    for col, dtype, fmt, cdesc, extra in cols:
        lines += [f"\t/// {cdesc}", f"\tcolumn {q(col)}", f"\t\tdataType: {dtype}"]
        lines += [f"\t\t{e}" for e in extra]
        if fmt:
            lines.append(f"\t\tformatString: {fmt}")
        lines += [f"\t\tlineageTag: {gid('column', name, col)}", "\t\tsummarizeBy: none",
                  f"\t\tsourceColumn: {col}", "", "\t\tannotation SummarizationSetBy = Automatic", ""]
    types = ", ".join(f'{{"{c}", {M_TYPE[t]}}}' for c, t, *_ in cols)
    lines += [f"\tpartition {q(name)} = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
              f'\t\t\t\t    Source = Csv.Document(File.Contents(DataFolder & "{file}"), '
              '[Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
              "\t\t\t\t    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
              f'\t\t\t\t    Typed = Table.TransformColumnTypes(Promoted, {{{types}}}, "en-US")',
              "\t\t\t\tin", "\t\t\t\t    Typed", "", "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(lines)


def measures_tmdl() -> str:
    lines = ["/// Home table for all report measures. Contains no data.", "table _Measures",
             f"\tlineageTag: {gid('table', '_Measures')}", ""]
    for name, expr, fmt, folder, desc in MEASURES:
        lines += [f"\t/// {desc}", f"\tmeasure {q(name)} = {expr}"]
        if fmt:
            lines.append(f"\t\tformatString: {fmt}")
        lines += [f"\t\tdisplayFolder: {folder}", f"\t\tlineageTag: {gid('measure', name)}", ""]
    lines += ["\tpartition _Measures = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
              '\t\t\t\t    Source = #table(type table [Placeholder = text], {})', "\t\t\t\tin", "\t\t\t\t    Source",
              "", "\tcolumn Placeholder", "\t\tdataType: string", "\t\tisHidden",
              f"\t\tlineageTag: {gid('column', '_Measures', 'Placeholder')}", "\t\tsummarizeBy: none",
              "\t\tsourceColumn: Placeholder", "", "\t\tannotation SummarizationSetBy = Automatic", "",
              "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(lines)


def build_model() -> None:
    sm = PBI / f"{NAME}.SemanticModel"
    if sm.exists():
        shutil.rmtree(sm)
    (sm / "definition" / "tables").mkdir(parents=True)
    (sm / "definition" / "cultures").mkdir(parents=True)
    (sm / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": gid("semanticmodel")}}, indent=2), encoding="utf-8")
    (sm / "definition.pbism").write_text(json.dumps({"version": "4.2", "settings": {}}, indent=2), encoding="utf-8")
    d = sm / "definition"
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1606\n\n", encoding="utf-8")
    names = list(TABLES_SPEC) + ["_Measures"]
    model = ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
             "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects", "\t\treturnErrorValuesAsNull",
             "", "annotation __PBI_TimeIntelligenceEnabled = 0", "",
             f"annotation PBI_QueryOrder = {json.dumps(['DataFolder'] + names)}", "",
             'annotation PBI_ProTooling = ["DevMode"]', ""]
    model += [f"ref table {q(n)}" for n in names] + ["", "ref cultureInfo en-US", ""]
    (d / "model.tmdl").write_text("\n".join(model), encoding="utf-8")
    folder = str(DATA).replace("/", "\\") + "\\"
    (d / "expressions.tmdl").write_text(
        "/// Folder with the CSV files (powerbi/data in the project). Change it if the project moves.\n"
        f'expression DataFolder = "{folder}" meta [IsParameterQuery = true, Type = "Text", '
        "IsParameterQueryRequired = true]\n"
        f"\tlineageTag: {gid('expression', 'DataFolder')}\n\n\tannotation PBI_ResultType = Text\n\n",
        encoding="utf-8")
    rel = []
    for ft, fc, tt, tc in RELATIONSHIPS:
        rel += [f"relationship {gid('rel', ft, fc, tt)}", f"\tfromColumn: {q(ft)}.{q(fc)}",
                f"\ttoColumn: {q(tt)}.{q(tc)}", ""]
    (d / "relationships.tmdl").write_text("\n".join(rel), encoding="utf-8")
    for n, spec in TABLES_SPEC.items():
        (d / "tables" / f"{n}.tmdl").write_text(table_tmdl(n, spec), encoding="utf-8")
    (d / "tables" / "_Measures.tmdl").write_text(measures_tmdl(), encoding="utf-8")
    (d / "cultures" / "en-US.tmdl").write_text("cultureInfo en-US\n\n", encoding="utf-8")


# ================================================================ report (PBIR)
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
VC = f"{SCHEMA}/visualContainer/2.4.0/schema.json"
NAVY, AMBER, SKY, GREY = "#1F3A5F", "#E09F3E", "#5B8DB8", "#B8C1CC"
INK, INK2, LINE, BG = "#1A1F2B", "#5B6473", "#E3E6EA", "#F4F5F7"
GOOD, BAD = "#1E7B4A", "#C0392B"
PALETTE = [NAVY, AMBER, SKY, GREY, "#8A94A3", "#9FB3C8", "#6B4E71", "#3D7A78"]
DEFAULT_YEAR = 2026
PAGE_AR = {"overview": "الملخص التنفيذي", "prices": "تحليل الأسعار", "money": "توزيع حجم التداول",
           "rents": "الإيجارات والعائد الإيجاري", "method": "البيانات والمنهجية"}
CHART_AR = {
    ("overview", "monthly"): "حجم التداول الشهري مقارنةً بالعام السابق (مليار ريال)",
    ("overview", "muni"): "حجم التداول حسب البلدية (مليار ريال)",
    ("overview", "index"): "مؤشر الأسعار المعدّل حسب نوع العقار (الربع الثالث 2020 = 100)",
    # Prices subtitles: final wording, keep as is.
    ("prices", "d_0"): "الأراضي: السعر الوسيط للمتر المربع",
    ("prices", "d_1"): "المساكن: السعر الوسيط للمتر المربع",
    ("prices", "flats"): "الشقق: السعر الوسيط للمتر المربع",
    ("money", "bridge"): "التغير في حجم التداول عن العام السابق حسب البلدية (الأشهر المماثلة)",
    ("money", "districts"): "أعلى 10 مناطق من حيث حجم التداول (آخر 36 شهراً)",
    ("rents", "yield"): "العائد الإيجاري الإجمالي حسب المنطقة",
    ("rents", "rents"): "الشقق: الإيجار الشهري الوسيط حسب عدد الغرف (ريال قطري)",
    ("rents", "rents_villa"): "الفيلات: الإيجار الشهري الوسيط حسب عدد الغرف (ريال قطري)",
    ("method", "index_med"): "مؤشر الأسعار المعدّل مقارنةً بالسعر الوسيط (الربع الثالث 2020 = 100)",
    ("method", "accuracy"): "هامش الخطأ في التقديرات على بيانات الاختبار (الأقل أفضل)",
    ("method", "coverage"): "اكتمال البيانات مقارنةً بالإجماليات المعلنة",
    ("method", "yearly"): "حجم التداول السنوي حسب نوع العقار (2020: يوليو–ديسمبر)",
}


RLM = "\u200f"


def rtl(s: str) -> str:
    """Arabic line in a left-to-right box: right-to-left marks keep brackets and numbers in order."""
    return f"{RLM}{s}{RLM}"


def lit(v) -> dict:
    if isinstance(v, bool):
        return {"expr": {"Literal": {"Value": "true" if v else "false"}}}
    if isinstance(v, int):
        return {"expr": {"Literal": {"Value": f"{v}L"}}}
    if isinstance(v, float):
        return {"expr": {"Literal": {"Value": f"{v}D"}}}
    return {"expr": {"Literal": {"Value": f"'{v}'"}}}


def num(v) -> dict:
    return {"expr": {"Literal": {"Value": f"{v}D"}}}


def color(c: str) -> dict:
    return {"solid": {"color": lit(c)}}


def col(entity: str, prop: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}


def mea(prop: str) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": "_Measures"}}, "Property": prop}}


def proj(field: dict, name: str | None = None, active: bool = False) -> dict:
    kind = "Column" if "Column" in field else "Measure"
    ent, prop = field[kind]["Expression"]["SourceRef"]["Entity"], field[kind]["Property"]
    p = {"field": field, "queryRef": f"{ent}.{prop}", "nativeQueryRef": prop}
    if name:
        p["displayName"] = name
    if active:
        p["active"] = True
    return p


def vco(title: str | None, alt: str, plain: bool = False) -> dict:
    o = {"title": [{"properties": {"show": lit(bool(title)), **({"text": lit(title)} if title else {})}}],
         "general": [{"properties": {"altText": lit(alt)}}], "subTitle": [{"properties": {"show": lit(False)}}]}
    if plain:
        for k in ["background", "border", "dropShadow", "visualHeader"]:
            o[k] = [{"properties": {"show": lit(False)}}]
        o["padding"] = [{"properties": {"top": num(0), "bottom": num(0), "left": num(0), "right": num(0)}}]
    else:
        o["padding"] = [{"properties": {"top": num(8), "bottom": num(6), "left": num(12), "right": num(12)}}]
    return o


def in_filter(entity: str, prop: str, values: list, name: str) -> dict:
    vals = [[{"Literal": {"Value": f"{v}L" if isinstance(v, int) else f"'{v}'"}}] for v in values]
    return {"name": name, "field": col(entity, prop), "type": "Categorical", "filter": {
        "Version": 2, "From": [{"Name": "t", "Entity": entity, "Type": 0}],
        "Where": [{"Condition": {"In": {"Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "t"}},
                                                                     "Property": prop}}], "Values": vals}}}]}}


def year_filter(year: int) -> dict:
    return {"Version": 2, "From": [{"Name": "d", "Entity": "Date", "Type": 0}],
            "Where": [{"Condition": {"In": {"Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "d"}},
                                                                         "Property": "Year"}}],
                                            "Values": [[{"Literal": {"Value": f"{year}L"}}]]}}}]}


def axes(value_axis: bool = True, legend: bool = True, units: int = 1, cat_font: int = 9,
         categorical: bool = False) -> dict:
    o = {"categoryAxis": [{"properties": {"fontSize": num(cat_font), "labelColor": color(INK2), "showAxisTitle": lit(False),
                                          "preferredCategoryWidth": num(10), "innerPadding": lit(10 if cat_font < 9 else 15)}}],
         "valueAxis": [{"properties": {"show": lit(value_axis), "fontSize": num(9), "labelColor": color(INK2),
                                       "showAxisTitle": lit(False), "gridlineColor": color(LINE),
                                       "labelDisplayUnits": num(units)}}],
         "legend": [{"properties": {"show": lit(legend), "position": lit("Top"), "fontSize": num(9),
                                    "labelColor": color(INK2)}}]}
    if categorical:
        o["categoryAxis"][0]["properties"]["axisType"] = lit("Categorical")
    return o


def labels(show: bool = True, inside: bool = False) -> dict:
    p = {"show": lit(show), "fontSize": num(9), "color": color(INK), "labelDisplayUnits": num(1),
         "enableBackground": lit(True), "backgroundColor": color("#FFFFFF"), "backgroundTransparency": num(0)}
    if inside:
        p["labelPosition"] = lit("InsideEnd")
    return {"labels": [{"properties": p}]}


def fills(pairs: list[tuple[str, str]]) -> dict:
    return {"dataPoint": [{"properties": {"fill": color(c)}, "selector": {"metadata": f"_Measures.{m}"}}
                          for m, c in pairs]}


# the base theme gives every new card a tile with its own grey border and 14-16 px inner padding
_TILE = {
    "outline": {"show": lit(False)},
    "borderCustom": {"show": lit(False)},
    "fillCustom": {"show": lit(False)},
    "padding": {"paddingIndividual": lit(True), "topMargin": num(0), "bottomMargin": num(0),
                "leftMargin": num(0), "rightMargin": num(0)},
    "layout": {"backgroundShow": lit(False)},
}
TILE_OFF = {k: [{"properties": v}, {"properties": v, "selector": {"id": "default"}}] for k, v in _TILE.items()}


class Page:
    def __init__(self, key: str, title: str):
        self.key, self.name, self.title, self.visuals, self.z = key, hid("page", key), title, [], 1000
        self.slicers: dict[str, str] = {}
        self.no_year: list[str] = []

    def add(self, key: str, vtype: str, pos: tuple, query: dict | None = None, objects: dict | None = None,
            title: str | None = None, alt: str = "", filters: list | None = None, plain: bool = False,
            sort: dict | list | None = None, extra_vco: dict | None = None, sync: str | None = None) -> str:
        self.z += 1
        x, y, w, h = pos
        v = {"visualType": vtype}
        if query:
            v["query"] = {"queryState": query}
            if sort:
                v["query"]["sortDefinition"] = {"sort": sort if isinstance(sort, list) else [sort]}
        if objects:
            v["objects"] = objects
        v["visualContainerObjects"] = {**vco(title, alt or title or vtype, plain), **(extra_vco or {})}
        ar = CHART_AR.get((self.key, key))
        if ar:
            v["visualContainerObjects"]["subTitle"] = [{"properties": {
                "show": lit(True), "text": lit(rtl(ar)), "fontColor": color(INK2), "fontSize": num(9)}}]
        v["drillFilterOtherVisuals"] = True
        name = hid("visual", self.name, key)
        body = {"$schema": VC, "name": name,
                "position": {"x": x, "y": y, "z": self.z, "height": h, "width": w, "tabOrder": self.z}, "visual": v}
        if filters:
            body["filterConfig"] = {"filters": filters}
        if sync:
            body["visual"]["syncGroup"] = {"groupName": sync, "fieldChanges": True, "filterChanges": True}
        self.visuals.append(body)
        return name

    # ---------------------------------------------------------- building blocks
    def header(self, title: str, period_measure: str | None, period_text: str | None = None) -> None:
        self.add("band", "shape", (0, 0, 1280, 64), objects={
            "shape": [{"properties": {"tileShape": lit("rectangle")}}],
            "fill": [{"properties": {"show": lit(True), "fillColor": color(NAVY), "transparency": num(0)}}],
            "outline": [{"properties": {"show": lit(False)}}]}, alt="Header", plain=True)
        self.text("title", (24, 2, 420, 40), [(title, 19, "#FFFFFF", True)])
        self.add("title_ar", "textbox", (380, 8, 260, 32), objects={"general": [{"properties": {"paragraphs": [
            {"textRuns": [{"value": PAGE_AR[self.key], "textStyle": {"fontFamily": "Segoe UI Semibold", "fontSize": "15pt",
                                                                     "color": "#DCE3EC"}}],
             "horizontalTextAlignment": "right"}]}}]}, alt=PAGE_AR[self.key], plain=True)
        if period_measure:
            self.add("period", "cardVisual", (24, 40, 600, 20), {"Data": {"projections": [proj(mea(period_measure))]}},
                     objects={"value": [{"properties": {"fontSize": num(10), "fontColor": color("#DCE3EC"),
                                                        "fontFamily": lit("Segoe UI"), "horizontalAlignment": lit("left")},
                                         "selector": {"metadata": f"_Measures.{period_measure}"}}],
                              "label": [{"properties": {"show": lit(False)}, "selector": {"metadata": f"_Measures.{period_measure}"}}],
                              **TILE_OFF},
                     alt="Report period", plain=True)
        else:
            self.text("period", (24, 38, 640, 22), [(period_text or "", 10, "#DCE3EC", False)])
        nav = {"fill": [{"properties": {"show": lit(True)}},
                        {"properties": {"fillColor": color("#FFFFFF"), "transparency": num(100)}, "selector": {"id": "default"}},
                        {"properties": {"fillColor": color("#FFFFFF"), "transparency": num(85)}, "selector": {"id": "hover"}},
                        {"properties": {"fillColor": color("#FFFFFF"), "transparency": num(0)}, "selector": {"id": "selected"}}],
               "text": [{"properties": {"show": lit(True)}},
                        {"properties": {"fontColor": color("#FFFFFF"), "fontSize": num(9), "fontFamily": lit("Segoe UI Semibold"),
                                        "leftMargin": lit(2), "rightMargin": lit(2)}, "selector": {"id": "default"}},
                        {"properties": {"fontColor": color(NAVY), "fontSize": num(9), "fontFamily": lit("Segoe UI Semibold"),
                                        "leftMargin": lit(2), "rightMargin": lit(2)}, "selector": {"id": "selected"}}],
               "outline": [{"properties": {"show": lit(True)}},
                           {"properties": {"lineColor": color("#FFFFFF"), "transparency": num(60), "weight": lit(1)},
                            "selector": {"id": "default"}}],
               "shape": [{"properties": {"tileShape": lit("rectangleRounded"), "rectangleRoundedCurve": lit(6)}}],
               "layout": [{"properties": {"orientation": lit(0), "cellPadding": lit(8)}}],
               "pages": [{"properties": {"showHiddenPages": lit(False), "showTooltipPages": lit(False)}}]}
        self.add("nav", "pageNavigator", (656, 16, 600, 32), objects=nav, alt="Page navigation", plain=True)

    def text(self, key: str, pos: tuple, runs: list[tuple[str, int, str, bool]]) -> None:
        paras = [{"textRuns": [{"value": t, "textStyle": {"fontFamily": "Segoe UI Semibold" if b else "Segoe UI",
                                                          "fontSize": f"{s}pt", "color": c}}]} for t, s, c, b in runs]
        self.add(key, "textbox", pos, objects={"general": [{"properties": {"paragraphs": paras}}]},
                 alt=runs[0][0], plain=True)

    def slicer_row(self) -> None:
        def sl(key, pos, entity, prop, title, single=False, default=None, only=None):
            sel = {"singleSelect": lit(single), "strictSingleSelect": lit(single), "selectAllCheckboxEnabled": lit(not single)}
            gen = {"filter": {"filter": year_filter(default)}} if default else {}
            name = self.add(key, "slicer", pos, {"Values": {"projections": [proj(col(entity, prop), active=True)]}},
                            objects={"data": [{"properties": {"mode": lit("Dropdown")}}],
                                     "selection": [{"properties": sel}],
                                     "header": [{"properties": {"show": lit(True), "text": lit(title),
                                                                "fontColor": color(INK2), "textSize": num(9)}}],
                                     "items": [{"properties": {"fontColor": color(INK), "textSize": num(10)}}],
                                     "general": [{"properties": gen}]},
                            alt=f"{title} slicer", plain=True, sync=title.split(" · ")[0],
                            filters=[in_filter(entity, prop, only, hid("f", self.name, key))] if only else None)
            self.slicers[key] = name
        sl("s_year", (24, 72, 160, 48), "Date", "Year", "Year · السنة", single=True, default=DEFAULT_YEAR)
        sl("s_muni", (200, 72, 240, 48), "Municipality", "Municipality", "Municipality · البلدية")
        sl("s_type", (456, 72, 240, 48), "Segment", "Segment", "Property type · نوع العقار")
        bm = hid("bookmark", self.name)
        self.add("reset", "actionButton", (1136, 80, 120, 32), objects={
            "icon": [{"properties": {"show": lit(True)}},
                     {"properties": {"shapeType": lit("reset"), "lineColor": color(NAVY), "lineWeight": lit(2),
                                     "iconSize": num(14), "horizontalAlignment": lit("left"),
                                     "verticalAlignment": lit("middle"), "leftMargin": num(34),
                                     "topMargin": num(0), "bottomMargin": num(0)},
                      "selector": {"id": "default"}}],
            "fill": [{"properties": {"show": lit(True)}},
                     {"properties": {"fillColor": color("#FFFFFF"), "transparency": num(0)}, "selector": {"id": "default"}}],
            "outline": [{"properties": {"show": lit(True)}},
                        {"properties": {"lineColor": color(NAVY), "weight": lit(1), "transparency": num(0)},
                         "selector": {"id": "default"}}],
            "shape": [{"properties": {"tileShape": lit("rectangleRounded"), "rectangleRoundedCurve": lit(6)}}],
            "text": [{"properties": {"show": lit(True)}},
                     {"properties": {"text": lit("Reset"), "fontColor": color(NAVY), "fontSize": num(10),
                                     "fontFamily": lit("Segoe UI Semibold"), "horizontalAlignment": lit("left"),
                                     "verticalAlignment": lit("middle"), "leftMargin": num(54), "rightMargin": num(0),
                                     "topMargin": num(0), "bottomMargin": num(0)}, "selector": {"id": "default"}}]},
            alt="Reset filters", plain=True,
            extra_vco={"visualLink": [{"properties": {"show": lit(True), "type": lit("Bookmark"), "bookmark": lit(bm)}}]})
        self.bookmark = bm

    def kpi(self, key: str, pos: tuple, measure: str, label: str, refs: list[tuple[str, str, bool]] = ()) -> None:
        sel = {"metadata": f"_Measures.{measure}"}
        en, _, ar = label.partition(" · ")
        o = {"value": [{"properties": {"fontSize": num(24), "fontColor": color(INK), "fontFamily": lit("Arial"), "bold": lit(True),
                                       "showBlankAs": lit("–"), "horizontalAlignment": lit("left"),
                                       "labelDisplayUnits": num(1)}, "selector": sel}],
             "label": [{"properties": {"show": lit(False)}, "selector": sel}],
             "divider": [{"properties": {"show": lit(False)}, "selector": sel}],
             **TILE_OFF}
        if refs:
            o["referenceLabel"], o["referenceLabelTitle"], o["referenceLabelValue"] = [], [], []
            for i, (m, t, signed) in enumerate(refs):
                rs = {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": f"_Measures.{measure}",
                      "id": f"ref{i}", "order": i}
                o["referenceLabel"].append({"properties": {"value": {"expr": mea(m)}}, "selector": rs})
                o["referenceLabelTitle"].append({"properties": {
                    "show": lit(bool(t)), "titleContentType": lit("custom"), "titleText": lit(t or " "),
                    "titleFontSize": num(8), "titleFontColor": color(INK2)},
                    "selector": {"metadata": f"_Measures.{measure}", "id": f"ref{i}"}})
                vfont = color(INK2)
                if signed:
                    cond = lambda kind, c: {"Condition": {"Comparison": {"ComparisonKind": kind, "Left": mea(m),
                                                                          "Right": {"Literal": {"Value": "0D"}}}},
                                            "Value": {"Literal": {"Value": f"'{c}'"}}}
                    vfont = {"solid": {"color": {"expr": {"Conditional": {"Cases": [cond(2, GOOD), cond(3, BAD)]}}}}}
                o["referenceLabelValue"].append({"properties": {
                    "show": lit(True), "valueFontSize": num(9), "showBlankAs": lit("–"), "valueBold": lit(signed),
                    "valueFontColor": vfont}, "selector": rs})
            o["referenceLabelLayout"] = [{"properties": {"arrangement": lit("rows"), "style": lit("sentence")},
                                          "selector": {"metadata": f"_Measures.{measure}"}}]
        self.add(key, "cardVisual", pos, {"Data": {"projections": [proj(mea(measure), en)]}}, objects=o, alt=label,
                 title=en,
                 extra_vco={"padding": [{"properties": {"top": num(6), "bottom": num(2), "left": num(12),
                                                        "right": num(8)}}],
                            "title": [{"properties": {"show": lit(True), "text": lit(en), "fontSize": num(10),
                                                      "fontColor": color(INK2), "fontFamily": lit("Segoe UI Semibold")}}],
                            "subTitle": [{"properties": {"show": lit(bool(ar)), "text": lit(rtl(ar) if ar else " "), "fontSize": num(9),
                                                         "fontColor": color(INK2)}}]})


def kpi_row(p: Page, y: int, specs: list, h: int = 116) -> None:
    n, gap = len(specs), 24
    w = (1232 - gap * (n - 1)) // n
    for i, (m, label, refs) in enumerate(specs):
        p.kpi(f"k{i}", (24 + i * (w + gap), y, w, h), m, label, refs)


VS_PY = [("Value YoY %", "vs last year", True)]
TREND_SORT = {"field": col("Date", "Quarter Start"), "direction": "Ascending"}


def build_pages(facts: dict) -> list[Page]:
    pages = []

    def type_colours(table: str, column: str, pairs) -> dict:
        return {"dataPoint": [{"properties": {"fill": color(c)}, "selector": {"data": [{"scopeId": {"Comparison": {
            "ComparisonKind": 0, "Left": col(table, column), "Right": {"Literal": {"Value": f"'{g}'"}}}}}]}}
            for g, c in pairs]}

    def district_bar(key, pos, table, measure, arabic, title, filters=None):
        return p.add(key, "clusteredBarChart", pos, {
            "Category": {"projections": [proj(col(table, "District"), active=True)]},
            "Y": {"projections": [proj(mea(measure), "Median QAR per m²")]},
            "Tooltips": {"projections": [proj(mea(arabic), "Arabic")]}},
            objects={**axes(value_axis=False, legend=False, cat_font=9), **fills([(measure, NAVY)]), **labels()},
            title=title, filters=filters or [], sort={"field": mea(measure), "direction": "Descending"})

    # ------------------------------------------------------------ 1 Executive overview
    p = Page("overview", "Overview")
    p.header("Executive Overview", "Report Period Label")
    p.slicer_row()
    kpi_row(p, 124, [
        ("Value Traded (QAR bn)", "Value traded, QAR bn · حجم التداول (مليار ريال)", VS_PY),
        ("Deals", "Deals · عدد الصفقات", [("Deals YoY %", "vs last year", True)]),
        ("Price Change YoY % (All Property)", "Price change, like for like · التغير السنوي في مؤشر الأسعار", [("Index Ref (All Property)", "", False)]),
        ("Gross Yield Flats (All Qatar)", "Gross rental yield, flats · العائد الإيجاري الإجمالي للشقق", [("Gross Yield Villas (All Qatar)", "villas", False)]),
    ])
    p.add("monthly", "clusteredColumnChart", (24, 256, 800, 216), {
        "Category": {"projections": [proj(col("Date", "Month"), active=True)]},
        "Y": {"projections": [proj(mea("Value Traded (QAR bn)"), "This year"),
                              proj(mea("Value Traded PY (QAR bn)"), "Last year")]},
        "Tooltips": {"projections": [proj(mea("Value YoY %"), "vs last year (like month)")]}},
        objects={**axes(), **fills([("Value Traded (QAR bn)", NAVY), ("Value Traded PY (QAR bn)", GREY)]),
                 **labels(False)},
        title="Value per month vs last year, QAR bn",
        sort={"field": col("Date", "Month"), "direction": "Ascending"})
    trend = p.add("index", "lineChart", (24, 488, 800, 220), {
        "Category": {"projections": [proj(col("Date", "Quarter Start"), "Quarter", active=True)]},
        "Series": {"projections": [proj(col("Price Index", "Series"))]},
        "Y": {"projections": [proj(mea("Index"), "Like-for-like index")]},
        "Tooltips": {"projections": [proj(col("Date", "Year Quarter"), "Quarter"),
                                     proj(mea("Index Change vs Year Earlier %"), "vs a year earlier")]}},
        objects={**axes(), "lineStyles": [{"properties": {"strokeWidth": lit(2)}}],
                 **type_colours("Price Index", "Series", [("All property", NAVY), ("Land", AMBER), ("Single homes", SKY)])},
        title="Like-for-like price index by type (Jul–Sep 2020 = 100)", sort=TREND_SORT)
    p.add("muni", "clusteredBarChart", (848, 256, 408, 452), {
        "Category": {"projections": [proj(col("Municipality", "Municipality"), active=True)]},
        "Y": {"projections": [proj(mea("Value Traded (QAR bn)"), "Value (QAR bn)")]},
        "Tooltips": {"projections": [proj(col("Municipality", "Municipality (Arabic)"), "Arabic"),
                                     proj(mea("Value YoY %"), "vs last year"), proj(mea("Deals"), "Deals"),
                                     proj(mea("Average Deal Size (QAR m)"), "Average deal, QAR m")]}},
        objects={**axes(value_axis=False, legend=False, cat_font=9), **fills([("Value Traded (QAR bn)", NAVY)]), **labels()},
        title="Value by municipality, QAR bn",
        sort={"field": mea("Value Traded (QAR bn)"), "direction": "Descending"})
    p.no_year = [trend]
    pages.append(p)

    # ------------------------------------------------------------ 2 Prices
    p = Page("prices", "Prices")
    p.header("Prices", "Report Period Label")
    p.slicer_row()
    kpi_row(p, 124, [
        ("Price Change YoY % (All Property)", "All property: price change · التغير السنوي في أسعار جميع العقارات", [("Index Ref (All Property)", "", False)]),
        ("Price Change YoY % (Land)", "Land: price change · التغير السنوي في أسعار الأراضي", [("Index Ref (Land)", "", False)]),
        ("Price Change YoY % (Single Homes)", "Single homes: price change · التغير السنوي في أسعار المساكن", [("Index Ref (Single Homes)", "", False)]),
    ])
    for i, (seg, label) in enumerate([("Land", "Land: QAR per m², 10 busiest districts (36 months)"),
                                      ("Single homes", "Single homes: QAR per m², 10 busiest districts")]):
        district_bar(f"d_{i}", (24 + i * 416, 256, 400, 452), "District Prices", "District Median Price per m2",
                     "District (Arabic)", label, [in_filter("Segment", "Segment", [seg], hid("f", "d", seg))])
    district_bar("flats", (856, 256, 400, 452), "Flats by District", "Flat Median Price per m2",
                 "Flat District (Arabic)", "Flats: QAR per m², 10 busiest districts (since Aug 2025)")
    pages.append(p)

    # ------------------------------------------------------------ 3 Money flows
    p = Page("money", "Money Flows")
    p.header("Money Flows", "Report Period Label")
    p.slicer_row()
    kpi_row(p, 124, [
        ("Value Traded (QAR bn)", "Value traded, QAR bn · حجم التداول (مليار ريال)", VS_PY),
        ("Top 2 Municipalities Share %", "Top 2 municipalities' share · حصة أعلى بلديتين من حجم التداول", [("Top 2 Municipalities", "", False)]),
        ("Land Share of Value %", "Land share of value · حصة الأراضي من حجم التداول", [("Land Share of Value PY %", "last year", False)]),
    ])
    p.add("bridge", "waterfallChart", (24, 256, 800, 452), {
        "Category": {"projections": [proj(col("Municipality", "Municipality"), active=True)]},
        "Y": {"projections": [proj(mea("Value YoY Change (QAR bn)"), "Change (QAR bn)")]}},
        objects={**axes(legend=False), **labels(),
                 "sentimentColors": [{"properties": {"increaseFill": color(GOOD), "decreaseFill": color(BAD),
                                                     "totalFill": color(NAVY)}}]},
        title="Change in value vs last year by municipality, QAR bn (like months)",
        sort={"field": mea("Value YoY Change (QAR bn)"), "direction": "Descending"})
    p.add("districts", "clusteredBarChart", (848, 256, 408, 452), {
        "Category": {"projections": [proj(col("District Activity", "District"), active=True)]},
        "Y": {"projections": [proj(mea("District Value 36m (QAR bn)"), "Value (QAR bn)")]},
        "Tooltips": {"projections": [proj(mea("District Activity (Arabic)"), "Arabic")]}},
        objects={**axes(value_axis=False, legend=False, cat_font=9), **fills([("District Value 36m (QAR bn)", NAVY)]), **labels()},
        title="Top 10 districts by value, 36 months, QAR bn",
        filters=[in_filter("District Activity", "District", facts["top_districts"], hid("f", "mg_top"))],
        sort={"field": mea("District Value 36m (QAR bn)"), "direction": "Descending"})
    pages.append(p)

    # ------------------------------------------------------------ 4 Rents and yield
    p = Page("rents", "Rents & Yield")
    p.header("Rents & Yield", None, "Property Finder listings, 17 Dec 2026  ·  asking prices, before costs")
    kpi_row(p, 76, [
        ("Gross Yield Flats (All Qatar)", "Gross rental yield, flats · العائد الإيجاري الإجمالي للشقق", []),
        ("Gross Yield Villas (All Qatar)", "Gross rental yield, villas · العائد الإيجاري الإجمالي للفيلات", []),
        ("Rent Listings (All Qatar)", "Listings for rent · العقارات المعروضة للإيجار", []),
        ("Ready Sale Listings (All Qatar)", "Ready homes for sale · الوحدات الجاهزة المعروضة للبيع", []),
    ], h=116)
    areas = [a for a in pd.read_csv(DATA / "rental_yield.csv")["Area"].unique() if a != "All Qatar"]
    p.add("yield", "clusteredBarChart", (24, 208, 604, 500), {
        "Category": {"projections": [proj(col("Rental Yield", "Area"), active=True)]},
        "Series": {"projections": [proj(col("Rental Yield", "Home"))]},
        "Y": {"projections": [proj(mea("Gross Rental Yield %"), "Gross yield")]},
        "Tooltips": {"projections": [proj(mea("Yield Area (Arabic)"), "Arabic"),
                                     proj(mea("Yield Rent Listings"), "Listings for rent"),
                                     proj(mea("Yield Sale Listings"), "Ready homes for sale")]}},
        objects={**axes(value_axis=False, cat_font=9), **labels(),
                 **type_colours("Rental Yield", "Home", [("Flat", NAVY), ("Villa", AMBER)])},
        title="Gross rental yield by area (20+ listings each way)",
        filters=[in_filter("Rental Yield", "Area", areas, hid("f", "ry_area"))],
        sort={"field": col("Rental Yield", "Area"), "direction": "Ascending"})
    def rent_table(key, home, pos, title):
        p.add(key, "pivotTable", pos, {
            "Rows": {"projections": [proj(col("Rents", "Area"), active=True)]},
            "Columns": {"projections": [proj(col("Rents", "Bedrooms"), active=True)]},
            "Values": {"projections": [proj(mea("Median Rent Display"), "Median rent")]}},
            objects={"subTotals": [{"properties": {"rowSubtotals": lit(False), "columnSubtotals": lit(False)}}],
                     "columnHeaders": [{"properties": {"fontSize": num(10), "fontColor": color(INK2)}}],
                     "rowHeaders": [{"properties": {"fontSize": num(10)}}],
                     "values": [{"properties": {"fontSize": num(10)}}],
                     "grid": [{"properties": {"rowPadding": num(2)}}],
                     "columnFormatting": [{"properties": {"alignment": lit("Right")},
                                           "selector": {"metadata": "_Measures.Median Rent Display"}}]},
            title=title, filters=[in_filter("Rents", "Home", [home], hid("f", key))])

    rent_table("rents", "Flat", (652, 208, 604, 236), "Flats: median monthly rent, QAR (– under 20 listings)")
    rent_table("rents_villa", "Villa", (652, 460, 604, 248), "Villas: median monthly rent, QAR (– under 20 listings)")
    pages.append(p)

    # ------------------------------------------------------------ 5 Data and method (analyst detail)
    p = Page("method", "Data & Method")
    p.header("Data & Method", "Report Period Label")
    p.slicer_row()
    kpi_row(p, 124, [
        ("Simple Median Change YoY %", "Simple median price change · التغير السنوي في السعر الوسيط", [("Simple Median Ref", "", False)]),
        ("Index After Inflation (Latest)", "Price index after inflation · مؤشر الأسعار بالقيمة الحقيقية", [("Real Index Quarter Label", "", False)]),
        ("Sale Checker Median Error %", "Sale price estimates, typical error · هامش الخطأ في تقدير أسعار البيع",
         [("Sale Simple Median Error %", "simple median", False)]),
        ("Rent Checker Median Error %", "Rent estimates, typical error · هامش الخطأ في تقدير الإيجارات",
         [("Rent Simple Median Error %", "simple median", False)]),
    ])
    b = p.add("index_med", "lineChart", (24, 256, 604, 212), {
        "Category": {"projections": [proj(col("Date", "Quarter Start"), "Quarter", active=True)]},
        "Y": {"projections": [proj(mea("Index"), "Like for like"), proj(mea("Simple Median Index"), "Simple median")]},
        "Tooltips": {"projections": [proj(col("Date", "Year Quarter"), "Quarter"),
                                     proj(mea("Index Change vs Year Earlier %"), "Like for like vs a year earlier")]}},
        objects={**axes(), **fills([("Index", NAVY), ("Simple Median Index", AMBER)]),
                 "lineStyles": [{"properties": {"strokeWidth": lit(2)}}]},
        title="Prices like for like vs the simple median (Jul–Sep 2020 = 100)",
        filters=[in_filter("Price Index", "Series", ["All property"], hid("f", "dm_index"))], sort=TREND_SORT)
    p.add("accuracy", "clusteredBarChart", (652, 256, 604, 212), {
        "Category": {"projections": [proj(col("Model Accuracy", "Checker"), active=True)]},
        "Series": {"projections": [proj(col("Model Accuracy", "Method Kind"))]},
        "Y": {"projections": [proj(mea("Median Error %"), "Median error")]}},
        objects={**axes(value_axis=False), **labels(),
                 **type_colours("Model Accuracy", "Method Kind", [("Our model", NAVY), ("Simple median", GREY)])},
        title="Estimate error on unseen sales and rents (lower is better)",
        filters=[in_filter("Model Accuracy", "Group", ["All"], hid("f", "acc_g")),
                 in_filter("Model Accuracy", "Method Kind", ["Our model", "Simple median"], hid("f", "acc_k"))],
        sort={"field": col("Model Accuracy", "Checker"), "direction": "Ascending"})
    p.add("coverage", "tableEx", (24, 484, 604, 224), {"Values": {"projections": [
        proj(col("Coverage", c), n) for c, n in [("Period", "Period"), ("Official Deals", "Announced deals"),
                                                 ("Deals In Data", "Deals in data"), ("Deals Coverage %", "Deals %"),
                                                 ("Official Value QAR bn", "Announced QAR bn"),
                                                 ("Value In Data QAR bn", "Data QAR bn"), ("Value Coverage %", "Value %")]]}},
        objects={"columnHeaders": [{"properties": {"fontSize": num(9), "fontColor": color(INK2), "wordWrap": lit(True)}}],
                 "values": [{"properties": {"fontSize": num(9)}}], "grid": [{"properties": {"rowPadding": num(0)}}]},
        title="Data completeness vs announced totals (Q1 2025 deal count not announced)",
        sort={"field": col("Coverage", "Period"), "direction": "Ascending"})
    yearly = p.add("yearly", "columnChart", (652, 484, 604, 224), {
        "Category": {"projections": [proj(col("Date", "Year"), active=True)]},
        "Series": {"projections": [proj(col("Segment", "Type Group"))]},
        "Y": {"projections": [proj(mea("Value Traded (QAR bn)"), "Value (QAR bn)")]}},
        objects={**axes(categorical=True), **type_colours("Segment", "Type Group", zip(TYPE_GROUPS, [NAVY, AMBER, SKY]))},
        title="Value per year by type, QAR bn · 2020 is Jul–Dec",
        sort={"field": col("Date", "Year"), "direction": "Ascending"})
    p.no_year = [b, yearly]
    pages.append(p)
    return pages


def theme() -> dict:
    return {"name": "Qatar real estate CFO", "dataColors": PALETTE, "background": "#FFFFFF", "foreground": INK,
            "tableAccent": NAVY, "good": GOOD, "neutral": "#8A94A3", "bad": BAD,
            "textClasses": {"title": {"fontFace": "Segoe UI Semibold", "fontSize": 12, "color": INK},
                            "header": {"fontFace": "Segoe UI Semibold", "fontSize": 12, "color": INK},
                            "label": {"fontFace": "Segoe UI", "fontSize": 10, "color": INK2},
                            "callout": {"fontFace": "Segoe UI Semibold", "fontSize": 22, "color": INK}},
            "visualStyles": {
                "*": {"*": {"background": [{"show": True, "color": {"solid": {"color": "#FFFFFF"}}, "transparency": 0}],
                            "border": [{"show": True, "color": {"solid": {"color": LINE}}, "radius": 8, "width": 1}],
                            "dropShadow": [{"show": False}], "subTitle": [{"show": False}],
                            "title": [{"fontFamily": "Segoe UI Semibold", "fontSize": 11,
                                       "fontColor": {"solid": {"color": INK}}, "alignment": "left"}]}},
                "page": {"*": {"background": [{"color": {"solid": {"color": BG}}, "transparency": 0}],
                               "outspace": [{"color": {"solid": {"color": BG}}, "transparency": 0}]}}}}


def bookmark(p: Page) -> dict:
    vc = {p.slicers["s_year"]: {"singleVisual": {"visualType": "slicer", "objects": {"merge": {"general": [
        {"properties": {"filter": {"filter": year_filter(DEFAULT_YEAR)}}}]}}}}}
    for k in ["s_muni", "s_type"]:
        vc[p.slicers[k]] = {"singleVisual": {"visualType": "slicer", "objects": {
            "remove": [{"object": "general", "property": "filter"}]}}}
    return {"$schema": f"{SCHEMA}/bookmark/2.1.0/schema.json", "displayName": f"Reset {p.title}", "name": p.bookmark,
            "explorationState": {"version": "1.0", "activeSection": p.name,
                                 "sections": {p.name: {"visualContainers": vc}}}}


def build_report(facts: dict) -> None:
    rp = PBI / f"{NAME}.Report"
    shared = rp / "StaticResources" / "SharedResources" / "BaseThemes"
    base_theme = (shared / f"{BASE_THEME}.json").read_bytes()  # Power BI's own base theme, kept through the rebuild
    if rp.exists():
        shutil.rmtree(rp)
    d = rp / "definition"
    (d / "pages").mkdir(parents=True)
    (rp / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": gid("report")}}, indent=2), encoding="utf-8")
    (rp / "definition.pbir").write_text(json.dumps({"version": "4.0", "datasetReference": {
        "byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2), encoding="utf-8")
    (d / "version.json").write_text(json.dumps({"$schema": f"{SCHEMA}/versionMetadata/1.0.0/schema.json",
                                                "version": "2.0.0"}, indent=2), encoding="utf-8")
    shared.mkdir(parents=True)
    (shared / f"{BASE_THEME}.json").write_bytes(base_theme)
    reg = rp / "StaticResources" / "RegisteredResources"
    reg.mkdir(parents=True)
    (reg / "qatar_cfo_theme.json").write_text(json.dumps(theme(), indent=2), encoding="utf-8")
    imp = {"visual": "2.4.0", "report": "3.0.0", "page": "2.1.0"}
    report = {
        "$schema": f"{SCHEMA}/report/3.0.0/schema.json",
        "themeCollection": {
            "baseTheme": {"name": BASE_THEME, "reportVersionAtImport": imp, "type": "SharedResources"},
            "customTheme": {"name": "qatar_cfo_theme.json", "reportVersionAtImport": imp, "type": "RegisteredResources"}},
        "objects": {"outspacePane": [{"properties": {"visible": lit(False)}}]},
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": "qatar_cfo_theme.json", "path": "qatar_cfo_theme.json", "type": "CustomTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                     "defaultDrillFilterOtherVisuals": True, "defaultFilterActionIsDataFilter": True,
                     "useEnhancedTooltips": True, "useDefaultAggregateDisplayName": True}}
    (d / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    pages = build_pages(facts)
    (d / "pages" / "pages.json").write_text(json.dumps({
        "$schema": f"{SCHEMA}/pagesMetadata/1.0.0/schema.json", "pageOrder": [p.name for p in pages],
        "activePageName": pages[0].name}, indent=2), encoding="utf-8")
    bms = [p for p in pages if p.slicers]
    (d / "bookmarks").mkdir()
    (d / "bookmarks" / "bookmarks.json").write_text(json.dumps({
        "$schema": f"{SCHEMA}/bookmarksMetadata/1.0.0/schema.json", "items": [{"name": p.bookmark} for p in bms]},
        indent=2), encoding="utf-8")
    for p in bms:
        (d / "bookmarks" / f"{p.bookmark}.bookmark.json").write_text(json.dumps(bookmark(p), indent=2), encoding="utf-8")
    for p in pages:
        pd_ = d / "pages" / p.name
        (pd_ / "visuals").mkdir(parents=True)
        page = {"$schema": f"{SCHEMA}/page/2.0.0/schema.json", "name": p.name, "displayName": p.title,
                "displayOption": "FitToPage", "height": 720, "width": 1280}
        if p.no_year:
            page["visualInteractions"] = [{"source": p.slicers["s_year"], "target": t, "type": "NoFilter"}
                                          for t in p.no_year]
        (pd_ / "page.json").write_text(json.dumps(page, indent=2, ensure_ascii=False), encoding="utf-8")
        for v in p.visuals:
            vd = pd_ / "visuals" / v["name"]
            vd.mkdir()
            (vd / "visual.json").write_text(json.dumps(v, indent=2, ensure_ascii=False), encoding="utf-8")
    (PBI / f"{NAME}.pbip").write_text(json.dumps({
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}}, indent=2), encoding="utf-8")
    (PBI / ".gitignore").write_text("**/.pbi/localSettings.json\n**/.pbi/cache.abf\n", encoding="utf-8")
    print(f"report: {len(pages)} pages, {sum(len(p.visuals) for p in pages)} visuals, {len(MEASURES)} measures")


def main() -> int:
    facts = build_data()
    build_model()
    build_report(facts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
