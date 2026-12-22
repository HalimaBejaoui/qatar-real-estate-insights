"""The one-page website: its data matches the sources, and it shows only what belongs there."""
import json
import re
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB, TABLES = ROOT / "web", ROOT / "reports" / "tables"
D = json.loads((WEB / "data.js").read_text(encoding="utf-8")[len("window.QATAR="):].rstrip().rstrip(";"))
WORDS = (WEB / "words.js").read_text(encoding="utf-8")


def test_headline_numbers_match_the_tables():
    q = pd.read_csv(TABLES / "price_index_quarterly.csv").query("segment == 'all'").set_index("quarter")
    assert D["facts"]["index"][-1][0] == q.index[-2]
    for name, idx, lo, hi, naive in D["facts"]["index"]:
        assert [idx, lo, hi, naive] == [round(q.loc[name, c], 1) for c in ("index", "low", "high", "naive_index")]
    mix = pd.read_csv(TABLES / "mix_share_by_year.csv").set_index("year")["land"]
    assert D["facts"]["land"] == {"2020": round(100 * mix[2020]), "2026": round(100 * mix[2026])}
    v = pd.read_csv(TABLES / "model_sales_validation.csv").query("method == 'gradient boosting (ours)'").set_index(["model", "group"])
    assert D["facts"]["err"]["home"] == v.loc[("sales", "single_home"), "median_abs_error_pct"]
    assert D["facts"]["held"]["sales"] == v.loc[("sales", "all"), "inside_80pct_range"]


@pytest.mark.parametrize("kind,seg", [("land", "land"), ("home", "single_home")])
def test_dots_and_game_are_open_portal_sales(kind, seg):
    if not (ROOT / "data" / "clean" / "sales.parquet").exists():
        pytest.skip("the cleaned tables are rebuilt locally")
    c = pd.read_parquet(ROOT / "data" / "clean" / "sales.parquet")
    c = c[(c["source"] == "portal") & (c["segment"] == seg)]
    key = lambda t, a, v: (t, int(round(a)), int(round(v)))
    dots = {key(int(f"{t:%y%m}"), a, v) for t, a, v in zip(c["date"].dropna(), c.loc[c["date"].notna(), "area_m2"], c.loc[c["date"].notna(), "property_value_qar"])}
    assert all(tuple(d) in dots for p in D["kinds"][kind]["p"].values() for d in p["s"])
    c = c[c["date"].notna()]
    days = {key(f"{t:%Y-%m-%d}", a, v) for t, a, v in zip(c["date"], c["area_m2"], c["property_value_qar"])}
    game = [g for g in D["game"] if g[0] == kind]
    assert game and all((g[2], g[3], g[4]) in days and g[2] >= "2026-01-01" for g in game)


def test_rents_hold_no_single_listings():
    for kind in ("rentflat", "rentvilla"):
        for p in D["kinds"][kind]["p"].values():
            assert set(p) == {"n", "b"} and p["n"] >= 20


def test_page_gives_the_models_own_answer():
    path = ROOT / "models" / "sales_price_model.joblib"
    if not path.exists():
        pytest.skip("models are rebuilt locally")
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    import build_web_data as w
    b = joblib.load(path)
    look = pd.read_csv(ROOT / "site" / "data" / "sale_districts.csv")
    types = pd.read_csv(ROOT / "site" / "data" / "segment_types.csv").set_index("segment")["type_stable"]
    ids = {p["en"]: str(i) for i, p in enumerate(D["places"])}
    rng = np.random.default_rng(1)
    for kind, seg in w.SEGS.items():
        lk = look[look["district_en"].map(ids).isin(D["kinds"][kind]["p"]) & (look[f"n_{seg}"] >= w.MIN_SALES)]
        lk = lk.sample(200, replace=True, random_state=1).reset_index(drop=True)
        lo, hi = D["kinds"][kind]["lim"]
        size = np.where(np.arange(200) % 4 == 0, 600, np.exp(rng.uniform(np.log(lo), np.log(hi), 200)).round()).clip(lo, hi)
        rows = w.sales_rows(lk, seg, np.array([1.0]), b, types)
        rows["log_area"] = np.log(size)
        want = np.rint(w.grid(b, rows))
        for name, m2, e in zip(lk["district_en"], size, want):
            t = np.array(D["kinds"][kind]["p"][ids[name]]["e"]).reshape(-1, 4)
            assert t[np.searchsorted(t[:, 0], m2), 1:].tolist() == e.tolist(), (kind, name, m2)


def test_test_section_states_its_own_error():
    miss = [abs(g[5] / g[4] - 1) for g in D["game"]]
    assert round(100 * float(np.median(miss)), 1) == D["facts"]["game_model_err"] and len(miss) == 250


def test_both_languages_have_the_same_words():
    en, ar = WORDS.split("\n  ar: {")
    keys = lambda t: set(re.findall(r"(?:^|[{,]\s*|\s)([A-Za-z]\w*): (?:\"|\{|\[|b =>)", t))
    assert keys(en) - {"en"} == keys(ar)


def test_no_word_is_missing():
    en, ar = WORDS.split("\n  ar: {")
    used = set(re.findall(r"\bT\.(\w+)", (WEB / "app.js").read_text(encoding="utf-8")))
    used |= set(re.findall(r'data-t="(\w+)"', (WEB / "index.html").read_text(encoding="utf-8")))
    for text in (en, ar):
        assert not [k for k in used if not re.search(rf"(?<!\w){k}: ", text)]
