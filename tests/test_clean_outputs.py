"""Checks on the cleaned tables. Run src/collect.py and src/clean.py first."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
CLEAN, META, RAW = ROOT / "data" / "clean", ROOT / "data" / "meta", ROOT / "data" / "raw"

pytestmark = pytest.mark.skipif(not (CLEAN / "sales.parquet").exists(),
                                reason="cleaned data not built yet")


@pytest.fixture(scope="module")
def sales():
    return pd.read_parquet(CLEAN / "sales.parquet")


def test_rows_reconcile_with_raw(sales):
    raw = pd.read_csv(RAW / "weekly-real-estates-sales-bulletin.csv", encoding="utf-8-sig")
    removed = raw.duplicated(["encrypted_transaction_number", "encrypted_parcel_number"]).sum()
    portal = sales[sales["source"] == "portal"]
    assert len(portal) + removed == len(raw)
    # Rows from the publisher's files are only sales the portal file does not have.
    keys = set(zip(raw["encrypted_transaction_number"], raw["encrypted_parcel_number"]))
    extra = sales[sales["source"] == "bulletins"]
    assert not any(k in keys for k in zip(extra["transaction_id"], extra["parcel_id"]))
    assert set(sales["source"]) <= {"portal", "bulletins"}


def test_no_repeated_transaction_parcel_pairs(sales):
    assert not sales.duplicated(["transaction_id", "parcel_id"]).any()


def test_price_per_m2_matches_bulletin(sales):
    raw = pd.read_csv(RAW / "weekly-real-estates-sales-bulletin.csv", encoding="utf-8-sig")
    raw = raw.drop_duplicates(["encrypted_transaction_number", "encrypted_parcel_number"])
    # The bulletin leaves its own price per m2 blank on some rows (52 on 16 Dec 2026);
    # where it is given, our value / area must agree with it.
    given = raw["price_per_square_meter"].notna().to_numpy()
    sales = sales[sales["source"] == "portal"]
    assert np.allclose(sales["price_per_m2"].to_numpy()[given],
                       raw["price_per_square_meter"].to_numpy()[given], atol=1)


def test_analysis_rows_are_clean(sales):
    a = sales[sales["in_analysis"]]
    assert a["date"].notna().all()
    assert not a["flag_outlier"].any()
    assert (a["property_group"] != "other").all()
    assert (a["price_per_m2"] > 0).all()


def test_weeks_start_on_sunday():
    w = pd.read_csv(CLEAN / "weeks.csv", parse_dates=["week_start"])
    assert (w["week_start"].dt.day_of_week == 6).all()
    assert set(w["status"]) <= {"normal", "eid_holiday", "missing_run", "low_unexplained"}


def test_every_label_has_a_group():
    m = pd.read_csv(META / "type_mapping.csv")
    assert m["property_group"].notna().all()


@pytest.fixture(scope="module")
def units():
    return pd.read_parquet(CLEAN / "units.parquet")


def test_flats_have_plausible_sizes_and_no_repeats(units):
    """Holds after the size correction and the publisher's additions."""
    assert units["area_m2"].between(15, 2000).all()
    assert not units.duplicated(["transaction_id", "parcel_id", "area_m2", "property_value_qar"]).any()
