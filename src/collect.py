"""Download every source dataset from the Qatar Open Data Portal (data.gov.qa).

Each dataset is saved as-is to data/raw/<dataset_id>.csv and is never edited.
A manifest (data/meta/sources.csv) records where each file came from, its
licence, the publisher's last update, the row count and a checksum.

Run:  .venv/Scripts/python src/collect.py
"""
from __future__ import annotations

import csv
import hashlib
import io
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
META = ROOT / "data" / "meta"
API = "https://www.data.gov.qa/api/explore/v2.1/catalog/datasets"

# Some datasets carry map shapes in one cell, far over the csv default limit.
csv.field_size_limit(2**31 - 1)

MUNICIPALITIES_PERMITS = [
    "al-daayen-municipality", "al-khor-and-al-thakhira-municipality",
    "al-rayyan-municipality", "al-shahhaniya-municipality", "al-shamal-municipality",
    "al-wakrah-municipality", "doha-municipality", "umm-slal-municipality",
]
MUNICIPALITIES_COMPLETIONS = [
    "al-daayen-municipality", "al-khor-and-al-thakhira", "al-rayyan-municipality",
    "al-shahhaniya-municipality", "al-shamal-municipality", "al-wakrah-municipality",
    "doha-municipality", "umm-slal-municipality0",
]

# (group, dataset_id). Group says what the data is used for.
SOURCES: list[tuple[str, str]] = [
    ("sales", "weekly-real-estates-sales-bulletin"),
    ("sales", "weekly-residential-units-sales-bulletin"),
    ("supply_permits", "building-permits-issued-by-type-of-permit-and-month"),
    *[("supply_permits", f"building-permits-issued-by-type-of-permit-and-month-{m}")
      for m in MUNICIPALITIES_PERMITS],
    ("supply_completions", "building-completion-certificates-issued-by-type-of-certificate-and-month"),
    *[("supply_completions", f"building-completion-certificates-issued-by-type-of-certificate-and-month-{m}")
      for m in MUNICIPALITIES_COMPLETIONS],
    ("supply_mix", "number-of-living-rooms-and-bedrooms-in-licensed-buildings"),
    ("prices", "consumer-price-index-cpi-by-expenditure-group-monthly"),
    ("finance", "monthly-weighted-average-interest-rates-on-credit-facilities-in-qatari-riyal"),
    ("finance", "local-banks-credit-by-economic-activity"),
    ("zones", "population-area-and-population-density-per-square-kilometers-by-zone"),
    ("zones", "electricity-total-consumption-by-zone-number"),
    ("zones", "water-total-consumption-by-zone-number"),
    ("demand", "population-and-labour-force-by-municipality"),
    ("demand", "total-population-and-population-density-by-municipality-in-census-2010-2020"),
    ("housing_stock", "housing-units-by-type-of-units-and-municipality-in-census-2010-2020"),
    ("housing_stock", "buildings-by-buildings-status-and-municipality-in-census-2010-20200"),
    ("housing_stock", "distribution-of-occupiedclosedvacant-units-in-2015-census"),
    ("context", "land-use-by-properties"),
    ("context", "total-area-of-real-estate-owned-by-gcc-citizens-in-qatar-by-nationality-type-of-property-and-year"),
    # Added 16 Dec 2026 after a sweep of the full catalog (2,279 datasets).
    ("supply_permits", "total-building-permits-issued-by-municipality-and-type-of-building-type-of-permit"),
    ("supply_completions", "total-building-completion-certificates-issued-by-municipality-and-type-of-building-type-of"),
    ("infrastructure", "road-infrastructure-components-constructed"),
    ("infrastructure", "public-infrastructure-and-buildings-construction-projects"),
    ("zones", "accident"),                                   # 1,000,500 rows with zone and year
    ("maps", "municipalities-in-qatar-2025"),
    ("maps", "municipalities-in-qatar-2025-geojoin"),
    ("demand", "population-by-municipality-and-age-groups"),
    ("demand", "distribution-of-the-number-of-households-and-their-members-by-municipality"),
    # Not pulled: accommodation-data-by-segment-...-adr-revpar (hotel occupancy and rates).
    # It is in the catalog, but its records return "ForbiddenAccess" (checked 16 Dec 2026).
    ("demand", "hotel-guests-by-nationality-hotel-rating-and-hotel-stays"),
    ("amenities", "number-of-schools-by-municipality-and-year"),
    ("amenities", "number-of-public-parks-by-municipality"),
    ("amenities", "number-and-types-of-mosques-according-to-municipality"),
    ("amenities", "area-of-greenspaces-and-road-medians-by-municipality-in-qatar"),
    ("amenities", "phcc-patient-visits-by-health-center-and-region"),
    ("amenities", "phcc-registered-patient-population-by-health-center-and-region"),
    ("utilities", "total-electricity-consumption-by-sectors"),
    ("utilities", "total-water-consumption-by-sectors"),
    ("macro", "estimates-of-quarterly-gross-domestic-product-by-economic-activities-at-current-prices"),
    ("macro", "estimates-of-quarterly-gross-domestic-product-by-economic-activities-at-constant-prices-2018-100-in"),
    ("finance", "monthly-weighted-average-interest-rates-on-customers-deposits-in-qatari-riyal"),
    ("finance", "monthly-weighted-average-interbank-interest-rates"),
    ("finance", "monthly-money-supply"),
    ("finance", "deposits-at-commercial-banks"),
]

