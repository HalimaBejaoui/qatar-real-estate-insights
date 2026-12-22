"""Fair-price model for registered sales: a price per m2 with an 80% range.

What it does
  - Learns log price per m2 from the registered sales: segment, property type,
    zoning, municipality, district, zone, size, share sale and date.
  - Gradient boosting with three quantiles (10%, 50%, 90%). The 50% line is the
    estimate; 10% to 90% is the range. The range is then widened or narrowed so
    that, on recent sales the model did not learn from, 8 in 10 fall inside it
    (conformalized quantile regression, Romano et al. 2019).
  - Districts with fewer than MIN_DISTRICT sales are pooled per municipality.
  - Villa and house are one type here: the bulletins stopped using "villa" in
    Sep 2025 (homes became "dwelling"), so the label says when a home sold, not
    what it is. Keeping them apart made 2026 homes 15% too cheap in the test.

How it is tested (time-based, never on the sales it learned from)
  - fit:         sales before CAL_START
  - calibrate:   CAL_START to TEST_START (sets the range width)
  - test:        TEST_START onward (all of 2026), compared with two simple methods:
      * district median: median price per m2 of the same district and segment in
        the last 24 months (else municipality, else segment);
      * hedonic regression: the price index model, with the last quarter's level.
  - Flats get their own smaller model (their series starts Aug 2025).

Writes reports/tables/model_sales_validation.csv and models/*.joblib (models/ is
git-ignored; rebuilt by this script).

Run:  .venv/Scripts/python -X utf8 src/model_sales.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parents[1]
CLEAN, TABLES, MODELS = ROOT / "data" / "clean", ROOT / "reports" / "tables", ROOT / "models"

START = pd.Timestamp("2020-07-01")
CAL_START, TEST_START = pd.Timestamp("2025-07-01"), pd.Timestamp("2026-01-01")
FLAT_CAL_START, FLAT_TEST_START = pd.Timestamp("2026-04-01"), pd.Timestamp("2026-07-01")
QUANTILES = (0.10, 0.50, 0.90)
COVER = 0.80
MIN_DISTRICT = 5
SEED = 0

SALES_CATS = ["segment", "type_stable", "usage_group", "municipality_key", "district_m"]
SALES_NUMS = ["log_area", "t", "is_share_sale", "zone_number"]
FLAT_CATS = ["municipality_key", "district_m"]
FLAT_NUMS = ["log_area", "t"]


# ---------------------------------------------------------------- data
def prepare(d: pd.DataFrame, train: pd.DataFrame) -> pd.DataFrame:
    """Model columns. Small districts (in the training part) are pooled per municipality."""
    d = d.copy()
    counts = train["district_key"].value_counts()
    big = set(counts[counts >= MIN_DISTRICT].index)
    d["district_m"] = np.where(d["district_key"].isin(big), d["district_key"],
                               "other:" + d["municipality_key"].astype(str))
    d["log_area"] = np.log(d["area_m2"])
    d["t"] = (d["date"] - START).dt.days / 30.44
    d["y"] = np.log(d["price_per_m2"])
    if "property_group" in d:
        d["type_stable"] = d["property_group"].replace({"villa": "single_home", "house": "single_home"})
    if "is_share_sale" in d:
        d["is_share_sale"] = d["is_share_sale"].astype(float)
    return d


def as_frame(d: pd.DataFrame, cats: list[str], nums: list[str], levels: dict) -> pd.DataFrame:
    x = d[cats + nums].copy()
    for c in cats:
        x[c] = pd.Categorical(x[c].astype(str), categories=levels[c])
    return x


# ---------------------------------------------------------------- models
def fit_quantiles(x: pd.DataFrame, y: pd.Series) -> dict:
    models = {}
    for q in QUANTILES:
        m = HistGradientBoostingRegressor(loss="quantile", quantile=q, learning_rate=0.05, max_iter=500,
                                          max_leaf_nodes=31, min_samples_leaf=20, l2_regularization=1.0,
                                          categorical_features="from_dtype", early_stopping=False,
                                          random_state=SEED)
        models[q] = m.fit(x, y)
    return models


def predict(models: dict, x: pd.DataFrame, widen: float = 0.0) -> pd.DataFrame:
    p = pd.DataFrame({q: m.predict(x) for q, m in models.items()}, index=x.index)
    lo, mid, hi = p[QUANTILES[0]], p[QUANTILES[1]], p[QUANTILES[2]]
    lo, hi = np.minimum(lo, mid), np.maximum(hi, mid)        # quantile lines can cross
    return pd.DataFrame({"lo": lo - widen, "mid": mid, "hi": hi + widen})


def conformal_widen(models: dict, x: pd.DataFrame, y: pd.Series) -> float:
    """How much to widen (or narrow, if negative) the range so COVER of y fall inside."""
    p = predict(models, x)
    score = np.maximum(p["lo"] - y, y - p["hi"])
    n = len(score)
    return float(np.quantile(score, min(1.0, COVER * (1 + 1 / n)), method="higher"))


def district_median(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
    recent = train[train["date"] >= train["date"].max() - pd.DateOffset(months=24)]
    out = pd.Series(np.nan, index=test.index)
    for keys in (["district_key", "segment"], ["municipality_key", "segment"], ["segment"]):
        g = recent.groupby(keys)["y"].agg(["median", "size"])
        g = g[g["size"] >= 5]["median"]
        m = test[keys].merge(g.rename("m").reset_index(), on=keys, how="left")["m"].to_numpy()
        out = out.fillna(pd.Series(m, index=test.index))
    return out.fillna(train["y"].median())


def hedonic(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
    tr = train.assign(quarter=train["date"].dt.to_period("Q").astype(str))
    last = tr["quarter"].max()
    f = ("y ~ C(quarter) + C(district_m) + C(segment) + C(usage_group) + log_area + I(log_area**2)"
         " + is_share_sale")
    fit = smf.ols(f, data=tr).fit()
    te = test.assign(quarter=last)
    known = te["district_m"].isin(set(tr["district_m"]))
    te.loc[~known, "district_m"] = tr["district_m"].mode()[0]
    return pd.Series(fit.predict(te).to_numpy(), index=test.index)


# ---------------------------------------------------------------- scoring
def score(y: pd.Series, mid: pd.Series, lo: pd.Series | None = None, hi: pd.Series | None = None) -> dict:
    ratio = np.exp(mid - y)                       # estimate / actual price (same size, so = price per m2)
    out = {"sales": len(y), "median_abs_error_pct": round(100 * np.median(np.abs(ratio - 1)), 1),
           "within_10pct": round(100 * np.mean(np.abs(ratio - 1) <= 0.10), 1),
           "within_20pct": round(100 * np.mean(np.abs(ratio - 1) <= 0.20), 1),
           "median_bias_pct": round(100 * (np.median(ratio) - 1), 1)}
    if lo is not None:
        out["inside_80pct_range"] = round(100 * np.mean((y >= lo) & (y <= hi)), 1)
        out["median_range_width_pct"] = round(100 * np.median(np.exp(hi - lo) - 1), 1)
    return out


def run(name: str, d: pd.DataFrame, cats: list[str], nums: list[str], cal_start: pd.Timestamp,
        test_start: pd.Timestamp, by: str | None) -> tuple[list[dict], dict]:
    train_all = d[d["date"] < test_start]
    d = prepare(d, train_all)
    levels = {c: sorted(d[c].astype(str).unique()) for c in cats}
    fit_part = d[d["date"] < cal_start]
    cal = d[(d["date"] >= cal_start) & (d["date"] < test_start)]
    test = d[d["date"] >= test_start]
    train = d[d["date"] < test_start]
    print(f"\n{name}: fit {len(fit_part):,} (to {cal_start.date()}), calibrate {len(cal):,}, "
          f"test {len(test):,} ({test['date'].min().date()} to {test['date'].max().date()})")

    models = fit_quantiles(as_frame(fit_part, cats, nums, levels), fit_part["y"])
    widen = conformal_widen(models, as_frame(cal, cats, nums, levels), cal["y"])
    p = predict(models, as_frame(test, cats, nums, levels), widen)
    base = district_median(train, test)
    preds = {"gradient boosting (ours)": p["mid"], "district median": base}
    if name == "sales":
        preds["hedonic regression"] = hedonic(train, test)
        preds["average of both (test only)"] = (p["mid"] + preds["hedonic regression"]) / 2

    rows = []
    groups = [("all", test.index)] + ([(g, idx) for g, idx in test.groupby(by).groups.items()] if by else [])
    for gname, idx in groups:
        if len(idx) < 30:
            continue
        for method, mid in preds.items():
            extra = (p.loc[idx, "lo"], p.loc[idx, "hi"]) if method.endswith("(ours)") else (None, None)
            rows.append({"model": name, "group": gname, "method": method,
                         **score(test.loc[idx, "y"], mid.loc[idx], *extra)})

    # Final model for the site: all sales, same settings; the range keeps the tested widening.
    final = fit_quantiles(as_frame(d, cats, nums, levels), d["y"])
    meta = {"widen_log": widen, "levels": levels, "cats": cats, "nums": nums, "start": str(START.date()),
            "trained_to": str(d["date"].max().date()), "rows": len(d), "min_district": MIN_DISTRICT,
            "district_m": sorted(set(d["district_m"]))}
    return rows, {"models": final, "meta": meta}


# ---------------------------------------------------------------- comparables
def comparables(s: pd.DataFrame, district_key: str, segment: str, area_m2: float, on: pd.Timestamp,
                k: int = 5, months: int = 24) -> pd.DataFrame:
    """The k registered sales most like the one asked about: same district and
    segment, in the `months` before `on`, nearest in size (log scale)."""
    c = s[(s["district_key"] == district_key) & (s["segment"] == segment)
          & (s["date"] < on) & (s["date"] >= on - pd.DateOffset(months=months))]
    c = c.assign(size_gap=np.abs(np.log(c["area_m2"]) - np.log(area_m2)))
    c = c.drop_duplicates(["date", "area_m2", "property_value_qar"])     # several parcels, one deal
    return c.nsmallest(k, ["size_gap"])[["date", "district_en", "segment", "area_m2", "price_per_m2",
                                         "property_value_qar"]]


def main() -> int:
    s = pd.read_parquet(CLEAN / "sales.parquet")
    s = s[s["in_analysis"]].copy()
    u = pd.read_parquet(CLEAN / "units.parquet")
    u = u[u["in_analysis"]].copy()

    rows_s, sales_model = run("sales", s, SALES_CATS, SALES_NUMS, CAL_START, TEST_START, by="segment")
    rows_f, flat_model = run("flats", u, FLAT_CATS, FLAT_NUMS, FLAT_CAL_START, FLAT_TEST_START, by=None)
    v = pd.DataFrame(rows_s + rows_f)
    v.to_csv(TABLES / "model_sales_validation.csv", index=False)
    print("\ntest results (sales the model never saw; errors on price per m2, so also on price):")
    print(v.to_string(index=False))

    MODELS.mkdir(exist_ok=True)
    joblib.dump(sales_model, MODELS / "sales_price_model.joblib")
    joblib.dump(flat_model, MODELS / "flat_price_model.joblib")
    (MODELS / "README.txt").write_text("Built by src/model_sales.py; not tracked. Rebuild with that script.\n")
    print("\nsaved: models/sales_price_model.joblib, models/flat_price_model.joblib")
    print("range widening (log scale): sales", round(sales_model["meta"]["widen_log"], 3),
          "flats", round(flat_model["meta"]["widen_log"], 3))

    ex = s.sort_values("date").iloc[-1]
    print(f"\nexample comparables for a {ex['segment']} of {ex['area_m2']:.0f} m2 in {ex['district_en']}:")
    print(comparables(s, ex["district_key"], ex["segment"], ex["area_m2"], ex["date"]).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
