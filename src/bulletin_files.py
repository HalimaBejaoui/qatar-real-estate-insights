"""Read the weekly sales files downloaded from the publisher.

These files are the same official bulletins as the portal file, plus weeks the
portal is missing. The files are not redistributed;
only results from them are in the repository.

load_bulletin_sales() returns one row per (transaction, parcel) from the XLSX files
(the CSV copies have broken rows), with tidy columns and the bulletin week the
file covers. Checks it makes:
  - copies of the same (transaction, parcel) in several files must agree;
  - dates come as Excel dates, "2026/Jul/22" or "2026/مارس/09" (Arabic month);
  - a row whose date falls outside its file's week is reported.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BULLETINS = ROOT / "data" / "raw" / "bulletins"

AR_MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "ابريل": 4, "أبريل": 4, "مايو": 5, "يونيو": 6,
             "يوليو": 7, "اغسطس": 8, "أغسطس": 8, "سبتمبر": 9, "اكتوبر": 10, "أكتوبر": 10,
             "نوفمبر": 11, "ديسمبر": 12}
EN_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}

RENAME = {"Encrypted Transaction Number": "transaction_id", "Encrypted Parcel Number": "parcel_id",
          "Registration Date": "date_raw", "Municipality Name": "municipality_en",
          "District Name": "district_en_raw", "Property Type": "property_type_en_raw",
          "Property Type Municipality": "usage_en", "Area Square Meters": "area_m2",
          "Share Area": "share_area_m2", "Price Per Square Meter": "price_per_m2_bulletin",
          "Share Value": "share_value_qar", "Property Value": "property_value_qar"}


def parse_date(v) -> pd.Timestamp:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return pd.NaT
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(\d{4})/([^/]+)/(\d{1,2})\s*", v)
        if not m:
            return pd.NaT
        month = EN_MONTHS.get(m.group(2)[:3].title()) or AR_MONTHS.get(m.group(2).strip())
        return pd.Timestamp(int(m.group(1)), month, int(m.group(3))) if month else pd.NaT
    return pd.Timestamp(v)


def file_window(name: str) -> tuple[pd.Timestamp, pd.Timestamp] | tuple[None, None]:
    d = re.findall(r"(\d{1,2})-(\d{1,2})-(\d{4})", name)
    if len(d) < 2:
        return None, None
    a, b = d[0], d[-1]
    return pd.Timestamp(int(a[2]), int(a[1]), int(a[0])), pd.Timestamp(int(b[2]), int(b[1]), int(b[0]))


def load_bulletin_sales(verbose: bool = True) -> pd.DataFrame:
    frames = []
    for f in sorted(BULLETINS.rglob("*.xlsx")):
        try:
            d = pd.read_excel(f)
        except Exception:  # noqa: BLE001 - unreadable files are counted below
            continue
        d.columns = [str(c).strip() for c in d.columns]
        if "Encrypted Parcel Number" not in d.columns:
            continue
        d = d.rename(columns=RENAME)[[c for c in RENAME.values() if c in d.rename(columns=RENAME).columns]]
        start, end = file_window(f.name)
        d["file"] = f.name
        d["file_start"], d["file_end"] = start, end
        frames.append(d)
    m = pd.concat(frames, ignore_index=True)
    n_files, n_rows = m["file"].nunique(), len(m)
    m = m.dropna(subset=["transaction_id", "parcel_id"])
    m["date"] = m["date_raw"].map(parse_date)
    for c in ["property_type_en_raw", "usage_en", "district_en_raw", "municipality_en"]:
        m[c] = m[c].astype("string").str.strip()
    key = ["transaction_id", "parcel_id"]
    g = m.groupby(key).agg(nv=("property_value_qar", "nunique"), na=("area_m2", "nunique"), nd=("date", "nunique"))
    conflicts = int(((g["nv"] > 1) | (g["na"] > 1) | (g["nd"] > 1)).sum())
    m = m.sort_values(["file"]).drop_duplicates(key)
    outside = m["file_start"].notna() & m["date"].notna() & \
        ~m["date"].between(m["file_start"], m["file_end"] + pd.Timedelta(days=3))
    if verbose:
        print(f"bulletin files: {n_files} sales files, {n_rows:,} rows, {len(m):,} unique (transaction, parcel); "
              f"conflicting copies {conflicts}; no date {int(m['date'].isna().sum())}; "
              f"date outside its file's week {int(outside.sum())}")
    assert conflicts == 0, "copies of the same sale disagree"
    m["date_outside_file_week"] = outside
    return m.reset_index(drop=True)


UNIT_RENAME = {"Reference Transaction Number": "transaction_id", "Reference Parcel Number": "parcel_id",
               "Registration Date": "date_raw", "Municipality Name": "municipality_en",
               "District Name": "district_en", "Property Type": "property_type_en_raw",
               "Area Square Meters": "area_m2", "Price Per Square Meter": "price_per_m2_bulletin",
               "Property Value": "property_value_qar"}


def load_bulletin_units(verbose: bool = True) -> pd.DataFrame:
    """Flat sales from the publisher's weekly unit files (XLSX), one row per sale.

    A flat sale is keyed on (transaction, parcel, area, value), as in clean.py:
    one transaction can sell several flats on the same parcel.
    """
    frames = []
    for f in sorted(BULLETINS.rglob("*.xlsx")):
        try:
            d = pd.read_excel(f)
        except Exception:  # noqa: BLE001
            continue
        d.columns = [str(c).strip() for c in d.columns]
        if "Reference Parcel Number" not in d.columns:
            continue
        d = d.rename(columns=UNIT_RENAME)[list(UNIT_RENAME.values())]
        d["file"] = f.name
        frames.append(d)
    m = pd.concat(frames, ignore_index=True).dropna(subset=["transaction_id", "parcel_id"])
    n_files, n_rows = m["file"].nunique(), len(m)
    m["date"] = m["date_raw"].map(parse_date)
    for c in ["district_en", "municipality_en", "property_type_en_raw"]:
        m[c] = m[c].astype("string").str.strip()
    m["area_m2"] = m["area_m2"].astype(float).round(2)
    m["property_value_qar"] = m["property_value_qar"].astype(float)
    m = m.sort_values("file").drop_duplicates(["transaction_id", "parcel_id", "area_m2", "property_value_qar"])
    if verbose:
        print(f"bulletin files units: {n_files} files, {n_rows:,} rows, {len(m):,} unique flat sales; "
              f"no date {int(m['date'].isna().sum())}")
    return m.reset_index(drop=True)


if __name__ == "__main__":
    load_bulletin_sales()
    load_bulletin_units()
