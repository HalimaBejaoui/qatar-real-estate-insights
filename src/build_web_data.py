"""Data for the one-page website (web/data.js), built from the pipeline.

What goes in
  - Estimates: the fair-price models at every size where their answer changes, so
    the page gives exactly the model's number; the fair-rent model on a grid of
    sizes (the page interpolates). No model file is shipped.
  - Dots: comparable sales from the open portal only, last 36 months.
  - Game: a random sample of 2026 sales with the estimate of the model that
    was fitted without them (the tested model, not the final one).
  - Headline facts, read from reports/tables.

Never written: single listings, agent or broker details, and any sale that is
only in the publisher's website files. Rents are model estimates, for places with
20 or more listings.

Run:  .venv/Scripts/python -X utf8 src/build_web_data.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_rent as mr  # noqa: E402
import model_sales as ms  # noqa: E402
from listings_pf import clean_pf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CLEAN, TABLES, SITE = ROOT / "data" / "clean", ROOT / "reports" / "tables", ROOT / "site" / "data"
OUT = ROOT / "web" / "data.js"
MONTHS = 36
SEGS = {"land": "land", "home": "single_home"}
MIN_SALES, MIN_LISTINGS = 5, 20
SEED = 2026


# ---------------------------------------------------------------- estimates
def grid(bundle: dict, rows: pd.DataFrame) -> np.ndarray:
    m = bundle["meta"]
    x = ms.as_frame(rows, m["cats"], m["nums"], m["levels"]).astype({c: float for c in m["nums"]})
    p = np.exp(ms.predict(bundle["models"], x, m["widen_log"]))
    return p[["lo", "mid", "hi"]].to_numpy()


def now(bundle: dict) -> float:
    m = bundle["meta"]
    return (pd.Timestamp(m["trained_to"]) - pd.Timestamp(m["start"])).days / 30.44


def sizes(a: pd.Series, n: int) -> np.ndarray:
    lo, hi = a.quantile([.01, .99])
    return np.unique(np.round(np.geomspace(max(lo, 20), hi, n)))


def sales_rows(look: pd.DataFrame, seg: str, area: np.ndarray, bundle: dict, types: pd.Series) -> pd.DataFrame:
    known = set(bundle["meta"]["district_m"])
    r = look.loc[look.index.repeat(len(area))].copy()
    r["log_area"] = np.log(np.tile(area, len(look)))
    r["segment"], r["type_stable"] = seg, types[seg]
    r["usage_group"] = r[f"usage_{seg}"].fillna("residential_villas")
    r["district_m"] = np.where(r["district_key"].isin(known), r["district_key"], "other:" + r["municipality_key"])
    r["t"], r["is_share_sale"] = now(bundle), 0.0
    return r


def flat_rows(fd: pd.DataFrame, area: np.ndarray, bundle: dict) -> pd.DataFrame:
    known = set(bundle["meta"]["district_m"])
    r = fd.loc[fd.index.repeat(len(area))].copy()
    r["log_area"] = np.log(np.tile(area, len(fd)))
    r["district_m"] = np.where(r["district_key"].isin(known), r["district_key"], "other:" + r["municipality_key"])
    r["t"] = now(bundle)
    return r


def steps(bundle: dict, a: pd.Series) -> np.ndarray:
    """Whole-number sizes where the model's answer can change: the estimate for any
    size is the one stored for the first step at or above it."""
    at = len(bundle["meta"]["cats"]) + bundle["meta"]["nums"].index("log_area")
    cut = np.unique(np.concatenate([t[0].nodes["num_threshold"][(t[0].nodes["feature_idx"] == at) & (t[0].nodes["is_leaf"] == 0)]
                                    for m in bundle["models"].values() for t in m._predictors]))
    lo, hi = a.quantile([.01, .99]).round()
    size = np.floor(np.exp(cut) + 1e-9)
    size -= np.log(size) > cut                              # keep only sizes on the left side of the cut
    size = np.unique(size)
    return np.concatenate([[lo], size[(size > lo) & (size < hi)], [hi]])


def ints(a) -> list:
    return np.rint(np.asarray(a, float)).astype(int).tolist()


# ---------------------------------------------------------------- game
def tested_predictions(d: pd.DataFrame, cats, nums, cal_start, test_start) -> pd.DataFrame:
    """The same fit as the published test: nothing after cal_start is learned from."""
    d = ms.prepare(d, d[d["date"] < test_start])
    levels = {c: sorted(d[c].astype(str).unique()) for c in cats}
    fit, test = d[d["date"] < cal_start], d[d["date"] >= test_start].copy()
    models = ms.fit_quantiles(ms.as_frame(fit, cats, nums, levels), fit["y"])
    test["model"] = np.exp(ms.predict(models, ms.as_frame(test, cats, nums, levels))["mid"]) * test["area_m2"]
    return test


def pack(e: np.ndarray, area: np.ndarray) -> list:
    """[size up to, lo, mid, hi, ...] with equal neighbours merged."""
    v = np.rint(e).astype(int)
    keep = np.append((v[1:] != v[:-1]).any(axis=1), True)
    return np.column_stack([area[keep].astype(int), v[keep]]).ravel().tolist()


def job(name: str):
    """The three slow, independent parts; run side by side."""
    if name == "listings":
        return clean_pf()
    f = pd.read_parquet(CLEAN / ("sales.parquet" if name == "sales" else "units.parquet"))
    f = f[f["in_analysis"]].copy()
    if name == "sales":
        return tested_predictions(f, ms.SALES_CATS, ms.SALES_NUMS, ms.CAL_START, ms.TEST_START)
    return tested_predictions(f, ms.FLAT_CATS, ms.FLAT_NUMS, ms.FLAT_CAL_START, ms.FLAT_TEST_START)


def main() -> int:
    t0 = time.time()
    lap = lambda what: print(f"[{time.time() - t0:4.0f}s] {what}")
    os.environ["OMP_NUM_THREADS"] = str(max(1, (os.cpu_count() or 4) // 4))      # shared fairly by the workers
    with ProcessPoolExecutor(3) as pool_:
        ts, tu, pf = pool_.map(job, ["sales", "flats", "listings"])
    lap("test fits and listings ready")
    s = pd.read_parquet(CLEAN / "sales.parquet")
    s = s[s["in_analysis"]].copy()
    u = pd.read_parquet(CLEAN / "units.parquet")
    u = u[u["in_analysis"]].copy()
    look = pd.read_csv(SITE / "sale_districts.csv")
    types = pd.read_csv(SITE / "segment_types.csv").set_index("segment")["type_stable"]
    names = pd.read_csv(ROOT / "data" / "meta" / "districts.csv").drop_duplicates("district_key").set_index("district_key")
    recent = s[s["date"] >= s["date"].max() - pd.DateOffset(months=MONTHS)]
    bs, bf, br = (joblib.load(ROOT / "models" / f"{n}.joblib")
                  for n in ("sales_price_model", "flat_price_model", "rent_model"))
    places: dict[str, dict] = {}
    checks = []

    def place(key, en, ar):
        ar = ar if isinstance(ar, str) else en             # shown with full spelling: the records drop the hamza
        ar = re.sub(r"\bام ", "أم ", re.sub(r"\bابا ", "أبا ", ar)).replace("اسلطة", "السلطة")
        places.setdefault(key, {"en": en, "ar": ar})

    out: dict = {"kinds": {}}
    comp = pd.read_parquet(SITE / "comparables_sales.parquet")
    compf = pd.read_parquet(SITE / "comparables_flats.parquet")

    def dots(c: pd.DataFrame) -> list:
        c = c.drop_duplicates(["date", "area_m2", "property_value_qar"]).sort_values("date")
        return [[int(f"{t:%y%m}"), int(round(a)), int(round(v))]
                for t, a, v in zip(c["date"], c["area_m2"], c["property_value_qar"])]

    # Land and homes
    rng = np.random.default_rng(SEED)
    for kind, seg in SEGS.items():
        lk = look[look[f"n_{seg}"] >= MIN_SALES].reset_index(drop=True)
        area = steps(bs, recent.loc[recent["segment"] == seg, "area_m2"])
        e = grid(bs, sales_rows(lk, seg, area, bs, types)).reshape(len(lk), len(area), 3)
        items = {}
        for i, r in lk.iterrows():
            place(r["district_key"], r["district_en"], r["district_ar"])
            c = comp[(comp["district_key"] == r["district_key"]) & (comp["segment"] == seg)]
            typical = recent[(recent["segment"] == seg) & (recent["district_key"] == r["district_key"])]["area_m2"].median()
            items[r["district_key"]] = {"n": int(r[f"n_{seg}"]), "a": int(round(typical, -1)), "e": pack(e[i], area), "s": dots(c)}
        out["kinds"][kind] = {"lim": ints(area[[0, -1]]), "p": items}
        # how far the interpolated page is from the model itself
        t = lk.sample(400, replace=True, random_state=SEED).reset_index(drop=True)
        a = np.exp(rng.uniform(np.log(area[0]), np.log(area[-1]), 400)).round().clip(area[0], area[-1])
        rows = sales_rows(t, seg, np.array([1.0]), bs, types)
        rows["log_area"] = np.log(a)
        true = grid(bs, rows)[:, 1]
        idx = t["district_key"].map({k: i for i, k in enumerate(lk["district_key"])}).to_numpy()
        page = np.array([e[j, np.searchsorted(area, x), 1] for x, j in zip(a, idx)])
        checks.append((kind, np.median(np.abs(page / true - 1)), np.quantile(np.abs(page / true - 1), .95)))

    # Flats for sale
    fd = pd.read_csv(SITE / "flat_districts.csv")
    fd = fd[fd["n"] >= MIN_SALES].reset_index(drop=True)
    area = steps(bf, u["area_m2"])
    e = grid(bf, flat_rows(fd, area, bf)).reshape(len(fd), len(area), 3)
    items = {}
    for i, r in fd.iterrows():
        k = r["district_key"]
        w = names.loc[k] if k in names.index else None
        place(k, r["district_en"], w["district_ar"] if w is not None else "الدفنة 60" if k == "الدفنه 60" else None)
        items[k] = {"n": int(r["n"]), "a": int(round(u.loc[u["district_key"] == k, "area_m2"].median())),
                    "e": pack(e[i], area), "s": dots(compf[compf["district_key"] == k])}
    out["kinds"]["flat"] = {"lim": ints(area[[0, -1]]), "p": items}

    lap("sale estimates done")
    # Rents
    pf = pf[(pf["purpose"] == "rent") & pf["bedrooms"].notna()].copy()
    rd = pd.read_csv(SITE / "rent_districts.csv")
    known = set(br["meta"]["district_m"])
    gaps = []
    for kind, home, ptype, beds in (("rentflat", "flat", "Apartment", range(0, 5)), ("rentvilla", "villa", "Villa", range(3, 8))):
        h = pf[pf["home"] == home]
        opt, per_bed = {}, {}
        for b in beds:
            q = h[h["bedrooms"] == b]
            per_bed[b] = {"sizes": sizes(q["area_m2"], 24), "a": int(round(q["area_m2"].median(), -1)), "baths": float(q["bathrooms"].median())}
        lk = rd[rd[f"n_{home}"] >= MIN_LISTINGS]
        rows, slots = [], []                                 # one prediction call for all cells: far faster
        for _, r in lk.iterrows():
            k = r["district_key"]
            cnt = h[h["district_key"] == k]["bedrooms"].value_counts()
            use = [b for b in beds if cnt.get(b, 0) >= MIN_SALES]
            if not use:
                continue
            place(k, r["district_en"], r["district_ar"])
            cell = {}
            for b in use:
                a = per_bed[b]["sizes"]
                x = pd.DataFrame({"log_area": np.tile(np.log(a), 2), "furnished": np.repeat(["NO", "YES"], len(a))})
                x["home"], x["property_type"], x["completion"], x["city_area"] = home, ptype, "not stated", r["area_name"]
                x["district_m"] = k if k in known else f"other:{r['area_name']}"
                x["bedrooms"], x["bathrooms"] = float(b), per_bed[b]["baths"]
                x["zone"], x["lat"], x["lon"] = r["zone"], r["lat"], r["lon"]
                y = x.iloc[[0]].copy()                       # plus one random size, to measure the page's error
                y["log_area"] = rng.uniform(np.log(a[0]), np.log(a[-1]))
                rows += [x, y]
                slots.append((cell, b, a, float(y["log_area"].iloc[0])))
            opt[k] = {"n": int(r[f"n_{home}"]), "b": cell}
        g, at = grid(br, pd.concat(rows, ignore_index=True)), 0
        for cell, b, a, x in slots:
            e = g[at:at + 2 * len(a)]
            cell[b] = ints(np.rint(e / 10).ravel() * 10)
            gaps.append(abs(np.interp(x, np.log(a), e[:len(a), 1]) / g[at + 2 * len(a), 1] - 1))
            at += 2 * len(a) + 1
        out["kinds"][kind] = {"beds": {b: {"sizes": ints(v["sizes"]), "a": v["a"]} for b, v in per_bed.items()}, "p": opt}

    checks.append(("rent", np.median(gaps), np.quantile(gaps, .95)))

    lap("rent estimates done")
    # Game: random 2026 sales, never seen by the model that estimates them
    err = lambda d: 100 * np.median(np.abs(d["model"] / d["property_value_qar"] - 1))
    v = pd.read_csv(TABLES / "model_sales_validation.csv").query("group == 'all' and method == 'gradient boosting (ours)'")
    want = v.set_index("model")["median_abs_error_pct"]
    full = 100 * np.median(np.abs(ts["model"] / (ts["price_per_m2"] * ts["area_m2"]) - 1))
    assert abs(full - want["sales"]) < 0.06 and abs(err(tu) - want["flats"]) < 0.06, (full, err(tu), want)
    ts["is_share_sale"] = ts["is_share_sale"].astype(bool)
    pool = []
    for kind, t, hist, n in (("land", ts[ts["segment"] == "land"], s[s["segment"] == "land"], 90),
                             ("home", ts[ts["segment"] == "single_home"], s[s["segment"] == "single_home"], 110),
                             ("flat", tu, u, 50)):
        t = t[(t["source"] == "portal") & t["property_value_qar"].between(4e5, 2e7)]
        if kind != "flat":
            t = t[~t["is_share_sale"]]
        t = t.drop_duplicates(["date", "property_value_qar"], keep=False)
        t = t[t["district_key"].isin(out["kinds"][kind]["p"])]
        before = hist[(hist["date"] < t["date"].min()) & (hist["date"] >= t["date"].min() - pd.DateOffset(months=12))]
        g = before.groupby("district_key")["property_value_qar"].quantile([.25, .75]).unstack()
        g = g[before.groupby("district_key").size() >= 10]
        t = t[t["district_key"].isin(g.index)].sample(n, random_state=SEED)
        for _, r in t.iterrows():
            pool.append([kind, r["district_key"], f"{r['date']:%Y-%m-%d}", int(round(r["area_m2"])), int(round(r["property_value_qar"])),
                         int(round(r["model"], -3)), *(int(round(x, -4)) for x in g.loc[r["district_key"]])])
    gd = pd.DataFrame(pool, columns=["kind", "k", "d", "a", "property_value_qar", "model", "q1", "q3"])
    order = np.random.default_rng(SEED).permutation(len(pool))
    out["game"] = [pool[i] for i in order]

    # Headline facts
    q = pd.read_csv(TABLES / "price_index_quarterly.csv").query("segment == 'all'").reset_index(drop=True)
    mix = pd.read_csv(TABLES / "mix_share_by_year.csv").set_index("year")
    rv = pd.read_csv(TABLES / "model_rent_validation.csv").query("group == 'all' and method == 'gradient boosting (ours)'").iloc[0]
    sv = pd.read_csv(TABLES / "model_sales_validation.csv").query("method == 'gradient boosting (ours)'").set_index(["model", "group"])
    meta = json.loads((SITE / "meta.json").read_text(encoding="utf-8"))
    last = q.iloc[-2]                                            # the latest full quarter
    out["facts"] = {
        "index": [[r["quarter"], round(r["index"], 1), round(r["low"], 1), round(r["high"], 1), round(r["naive_index"], 1)]
                  for _, r in q.iterrows() if r["quarter"] <= last["quarter"]],
        "land": {str(y): round(100 * mix.loc[y, "land"]) for y in (2020, 2026)},
        "homes": {str(y): round(100 * (mix.loc[y, "single_home"] + mix.loc[y, "multi_home"])) for y in (2020, 2026)},
        "err": {"land": sv.loc[("sales", "land"), "median_abs_error_pct"], "home": sv.loc[("sales", "single_home"), "median_abs_error_pct"],
                "flat": sv.loc[("flats", "all"), "median_abs_error_pct"], "rent": rv["median_abs_error_pct"], "sales": sv.loc[("sales", "all"), "median_abs_error_pct"]},
        "held": {"sales": sv.loc[("sales", "all"), "inside_80pct_range"], "flat": sv.loc[("flats", "all"), "inside_80pct_range"], "rent": rv["inside_80pct_range"]},
        "tested": {"sales": int(sv.loc[("sales", "all"), "sales"]), "flat": int(sv.loc[("flats", "all"), "sales"]), "rent": int(rv["listings"])},
        "sales": meta["sales_in_analysis"], "flats": meta["flats_in_analysis"], "listings": meta["rent_listings"],
        "to": meta["sales_to"], "rents_on": meta["pf_captured"], "game_model_err": round(float(err(gd)), 1)}

    # Short ids instead of Arabic keys everywhere
    ids = {k: i for i, k in enumerate(places)}
    out["places"] = [places[k] for k in places]
    for kd in out["kinds"].values():
        kd["p"] = {ids[k]: v for k, v in kd["p"].items()}
    out["game"] = [[g[0], ids[g[1]], *g[2:]] for g in out["game"]]

    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=float)
    OUT.write_text("window.QATAR=" + text + ";\n", encoding="utf-8", newline="\n")
    print(f"web/data.js: {OUT.stat().st_size / 1e6:.2f} MB; {len(places)} places")
    for k in out["kinds"]:
        print(f"  {k}: {len(out['kinds'][k]['p'])} places")
    print(f"tested model reproduced: sales {full:.1f}%, flats {err(tu):.1f}%; game pool model error {err(gd):.1f}%")
    for k, a, b in checks:
        print(f"page vs model, {k}: median gap {a:.2%}, 95% within {b:.2%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
