"""Checks on the model test results (reports/tables/model_*_validation.csv).

The models are tested on data they never learned from (later sales; buildings
held out for rents). These tests fail if a rebuild makes the model worse than the
simple method, or its 80% range stops covering about 80%.
"""
from pathlib import Path

import pandas as pd
import pytest

TABLES = Path(__file__).resolve().parents[1] / "reports" / "tables"


@pytest.fixture(scope="module")
def sales():
    return pd.read_csv(TABLES / "model_sales_validation.csv")


@pytest.fixture(scope="module")
def rent():
    return pd.read_csv(TABLES / "model_rent_validation.csv")


def row(v, group, method, model=None):
    x = v[(v["group"] == group) & (v["method"] == method)]
    if model:
        x = x[x["model"] == model]
    assert len(x) == 1
    return x.iloc[0]


def test_sales_model_beats_simple_methods(sales):
    ours = row(sales, "all", "gradient boosting (ours)", "sales")
    for other in ("district median", "hedonic regression"):
        assert ours["median_abs_error_pct"] <= row(sales, "all", other, "sales")["median_abs_error_pct"]


def test_flat_model_beats_district_median(sales):
    assert row(sales, "all", "gradient boosting (ours)", "flats")["median_abs_error_pct"] \
        <= row(sales, "all", "district median", "flats")["median_abs_error_pct"]


def test_rent_model_beats_simple_median(rent):
    assert row(rent, "all", "gradient boosting (ours)")["median_abs_error_pct"] \
        < row(rent, "all", "simple median")["median_abs_error_pct"]


@pytest.mark.parametrize("table,model", [("sales", "sales"), ("sales", "flats"), ("rent", None)])
def test_ranges_cover_about_80_percent(sales, rent, table, model):
    v = sales if table == "sales" else rent
    cover = row(v, "all", "gradient boosting (ours)", model)["inside_80pct_range"]
    assert 70 <= cover <= 90


def test_sales_estimates_not_far_off_centre(sales, rent):
    assert abs(row(sales, "all", "gradient boosting (ours)", "sales")["median_bias_pct"]) < 5
    assert abs(row(rent, "all", "gradient boosting (ours)")["median_bias_pct"]) < 5
