"""The website's data must hold no rows from the publisher's files and no single listings."""
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "data"
KEY = ["date", "district_key", "area_m2", "property_value_qar"]


@pytest.mark.parametrize("site_file,clean_file", [("comparables_sales.parquet", "sales.parquet"),
                                                   ("comparables_flats.parquet", "units.parquet")])
def test_comparables_come_from_the_portal_only(site_file, clean_file):
    site = pd.read_parquet(SITE / site_file)
    if not (ROOT / "data" / "clean" / clean_file).exists():
        pytest.skip("the cleaned tables are rebuilt locally")
    clean = pd.read_parquet(ROOT / "data" / "clean" / clean_file)
    portal = clean[clean["source"] == "portal"][KEY].drop_duplicates()
    own = clean[clean["source"] != "portal"][KEY].drop_duplicates()
    joined = site[KEY].merge(portal, on=KEY, how="left", indicator=True)
    assert (joined["_merge"] == "both").all()
    only_own = own.merge(portal, on=KEY, how="left", indicator=True)
    only_own = only_own[only_own["_merge"] == "left_only"][KEY]
    assert site[KEY].merge(only_own, on=KEY).empty


def test_no_listing_level_or_contact_data():
    for f in SITE.iterdir():
        if f.suffix == ".csv":
            cols = " ".join(pd.read_csv(f, nrows=1).columns).lower()
            for word in ("agent", "broker", "phone", "email", "listing_id", "reference", "url"):
                assert word not in cols, f"{f.name} has a {word} column"
    rent = pd.read_csv(SITE / "rent_by_beds_pf.csv")
    assert rent["listings"].min() >= 20
