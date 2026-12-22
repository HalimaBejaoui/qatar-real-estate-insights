"""Download open data from outside the Qatar portal: maps, places and context series.

Every source here has an open licence, recorded per file in data/meta/sources_open.csv.
Files go to data/raw/open/ (git-ignored).

  - Official administrative boundaries incl. zones (Planning and Statistics Authority,
    via HDX, CC BY-IGO), and 2020 population by area (same source).
  - Travel-time accessibility to schools, hospitals and clinics (HeiGIT via HDX, CC BY-SA).
  - Population grid aggregated to boundaries (Kontur via HDX, ODbL).
  - Points of interest from OpenStreetMap via the Overpass API (ODbL): schools,
    hospitals, clinics, malls, supermarkets, mosques, parks, beaches, metro stations...
  - World Bank indicators for Qatar (CC BY 4.0).
  - Brent crude oil price, daily (US EIA via FRED; EIA data is public domain).

Run:  .venv/Scripts/python -X utf8 src/collect_open.py
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import truststore

truststore.inject_into_ssl()

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "open"
META = ROOT / "data" / "meta"

HDX = "https://data.humdata.org/dataset"
HEIGIT = "https://hot.storage.heigit.org/heigit-hdx-public"
FILES = [
    # (name, url, licence, publisher)
    ("qat_admin_boundaries.geojson.zip",
     f"{HDX}/6a84f3b8-41cd-4769-a61f-6dbd5f61bd05/resource/e6b9242c-2316-40de-949e-14e482db79dd/download/qat_admin_boundaries.geojson.zip",
     "CC BY-IGO", "Qatar Planning and Statistics Authority via OCHA HDX (cod-ab-qat)"),
    ("qat_admin_boundaries.xlsx",
     f"{HDX}/6a84f3b8-41cd-4769-a61f-6dbd5f61bd05/resource/bad37cdf-dcec-410a-aa3a-eb531efbf78a/download/qat_admin_boundaries.xlsx",
     "CC BY-IGO", "Qatar Planning and Statistics Authority via OCHA HDX (cod-ab-qat)"),
    ("qat_admpop_2020.xlsx",
     f"{HDX}/206e28e6-3a8a-4a5c-828b-4e92d9273056/resource/956c6432-076f-47e9-806f-cf357882d2d5/download/qat_admpop_2020.xlsx",
     "CC BY-IGO", "Qatar Planning and Statistics Authority via OCHA HDX (cod-ps-qat)"),
    ("QAT_education_access_wide.csv", f"{HEIGIT}/access/qat/QAT_education_access_wide.csv",
     "CC BY-SA", "HeiGIT via HDX (qatar-accessibility-indicators)"),
    ("QAT_hospitals_access_wide.csv", f"{HEIGIT}/access/qat/QAT_hospitals_access_wide.csv",
     "CC BY-SA", "HeiGIT via HDX (qatar-accessibility-indicators)"),
    ("QAT_primary_healthcare_access_wide.csv", f"{HEIGIT}/access/qat/QAT_primary_healthcare_access_wide.csv",
     "CC BY-SA", "HeiGIT via HDX (qatar-accessibility-indicators)"),
    ("kontur_boundaries_QA_20261201.gpkg.gz",
     "https://geodata-eu-central-1-kontur-public.s3.amazonaws.com/kontur_datasets/kontur_boundaries_QA_20261201.gpkg.gz",
     "ODbL", "Kontur via HDX (kontur-boundaries-qatar)"),
    ("brent_daily_fred.csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILBRENTEU",
     "Public domain (US EIA)", "US Energy Information Administration via FRED"),
]

WORLD_BANK = {
    "SP.POP.TOTL": "Population, total",
    "SP.URB.TOTL": "Urban population",
    "NY.GDP.MKTP.CD": "GDP (current US$)",
    "NY.GDP.PCAP.CD": "GDP per capita (current US$)",
    "FP.CPI.TOTL.ZG": "Inflation, consumer prices (annual %)",
    "SM.POP.NETM": "Net migration",
    "FR.INR.LEND": "Lending interest rate (%)",
}

# OpenStreetMap points of interest (tag key, tag value, our label).
OSM_TAGS = [
    ("amenity", "school", "school"), ("amenity", "kindergarten", "kindergarten"),
    ("amenity", "university", "university"), ("amenity", "college", "college"),
    ("amenity", "hospital", "hospital"), ("amenity", "clinic", "clinic"),
    ("amenity", "pharmacy", "pharmacy"), ("amenity", "place_of_worship", "place_of_worship"),
    ("shop", "mall", "mall"), ("shop", "supermarket", "supermarket"),
    ("leisure", "park", "park"), ("natural", "beach", "beach"),
    ("railway", "station", "rail_station"), ("station", "subway", "metro_station"),
    ("public_transport", "station", "transport_station"), ("highway", "bus_stop", "bus_stop"),
    ("tourism", "hotel", "hotel"), ("leisure", "sports_centre", "sports_centre"),
    ("amenity", "fuel", "fuel"), ("aeroway", "aerodrome", "airport"),
]
OVERPASS = "https://overpass-api.de/api/interpreter"

def get(s: requests.Session, method: str, url: str, tries: int = 3, **kw) -> requests.Response:
    """GET/POST with up to `tries` attempts and growing pauses (servers here are often busy)."""
    for attempt in range(1, tries + 1):
        try:
            r = s.request(method, url, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == tries:
                raise
            time.sleep(20 * attempt)


FIELDS = ["file", "source_url", "licence", "publisher", "bytes", "sha256", "pulled_at_utc", "note"]


def save(name: str, content: bytes) -> Path:
    path = OUT / name
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(content)
    tmp.replace(path)
    return path


def record(rows: list, name: str, url: str, licence: str, publisher: str, content: bytes, note: str = "") -> None:
    rows.append({"file": f"data/raw/open/{name}", "source_url": url, "licence": licence, "publisher": publisher,
                 "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                 "pulled_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "note": note})
    print(f"ok    {len(content):>10} B  {licence:<22} {name}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    # Default python-requests User-Agent: FRED refuses some custom ones.
    rows, problems = [], []

    for name, url, licence, publisher in FILES:
        try:
            r = get(s, "GET", url, timeout=(30, 600))
            save(name, r.content)
            record(rows, name, url, licence, publisher, r.content)
        except requests.RequestException as exc:
            problems.append(f"{name}: {exc}")
            print(f"FAIL  {name}: {exc}")
        time.sleep(1)

    wb_rows = []
    for code, label in WORLD_BANK.items():
        url = f"https://api.worldbank.org/v2/country/QAT/indicator/{code}?format=json&per_page=200"
        try:
            r = get(s, "GET", url, timeout=(30, 120))
            for item in (r.json()[1] or []):
                wb_rows.append({"indicator": code, "label": label, "year": item["date"], "value": item["value"]})
        except (requests.RequestException, ValueError, IndexError) as exc:
            problems.append(f"world bank {code}: {exc}")
        time.sleep(0.5)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["indicator", "label", "year", "value"], lineterminator="\n")
    w.writeheader()
    w.writerows(wb_rows)
    content = buf.getvalue().encode("utf-8")
    if wb_rows:
        save("world_bank_qatar.csv", content)
        record(rows, "world_bank_qatar.csv", "https://api.worldbank.org/v2/country/QAT/indicator/...", "CC BY 4.0",
               "World Bank Open Data", content, f"{len(WORLD_BANK)} indicators, {len(wb_rows)} rows")

    union = "".join(f'  nwr["{k}"="{v}"](area.qa);\n' for k, v, _ in OSM_TAGS)
    query = f'[out:json][timeout:300];\narea["ISO3166-1"="QA"][admin_level=2]->.qa;\n(\n{union});\nout tags center;'
    try:
        # Overpass usage policy asks for a descriptive User-Agent (it rejects the default one).
        r = get(s, "POST", OVERPASS, data={"data": query}, timeout=(30, 400),
                headers={"User-Agent": "qatar-real-estate-insights/0.1 (property price research)"})
        elements = r.json()["elements"]
        save("osm_poi_qatar.json", r.content)
        record(rows, "osm_poi_qatar.json", OVERPASS, "ODbL", "OpenStreetMap contributors via Overpass API",
               r.content, f"{len(elements)} elements; query tags: " + ", ".join(f"{k}={v}" for k, v, _ in OSM_TAGS))
    except (requests.RequestException, ValueError, KeyError) as exc:
        problems.append(f"overpass: {exc}")
        print(f"FAIL  overpass: {exc}")

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    (META / "sources_open.csv").write_text(buf.getvalue(), encoding="utf-8")
    print(f"\n{len(rows)} files saved; manifest: data/meta/sources_open.csv")
    for p in problems:
        print("PROBLEM", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
