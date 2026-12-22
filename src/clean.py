"""Clean the two official sales bulletins into analysis-ready tables.

Reads  data/raw/weekly-real-estates-sales-bulletin.csv
       data/raw/weekly-residential-units-sales-bulletin.csv
       data/raw/population-area-and-population-density-per-square-kilometers-by-zone.csv
Writes data/clean/sales.parquet      one row per parcel sale (land, villas, houses, buildings...)
       data/clean/units.parquet      one row per flat sale
       data/clean/weeks.csv          weekly sales counts with a low-week flag
       data/meta/type_mapping.csv    Arabic property label -> group, with row counts
       data/meta/districts.csv       district lookup (Arabic key, English label, zone)
       data/meta/cleaning_log.csv    every rule with the rows it touched

Nothing is silently dropped: rows are flagged, and `in_analysis` says which rows
the index and model use. Only exact repeats of a (transaction, parcel) pair are removed.

Run:  .venv/Scripts/python -X utf8 src/clean.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from labels import (municipality_key, normalize_ar, property_group,  # noqa: E402
                    property_group_en, segment, usage_group, usage_group_en, zone_number)
from bulletin_files import load_bulletin_sales, load_bulletin_units  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW, CLEAN, META = ROOT / "data" / "raw", ROOT / "data" / "clean", ROOT / "data" / "meta"

SALES_FILE = RAW / "weekly-real-estates-sales-bulletin.csv"
UNITS_FILE = RAW / "weekly-residential-units-sales-bulletin.csv"
ZONES_FILE = RAW / "population-area-and-population-density-per-square-kilometers-by-zone.csv"
BOUNDARIES_FILE = RAW / "open" / "qat_admin_boundaries.xlsx"
MIN_EN_AGREEMENT = 0.97  # English label rules must match the Arabic ones on shared sales

OUTLIER_Z = 4.0          # robust z-score on log price per m2
MIN_GROUP_ROWS = 30      # below this, outliers are judged against the whole property group
LOW_WEEK_SHARE = 0.25    # a week with < 25% of its 13-week rolling median is flagged low

# First day of Eid al-Fitr and Eid al-Adha (Gregorian). Public offices close for
# several days, so few or no sales are registered: a real quiet week, not missing data.
# Checked 17 Dec 2026: all 14 equal the Umm al-Qura calendar (hijridate), and the daily
# sales show no registrations on the working days around each one (src/checks.py).
EID_FIRST_DAYS = pd.to_datetime([
    "2020-05-24", "2020-07-31", "2021-05-13", "2021-07-20", "2022-05-02", "2022-07-09",
    "2023-04-21", "2023-06-28", "2024-04-10", "2024-06-16", "2025-03-30", "2025-06-06",
    "2026-03-20", "2026-05-27",
])
EID_DAYS_BEFORE = 4      # the office holiday starts before Eid (no sales 17-19 Mar 2026, 7-9 Apr 2024)
EID_DAYS_AFTER = 6       # ... and runs about a week (no sales up to 16 Apr 2024)

log: list[dict] = []


def note(step: str, rows: int, detail: str) -> None:
    log.append({"step": step, "rows": int(rows), "detail": detail})
    print(f"{step:<28} {rows:>7}  {detail}")


# ---------------------------------------------------------------- districts and zones
def _strip_al(t: str) -> str:
    return re.sub(r"^ال", "", t)


def _zone_tokens() -> dict[str, set[int]]:
    z = pd.read_csv(ZONES_FILE, encoding="utf-8-sig").drop_duplicates("number_of_zone")
    tokens: dict[str, set[int]] = {}
    for number, name_ar in zip(z.number_of_zone, z.lmntq):
        for part in re.split(r"[/،,]", str(name_ar)):
            p = normalize_ar(part).rstrip(".")
            for key in {p, _strip_al(p), p.replace(" ", ""), _strip_al(p).replace(" ", "")}:
                if key:
                    tokens.setdefault(key, set()).add(int(number))
    return tokens


def _official_zones() -> tuple[dict, dict]:
    """Zone of every official district (PSA boundaries, admin level 3).

    The zone is in the source id: QAT + municipality (3 digits) + zone (3) + district.
    Returns {(district key, municipality key): zones} and {district key: zones}.
    """
    b = pd.read_excel(BOUNDARIES_FILE, sheet_name="qat_admin3")
    b["key"] = b["adm3_name1"].map(normalize_ar)
    b["muni"] = b["adm1_name1"].str.replace("بلدية", "", regex=False).str.strip().map(municipality_key) \
        .str.replace(" و ", " و", regex=False)
    b["zone"] = b["adm3_srcid"].str[6:9].astype(int)
    by_muni = b.groupby(["key", "muni"])["zone"].agg(lambda z: set(z)).to_dict()
    by_name = b.groupby("key")["zone"].agg(lambda z: set(z)).to_dict()
    return by_muni, by_name


def match_zone(district_ar: str, district_en: str, tokens: dict[str, set[int]],
               municipality: str = "", official: tuple[dict, dict] = ({}, {})) -> tuple[float, str]:
    """Return (zone number, how): number, official, name, ambiguous or none.

    Order: a zone number in the district name; the official boundaries (same name in the
    same municipality: a name match across municipalities put Doha's Al Thumama in
    Al Wakra's zone 85) when they give one zone; then the zone population table's names."""
    n = zone_number(district_en, district_ar)
    if n is not None:
        return float(n), "number"
    p = normalize_ar(district_ar)
    zones = official[0].get((p, municipality))
    if zones and len(zones) == 1:
        return float(next(iter(zones))), "official"
    candidates: set[int] = set()
    for key in (p, _strip_al(p), p.replace(" ", ""), _strip_al(p).replace(" ", "")):
        if key in tokens:
            if len(tokens[key]) == 1:
                return float(next(iter(tokens[key]))), "name"
            candidates |= tokens[key]
    return np.nan, ("ambiguous" if candidates else "none")


# ---------------------------------------------------------------- helpers
def week_start(dates: pd.Series) -> pd.Series:
    """Registration weeks run Sunday to Thursday; label each week by its Sunday."""
    return dates - pd.to_timedelta((dates.dt.day_of_week + 1) % 7, unit="D")


def flag_outliers(df: pd.DataFrame) -> pd.Series:
    """Robust z-score of log price per m2 within (segment, municipality)."""
    logp = np.log(df["price_per_m2"].where(df["price_per_m2"] > 0))
    z = pd.Series(np.nan, index=df.index)
    for keys, idx in df.groupby(["segment", "municipality_key"]).groups.items():
        base = idx if len(idx) >= MIN_GROUP_ROWS else df.index[df["segment"] == keys[0]]
        med = logp.loc[base].median()
        mad = (logp.loc[base] - med).abs().median() * 1.4826
        z.loc[idx] = (logp.loc[idx] - med) / mad if mad > 0 else 0.0
    return (z.abs() > OUTLIER_Z) | logp.isna()


# ---------------------------------------------------------------- sales bulletin
def clean_sales(tokens: dict[str, set[int]]) -> pd.DataFrame:
    raw = pd.read_csv(SALES_FILE, encoding="utf-8-sig")
    note("sales: read", len(raw), SALES_FILE.name)

    dup = raw.duplicated(["encrypted_transaction_number", "encrypted_parcel_number"])
    df = raw.loc[~dup].copy()
    note("sales: repeats removed", dup.sum(), "exact repeat of a (transaction, parcel) pair")

    df["date"] = pd.to_datetime(df["registration_date"], errors="coerce")
    df["municipality_key"] = df["sm_lbldy"].map(municipality_key)
    df["municipality_en"] = df["municipality_name"].str.replace(" Municipality", "", regex=False).str.strip()
    df["district_key"] = df["sm_lmntq"].map(normalize_ar)
    df["property_group"] = df["nw_l_qr"].map(property_group)
    df["usage_group"] = df["lstkhdm"].map(usage_group)

    out = pd.DataFrame({
        "transaction_id": df["encrypted_transaction_number"],
        "parcel_id": df["encrypted_parcel_number"],
        "date": df["date"],
        "week_start": week_start(df["date"]),
        "month": df["date"].dt.to_period("M").dt.to_timestamp(),
        "municipality_key": df["municipality_key"],
        "municipality_en": df["municipality_en"],
        "municipality_ar": df["sm_lbldy"],
        "district_key": df["district_key"],
        "district_ar": df["sm_lmntq"],
        "district_en_raw": df["district_name"],
        "property_type_ar": df["nw_l_qr"],
        "property_type_en_raw": df["property_type"],
        "property_group": df["property_group"],
        "segment": df["property_group"].map(segment),
        "usage_ar": df["lstkhdm"],
        "usage_group": df["usage_group"],
        "area_m2": df["area_square_meters"].astype(float),
        "share_area_m2": df["share_area"].astype(float),
        "property_value_qar": df["property_value"].astype(float),
        "share_value_qar": df["share_value"].astype(float),
    })
    out["source"] = "portal"
    out = pd.concat([out, bulletin_rows(out)], ignore_index=True)

    # Price per m2 of the whole property (checked: equals the bulletin's own field on every row).
    out["price_per_m2"] = out["property_value_qar"] / out["area_m2"]
    out["is_share_sale"] = (out["share_value_qar"].notna()
                            & (out["share_value_qar"] != out["property_value_qar"]))
    out["share_fraction"] = np.where(out["is_share_sale"],
                                     out["share_value_qar"] / out["property_value_qar"], 1.0)

    out["flag_no_date"] = out["date"].isna()
    note("sales: no date (flagged)", out["flag_no_date"].sum(), "kept for cross-section, not time series")
    out["flag_outlier"] = flag_outliers(out)
    note("sales: outliers (flagged)", out["flag_outlier"].sum(),
         f"|robust z| > {OUTLIER_Z} on log price per m2 within segment and municipality")
    out["flag_other_type"] = out["property_group"].eq("other")
    note("sales: type 'other' (flagged)", out["flag_other_type"].sum(), "majlis, yards, schools, farms...")

    out["in_analysis"] = ~(out["flag_no_date"] | out["flag_outlier"] | out["flag_other_type"])
    note("sales: in analysis", out["in_analysis"].sum(), "dated, not outlier, known type")

    # One English label per district: the most common English spelling for the Arabic key.
    en = (out.groupby(["district_key", "district_en_raw"]).size().rename("n").reset_index()
          .sort_values("n", ascending=False).drop_duplicates("district_key")
          .set_index("district_key")["district_en_raw"])
    out["district_en"] = out["district_key"].map(en)

    districts = (out.groupby(["district_key", "municipality_key"])
                 .agg(district_ar=("district_ar", "first"), district_en=("district_en", "first"),
                      municipality_en=("municipality_en", "first"), rows=("parcel_id", "size"))
                 .reset_index())
    official = _official_zones()
    zm = [match_zone(a, e, tokens, m, official)
          for a, e, m in zip(districts.district_ar, districts.district_en, districts.municipality_key)]
    districts["zone_number"] = [z for z, _ in zm]
    districts["zone_match"] = [h for _, h in zm]
    out = out.merge(districts[["district_key", "municipality_key", "zone_number", "zone_match"]],
                    on=["district_key", "municipality_key"], how="left")
    for how, rows in districts.groupby("zone_match")["rows"].sum().items():
        note(f"sales: zone match {how}", rows, "rows")
    return out, districts


# ---------------------------------------------------------------- publisher's files
def _mode_map(keys: pd.Series, values: pd.Series) -> pd.Series:
    """For each key, its most common value."""
    d = pd.DataFrame({"k": keys, "v": values}).dropna()
    return d.groupby(["k", "v"]).size().rename("n").reset_index().sort_values("n", ascending=False) \
        .drop_duplicates("k").set_index("k")["v"]


def bulletin_rows(portal: pd.DataFrame) -> pd.DataFrame:
    """Sales found only in the publisher's weekly files (weeks the portal is missing).

    Those files have English labels only. Districts and municipalities get their
    Arabic key from the portal rows with the same English name, then from the
    official boundaries (PSA, English and Arabic names). Types and zoning use the
    English rules in labels.py, checked here against the shared sales.
    """
    m = load_bulletin_sales()
    shared = m.merge(portal, on=["transaction_id", "parcel_id"], suffixes=("_m", ""))
    agree_seg = (shared["property_type_en_raw_m"].map(property_group_en).map(segment) == shared["segment"]).mean()
    agree_use = (shared["usage_en"].map(usage_group_en) == shared["usage_group"]).mean()
    note("bulletin files: shared with portal", len(shared),
         f"English rules agree with Arabic: segment {agree_seg:.1%}, zoning {agree_use:.1%}")
    assert agree_seg >= MIN_EN_AGREEMENT and agree_use >= MIN_EN_AGREEMENT, "English label rules drifted"
    same = (shared["property_value_qar_m"].sub(shared["property_value_qar"]).abs() < 1).mean()
    assert same > 0.999, "shared sales disagree on value"

    new = m[~m.set_index(["transaction_id", "parcel_id"]).index.isin(
        portal.set_index(["transaction_id", "parcel_id"]).index)].copy()

    dist_key = _mode_map(portal["district_en_raw"].str.strip(), portal["district_key"])
    b = pd.read_excel(BOUNDARIES_FILE, sheet_name="qat_admin3")
    b_key = _mode_map(b["adm3_name"].str.lower().str.replace("-", " ").str.strip(), b["adm3_name1"].map(normalize_ar))
    key = new["district_en_raw"].map(dist_key)
    by_boundary = key.isna()
    key = key.fillna(new["district_en_raw"].str.lower().str.replace("-", " ").map(b_key))
    note("bulletin files: district via boundaries", int((by_boundary & key.notna()).sum()),
         "English name not in the portal, matched on the official boundary names")
    note("bulletin files: district unmatched", int(key.isna().sum()), "kept under its English name")
    key = key.fillna("en:" + new["district_en_raw"].fillna(""))
    muni_en = (new["municipality_en"].str.replace(" Municipality", "", regex=False).str.strip()
               .replace({"Al Sheehaniya": "Al Shahniya"}))  # the portal's spelling of the same municipality
    muni_key = muni_en.map(_mode_map(portal["municipality_en"], portal["municipality_key"]))
    assert muni_key.notna().all(), "unknown municipality in publisher's files"
    ar_name = _mode_map(portal["district_key"], portal["district_ar"])

    group = new["property_type_en_raw"].map(property_group_en)
    out = pd.DataFrame({
        "transaction_id": new["transaction_id"], "parcel_id": new["parcel_id"],
        "date": new["date"], "week_start": week_start(new["date"]),
        "month": new["date"].dt.to_period("M").dt.to_timestamp(),
        "municipality_key": muni_key, "municipality_en": muni_en,
        "municipality_ar": muni_key.map(_mode_map(portal["municipality_key"], portal["municipality_ar"])),
        "district_key": key, "district_ar": key.map(ar_name), "district_en_raw": new["district_en_raw"],
        "property_type_ar": pd.NA, "property_type_en_raw": new["property_type_en_raw"],
        "property_group": group, "segment": group.map(segment),
        "usage_ar": pd.NA, "usage_group": new["usage_en"].map(usage_group_en),
        "area_m2": new["area_m2"].astype(float), "share_area_m2": new["share_area_m2"].astype(float),
        "property_value_qar": new["property_value_qar"].astype(float),
        "share_value_qar": new["share_value_qar"].astype(float),
        "source": "bulletins",
    })
    note("bulletin files: sales added", len(out),
         f"{out['date'].min().date()} to {out['date'].max().date()}, not in the portal file")
    return out


def add_bulletin_units(portal: pd.DataFrame, sales: pd.DataFrame) -> pd.DataFrame:
    """Correct flat sizes from the publisher's files and add the flats the portal is missing.

    A flat is matched on (transaction, parcel, value, n-th copy). In some portal weeks the
    size column is shifted by one row within a transaction; the publisher's file is right
    there (its price per m2 fits its size on every such row), so its size is used.
    """
    m = load_bulletin_units()
    k = ["transaction_id", "parcel_id", "property_value_qar"]
    portal = portal.copy()
    portal["_n"] = portal.groupby(k).cumcount()
    m["_n"] = m.groupby(k).cumcount()
    j = portal.merge(m[k + ["_n", "area_m2"]], on=k + ["_n"], how="left", suffixes=("", "_own"))
    fix = j["area_m2_own"].notna() & (j["area_m2"] - j["area_m2_own"]).abs().gt(0.01)
    j.loc[fix, "area_m2"] = j.loc[fix, "area_m2_own"]
    note("units: size corrected", int(fix.sum()),
         "portal size shifted by one row; publisher's size used (its price per m2 fits)")
    new = m.merge(portal[k + ["_n"]], on=k + ["_n"], how="left", indicator=True)
    new = new[new["_merge"] == "left_only"]

    b = pd.read_excel(BOUNDARIES_FILE, sheet_name="qat_admin3")
    b_key = _mode_map(b["adm3_name"].str.lower().str.replace("-", " ").str.strip(), b["adm3_name1"].map(normalize_ar))
    key = new["district_en"].map(_mode_map(portal["district_en"].str.strip(), portal["district_key"]))
    key = key.fillna(new["district_en"].str.lower().str.replace("-", " ").map(b_key))
    key = key.fillna(new["district_en"].map(_mode_map(sales["district_en_raw"].str.strip(), sales["district_key"])))
    note("units: bulletin files district unmatched", int(key.isna().sum()), "kept under its English name")
    key = key.fillna("en:" + new["district_en"].fillna(""))
    muni_en = (new["municipality_en"].str.replace(" Municipality", "", regex=False).str.strip()
               .replace({"Al Sheehaniya": "Al Shahniya"}))
    muni = muni_en.map(_mode_map(sales["municipality_en"], sales["municipality_key"]))
    assert muni.notna().all(), "unknown municipality in publisher's unit files"
    add = pd.DataFrame({
        "transaction_id": new["transaction_id"], "parcel_id": new["parcel_id"], "date": new["date"],
        "week_start": week_start(new["date"]), "month": new["date"].dt.to_period("M").dt.to_timestamp(),
        "municipality_key": muni,
        "municipality_ar": muni.map(_mode_map(sales["municipality_key"], sales["municipality_ar"])),
        "district_key": key, "district_ar": key.map(_mode_map(portal["district_key"], portal["district_ar"])),
        "district_en": new["district_en"], "property_group": "apartment", "segment": "apartment",
        "area_m2": new["area_m2"], "property_value_qar": new["property_value_qar"], "source": "bulletins",
    })
    note("units: bulletin files flats added", len(add),
         f"{add['date'].min().date()} to {add['date'].max().date()}, not in the portal file")
    return pd.concat([j.drop(columns=["_n", "area_m2_own"]), add], ignore_index=True)


# ---------------------------------------------------------------- units bulletin
def clean_units(sales: pd.DataFrame) -> pd.DataFrame:
    raw = pd.read_csv(UNITS_FILE, encoding="utf-8-sig")
    note("units: read", len(raw), UNITS_FILE.name)
    dup = raw.duplicated(["encrypted_transaction_number", "encrypted_parcel_number", "area_square_meters",
                          "property_value"])
    note("units: repeats removed", dup.sum(), "exact repeat of transaction, parcel, area and value")
    df = raw.loc[~dup].copy()
    date = pd.to_datetime(df["registration_date"], errors="coerce")
    out = pd.DataFrame({
        "transaction_id": df["encrypted_transaction_number"],
        "parcel_id": df["encrypted_parcel_number"],
        "date": date,
        "week_start": week_start(date),
        "month": date.dt.to_period("M").dt.to_timestamp(),
        "municipality_key": df["sm_lbldy"].map(municipality_key),
        "municipality_ar": df["sm_lbldy"],
        "district_key": df["sm_lmntq"].map(normalize_ar),
        "district_ar": df["sm_lmntq"],
        "district_en": df["district_name"],
        "property_group": "apartment",
        "segment": "apartment",
        "area_m2": df["area_square_meters"].astype(float),
        "property_value_qar": df["property_value"].astype(float),
        "source": "portal",
    })
    out = add_bulletin_units(out, sales)
    out["price_per_m2"] = out["property_value_qar"] / out["area_m2"]
    out["flag_no_date"] = out["date"].isna()
    out["flag_outlier"] = flag_outliers(out)
    note("units: outliers (flagged)", out["flag_outlier"].sum(), f"|robust z| > {OUTLIER_Z}")
    out["in_analysis"] = ~(out["flag_no_date"] | out["flag_outlier"])
    note("units: in analysis", out["in_analysis"].sum(), "dated, not outlier")
    return out


# ---------------------------------------------------------------- weeks
def weekly_table(sales: pd.DataFrame) -> pd.DataFrame:
    dated = sales[sales["date"].notna()]
    counts = dated.groupby("week_start").size()
    weeks = pd.date_range(counts.index.min(), counts.index.max(), freq="7D")
    w = counts.reindex(weeks, fill_value=0).rename("sales").to_frame()
    w.index.name = "week_start"
    w["rolling_median_13w"] = w["sales"].rolling(13, center=True, min_periods=5).median()
    w["low_week"] = w["sales"] < LOW_WEEK_SHARE * w["rolling_median_13w"]

    # Eid week: the Sunday-Thursday week overlaps the Eid office holiday (see EID_DAYS_BEFORE/AFTER).
    eid_days = pd.DatetimeIndex(sorted({d + pd.Timedelta(days=i) for d in EID_FIRST_DAYS
                                        for i in range(-EID_DAYS_BEFORE, EID_DAYS_AFTER + 1)}))
    w["eid_week"] = [bool(((eid_days >= s) & (eid_days <= s + pd.Timedelta(days=4))).any())
                     for s in w.index]
    # Missing run: two or more zero weeks in a row, outside Eid.
    zero = w["sales"].eq(0) & ~w["eid_week"]
    run_id = (zero != zero.shift()).cumsum()
    run_len = zero.groupby(run_id).transform("sum")
    w["status"] = np.select(
        [zero & (run_len >= 2), w["eid_week"] & w["low_week"], w["low_week"]],
        ["missing_run", "eid_holiday", "low_unexplained"], default="normal")

    note("weeks: total", len(w), f"{w.index.min().date()} to {w.index.max().date()}")
    note("weeks: zero sales", (w["sales"] == 0).sum(), "no registrations published")
    for status, n in w["status"].value_counts().items():
        note(f"weeks: {status}", n, "status of the week")
    return w.reset_index()


def main() -> int:
    CLEAN.mkdir(parents=True, exist_ok=True)
    META.mkdir(parents=True, exist_ok=True)
    tokens = _zone_tokens()
    sales, districts = clean_sales(tokens)
    units = clean_units(sales)
    weeks = weekly_table(sales)

    # Reconciliation: every raw row is either kept or a counted repeat, plus the publisher's additions.
    raw_rows = log[0]["rows"]
    removed = next(r["rows"] for r in log if r["step"] == "sales: repeats removed")
    added = next(r["rows"] for r in log if r["step"] == "bulletin files: sales added")
    assert len(sales) + removed == raw_rows + added, "sales rows do not reconcile with the raw files"

    sales.to_parquet(CLEAN / "sales.parquet", index=False)
    units.to_parquet(CLEAN / "units.parquet", index=False)
    weeks.to_csv(CLEAN / "weeks.csv", index=False)
    (sales.groupby(["property_type_ar", "property_group", "segment"]).size().rename("rows").reset_index()
     .sort_values("rows", ascending=False).to_csv(META / "type_mapping.csv", index=False, encoding="utf-8"))
    districts.sort_values("rows", ascending=False).to_csv(META / "districts.csv", index=False, encoding="utf-8")
    pd.DataFrame(log).to_csv(META / "cleaning_log.csv", index=False, encoding="utf-8")
    print(f"\nsaved: {len(sales)} sales rows, {len(units)} unit rows, {len(weeks)} weeks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
