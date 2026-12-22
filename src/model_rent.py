"""Fair-rent model from asking rents: a monthly rent with an 80% range.

Data: Property Finder residential rent listings captured 17 Dec 2026 (slim
copy from listings_pf.py), cleaned by listings_pf.clean_pf
(repeats, plausible ranges, robust outliers). Asking rents, not signed leases:
the estimate is "what similar homes are advertised for", and is labelled so.

Model: gradient boosting with 10%, 50% and 90% quantiles on log monthly rent,
from home type, bedrooms, bathrooms, size, furnishing, completion, district,
zone, city and map position. The range is conformalized to cover 80%.

Test: listings are split by building or sub-community (location name), so no
building is in both the learning and the test part (60% fit, 20% calibrate,
20% test). Compared with a simple median of the same district, home type and
bedrooms (else city).

Writes reports/tables/model_rent_validation.csv and models/rent_model.joblib.

Run:  .venv/Scripts/python -X utf8 src/model_rent.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from listings_pf import clean_pf  # noqa: E402
from model_sales import MODELS, TABLES, conformal_widen, fit_quantiles, predict, score  # noqa: E402

MIN_DISTRICT = 10
SEED = 0
CATS = ["home", "property_type", "furnished", "completion", "city_area", "district_m"]
NUMS = ["bedrooms", "bathrooms", "log_area", "zone", "lat", "lon"]


def prepare(d: pd.DataFrame, train: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    counts = train["district_key"].value_counts()
    big = set(counts[counts >= MIN_DISTRICT].index)
    d["district_m"] = np.where(d["district_key"].isin(big), d["district_key"], "other:" + d["area_name"])
    d["city_area"] = d["area_name"]
    d["completion"] = d["completion_status"].fillna("not stated")
    d["furnished"] = d["furnished"].fillna("not stated")
    d["log_area"] = np.log(d["area_m2"])
    d["y"] = np.log(d["price_qar"])
    return d


def frame(d: pd.DataFrame, levels: dict) -> pd.DataFrame:
    x = d[CATS + NUMS].copy()
    for c in CATS:
        x[c] = pd.Categorical(x[c].astype(str), categories=levels[c])
    return x.astype({c: float for c in NUMS})


def simple_median(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
    out = pd.Series(np.nan, index=test.index)
    for keys in (["district_key", "home", "bedrooms"], ["area_name", "home", "bedrooms"], ["home", "bedrooms"]):
        g = train.groupby(keys)["y"].agg(["median", "size"])
        g = g[g["size"] >= 5]["median"]
        m = test[keys].merge(g.rename("m").reset_index(), on=keys, how="left")["m"].to_numpy()
        out = out.fillna(pd.Series(m, index=test.index))
    return out.fillna(train["y"].median())


def main() -> int:
    d = clean_pf()
    d = d[d["purpose"] == "rent"].copy()
    d = d[d["bedrooms"].notna()].copy()
    groups = d["location_name"].fillna(d["location_path"])
    print(f"rent listings for the model: {len(d):,} in {groups.nunique():,} buildings or sub-communities")

    gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=SEED)
    rest_i, test_i = next(gss.split(d, groups=groups))
    rest, test = d.iloc[rest_i], d.iloc[test_i]
    fit_i, cal_i = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=SEED)
                        .split(rest, groups=groups.iloc[rest_i]))
    fit_part, cal = rest.iloc[fit_i], rest.iloc[cal_i]

    fit_part, cal, test = (prepare(x, fit_part) for x in (fit_part, cal, test))
    full = prepare(d, d)
    levels = {c: sorted(pd.concat([fit_part, cal, test, full])[c].astype(str).unique()) for c in CATS}
    print(f"fit {len(fit_part):,}, calibrate {len(cal):,}, test {len(test):,} (no building in two parts)")

    models = fit_quantiles(frame(fit_part, levels), fit_part["y"])
    widen = conformal_widen(models, frame(cal, levels), cal["y"])
    p = predict(models, frame(test, levels), widen)
    base = simple_median(fit_part, test)

    rows = []
    sets = [("all", test.index)] + [(f"{h}, {int(b) if b < 5 else '5+'} bed", idx)
                                    for (h, b), idx in test.assign(b=test["bedrooms"].clip(upper=5))
                                    .groupby(["home", "b"]).groups.items()]
    sets += [(a, idx) for a, idx in test.groupby("area_name").groups.items()]
    for name, idx in sets:
        if len(idx) < 50:
            continue
        rows.append({"group": name, "method": "gradient boosting (ours)",
                     **score(test.loc[idx, "y"], p.loc[idx, "mid"], p.loc[idx, "lo"], p.loc[idx, "hi"])})
        rows.append({"group": name, "method": "simple median", **score(test.loc[idx, "y"], base.loc[idx])})
    v = pd.DataFrame(rows).rename(columns={"sales": "listings"})
    v.to_csv(TABLES / "model_rent_validation.csv", index=False)
    print("\ntest results (buildings the model never saw; errors on monthly asking rent):")
    print(v.to_string(index=False))

    final = fit_quantiles(frame(full, levels), full["y"])
    meta = {"widen_log": widen, "levels": levels, "cats": CATS, "nums": NUMS, "rows": len(full),
            "source": "Property Finder asking rents, captured 2026-12-17", "min_district": MIN_DISTRICT,
            "district_m": sorted(set(full["district_m"]))}
    MODELS.mkdir(exist_ok=True)
    joblib.dump({"models": final, "meta": meta}, MODELS / "rent_model.joblib")
    print(f"\nsaved: models/rent_model.joblib (range widening, log scale: {widen:.3f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