# Every dataset in these catalog themes is pulled too (resolved at run time, so new
# datasets in the theme are picked up automatically).
THEMES = ["Housing and Urban Development"]

MANIFEST_FIELDS = [
    "dataset_id", "group", "title", "publisher", "license", "license_url",
    "publisher_modified", "catalog_rows", "downloaded_rows", "bytes", "sha256",
    "pulled_at_utc", "url",
]


def fetch_meta(session: requests.Session, dataset_id: str) -> dict:
    r = session.get(f"{API}/{dataset_id}", timeout=60)
    r.raise_for_status()
    return r.json()["metas"]["default"]


def fetch_csv(session: requests.Session, dataset_id: str) -> tuple[bytes, str]:
    url = f"{API}/{dataset_id}/exports/csv?delimiter=%2C"
    r = session.get(url, timeout=(30, 1800))   # the accident dataset is large
    r.raise_for_status()
    return r.content, url


def count_rows(content: bytes) -> int:
    text = content.decode("utf-8-sig")
    return sum(1 for _ in csv.reader(io.StringIO(text))) - 1  # minus header


def write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def main() -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    META.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "qatar-real-estate-insights data collector"
    rows, problems = [], []
    sources = list(SOURCES)
    known = {d for _, d in sources}
    for theme in THEMES:
        r = session.get(API, params={"refine": f'theme:"{theme}"', "select": "dataset_id", "limit": 100},
                        timeout=60)
        r.raise_for_status()
        for item in r.json()["results"]:
            if item["dataset_id"] not in known:
                sources.append(("theme_housing", item["dataset_id"]))
                known.add(item["dataset_id"])
    print(f"{len(sources)} datasets to pull")
    for group, dataset_id in sources:
        try:
            meta = fetch_meta(session, dataset_id)
            content, url = fetch_csv(session, dataset_id)
        except (requests.RequestException, KeyError, ValueError) as exc:
            problems.append(f"{dataset_id}: download failed ({exc})")
            print(f"FAIL  {dataset_id}: {exc}")
            continue
        write_atomic(RAW / f"{dataset_id}.csv", content)
        if group == "sales":
            # The publisher revises past rows (on 16 Dec 2026 it relabelled 14,135 land
            # sales and removed 84 repeats), so keep a dated copy of every sales pull.
            snap = RAW / "snapshots" / datetime.now(timezone.utc).date().isoformat()
            snap.mkdir(parents=True, exist_ok=True)
            write_atomic(snap / f"{dataset_id}.csv", content)
        n = count_rows(content)
        expected = meta.get("records_count")
        if expected is not None and n != expected:
            problems.append(f"{dataset_id}: {n} rows downloaded, catalog says {expected}")
        rows.append({
            "dataset_id": dataset_id, "group": group,
            "title": meta.get("title"), "publisher": "Official publisher" if group == "sales" else meta.get("publisher"),
            "license": meta.get("license"), "license_url": meta.get("license_url"),
            "publisher_modified": meta.get("modified"),
            "catalog_rows": expected, "downloaded_rows": n, "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "pulled_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "url": url,
        })
        print(f"ok    {group:<18} {n:>7} rows  {meta.get('license')}  {dataset_id}")
        time.sleep(0.5)  # be polite to the portal

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    write_atomic(META / "sources.csv", buf.getvalue().encode("utf-8"))

    print(f"\n{len(rows)} of {len(sources)} datasets saved; manifest: data/meta/sources.csv")
    for p in problems:
        print("PROBLEM", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
