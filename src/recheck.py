"""Recompute the headline numbers a second, independent way and compare.

explore.py uses pandas and statsmodels. This script uses DuckDB SQL (straight on the
raw CSV files where it can) and a plain numpy least-squares fit, so a mistake in one
path shows up as a FAIL here.

Run:  .venv/Scripts/python -X utf8 src/recheck.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW, CLEAN, TABLES = ROOT / "data" / "raw", ROOT / "data" / "clean", ROOT / "reports" / "tables"
SALES_CSV = (RAW / "weekly-real-estates-sales-bulletin.csv").as_posix()
UNITS_CSV = (RAW / "weekly-residential-units-sales-bulletin.csv").as_posix()
SALES_PQ = (CLEAN / "sales.parquet").as_posix()

results: list[tuple[str, float, float, bool]] = []


def check(name: str, got: float, expected: float, tol: float = 0.0) -> None:
    ok = abs(float(got) - float(expected)) <= tol
    results.append((name, got, expected, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name:<58} recheck={got:,.2f}  explore={expected:,.2f}")


def q(con, sql: str):
    return con.execute(sql).fetchall()


def main() -> int:
    con = duckdb.connect()
    con.execute(f"""CREATE VIEW raw AS SELECT * FROM read_csv('{SALES_CSV}', header=true, all_varchar=true)""")
    con.execute(f"""CREATE VIEW dedup AS SELECT * FROM raw QUALIFY row_number() OVER
                    (PARTITION BY encrypted_transaction_number, encrypted_parcel_number ORDER BY 1) = 1""")
    con.execute(f"CREATE VIEW s AS SELECT * FROM read_parquet('{SALES_PQ}')")

    # --- raw-file facts
    facts = pd.read_csv(TABLES / "headline_facts.csv").set_index("fact")["value"]
    check("raw rows", q(con, "SELECT count(*) FROM raw")[0][0], facts["raw_rows"])
    log = pd.read_csv(ROOT / "data" / "meta" / "cleaning_log.csv").set_index("step")["rows"]
    check("repeats removed", q(con, "SELECT count(*) FROM raw")[0][0] - q(con, "SELECT count(*) FROM dedup")[0][0],
          log["sales: repeats removed"])
    check("rows with no date (after repeats removed)",
          q(con, "SELECT count(*) FROM dedup WHERE registration_date IS NULL OR registration_date = ''")[0][0],
          log["sales: no date (flagged)"])
    # Label switch: rows labelled villa (فيلا exactly) before / after 1 Sep 2025, from the raw file.
    before, after = q(con, """SELECT count(*) FILTER (WHERE registration_date < '2025-09-01'),
                                     count(*) FILTER (WHERE registration_date >= '2025-09-01')
                              FROM dedup WHERE nw_l_qr = 'فيلا'""")[0]
    print(f"INFO  'فيلا' rows before 1 Sep 2025: {before}, from 1 Sep 2025: {after}")
    # Empty land labelled "Two separate villas" in English, from the raw file.
    check("empty land with English label 'Two separate villas' (raw)",
          q(con, "SELECT count(*) FROM raw WHERE nw_l_qr = 'أرض فضاء' AND property_type = 'Two separate villas'")[0][0],
          facts["empty_land_labelled_two_separate_villas"])

    # --- mix shares (SQL on the cleaned table)
    mix = pd.read_csv(TABLES / "mix_share_by_year.csv").set_index("year")
    for year in (2020, 2026):
        land_share = q(con, f"""SELECT avg(CASE WHEN segment = 'land' THEN 1 ELSE 0 END)
                               FROM s WHERE in_analysis AND year(date) = {year}""")[0][0]
        check(f"land share of sales {year}", 100 * land_share, 100 * mix.loc[year, "land"], 0.05)

    # --- naive median index (SQL)
    idx = pd.read_csv(TABLES / "price_index_quarterly.csv")
    for seg, where in (("all", "TRUE"), ("land", "segment = 'land'")):
        med = dict(q(con, f"""SELECT year(date) || 'Q' || quarter(date) AS qq, median(price_per_m2)
                              FROM s WHERE in_analysis AND {where} GROUP BY qq"""))
        for qq in ("2024Q4", "2026Q3"):
            exp = idx.loc[(idx.segment == seg) & (idx.quarter == qq), "naive_index"].iloc[0]
            check(f"naive median index {seg} {qq}", 100 * med[qq] / med["2020Q3"], exp, 0.05)

    # --- hedonic index, refit with numpy least squares (no statsmodels / formulas)
    d = con.execute("""SELECT year(date) || 'Q' || quarter(date) AS qq, district_key, segment, usage_group,
                              ln(price_per_m2) AS y, ln(area_m2) AS la, is_share_sale::INT AS sh
                       FROM s WHERE in_analysis""").df()
    X = pd.concat([
        pd.Series(1.0, index=d.index, name="const"),
        pd.get_dummies(d["qq"], prefix="q", dtype=float).drop(columns="q_2020Q3"),
        pd.get_dummies(d["district_key"], prefix="d", dtype=float).iloc[:, 1:],
        pd.get_dummies(d["segment"], prefix="s", dtype=float).iloc[:, 1:],
        pd.get_dummies(d["usage_group"], prefix="u", dtype=float).iloc[:, 1:],
        d[["la"]], (d["la"] ** 2).rename("la2"), d[["sh"]].astype(float),
    ], axis=1)
    beta, *_ = np.linalg.lstsq(X.to_numpy(), d["y"].to_numpy(), rcond=None)
    coef = dict(zip(X.columns, beta))
    for qq in ("2024Q4", "2025Q4", "2026Q3"):
        exp = idx.loc[(idx.segment == "all") & (idx.quarter == qq), "index"].iloc[0]
        check(f"hedonic index all {qq} (numpy refit)", 100 * np.exp(coef[f"q_{qq}"]), exp, 0.05)

    # --- real index: CPI general straight from the raw CSV
    cpi = con.execute(f"""SELECT year, month, cpi_index FROM read_csv('{(RAW / 'consumer-price-index-cpi-by-expenditure-group-monthly.csv').as_posix()}')
                          WHERE group_code = 0""").df()
    cpi["qq"] = pd.to_datetime(cpi["year"].astype(str) + "-" + cpi["month"], format="%Y-%b").dt.to_period("Q").astype(str)
    cq = cpi.groupby("qq")["cpi_index"].mean()
    nominal = idx.loc[(idx.segment == "all") & (idx.quarter == "2025Q4"), "index"].iloc[0]
    exp = idx.loc[(idx.segment == "all") & (idx.quarter == "2025Q4"), "real_index"].iloc[0]
    check("real index all 2025Q4", nominal / (cq["2025Q4"] / cq["2020Q3"]), exp, 0.05)

    # --- publisher's additions, from the raw XLSX files (own reader, SQL for the matching)
    sales_x, units_x = [], []
    for f in sorted((RAW / "bulletins").rglob("*.xlsx")):
        try:
            x = pd.read_excel(f)
        except Exception:  # noqa: BLE001
            continue
        x.columns = [str(c).strip() for c in x.columns]
        if "Encrypted Parcel Number" in x.columns:
            sales_x.append(x[["Encrypted Transaction Number", "Encrypted Parcel Number"]].set_axis(["t", "p"], axis=1))
        elif "Reference Parcel Number" in x.columns:
            units_x.append(x[["Reference Transaction Number", "Reference Parcel Number", "District Name",
                              "Area Square Meters", "Property Value"]].set_axis(["t", "p", "district", "area", "value"], axis=1))
    con.register("own_sales", pd.concat(sales_x).dropna())
    con.register("own_units_all", pd.concat(units_x).dropna(subset=["t", "p"]))
    check("publisher's sales added (not in portal file)",
          q(con, """SELECT count(*) FROM (SELECT DISTINCT t, p FROM own_sales) m
                    WHERE NOT EXISTS (SELECT 1 FROM dedup d WHERE d.encrypted_transaction_number = m.t
                                      AND d.encrypted_parcel_number = m.p)""")[0][0],
          log["bulletin files: sales added"])
    con.execute("""CREATE VIEW own_units AS
                   SELECT *, row_number() OVER (PARTITION BY t, p, value ORDER BY area) - 1 AS n FROM
                   (SELECT DISTINCT t, p, trim(district) AS district, round(area::DOUBLE, 2) AS area, value::DOUBLE AS value
                    FROM own_units_all)""")
    con.execute(f"""CREATE VIEW portu AS
                    SELECT encrypted_transaction_number AS t, encrypted_parcel_number AS p, trim(district_name) AS district,
                           area_square_meters::DOUBLE AS area, property_value::DOUBLE AS value,
                           row_number() OVER (PARTITION BY encrypted_transaction_number, encrypted_parcel_number,
                                              property_value ORDER BY area_square_meters::DOUBLE) - 1 AS n
                    FROM read_csv('{UNITS_CSV}', header=true, all_varchar=true)""")
    # Within a transaction the portal sizes can be shifted; match flats on (t, p, value) and the
    # publisher's size, counting copies in the same order as clean.py (n-th copy).
    con.execute("""CREATE VIEW flats AS
                   SELECT a.t, a.p, a.district, coalesce(m.area, a.area) AS area, a.value,
                          (m.area IS NOT NULL AND abs(m.area - a.area) > 0.01) AS corrected
                   FROM (SELECT *, row_number() OVER (PARTITION BY t, p, value ORDER BY area) - 1 AS k FROM portu) a
                   LEFT JOIN (SELECT *, row_number() OVER (PARTITION BY t, p, value ORDER BY area) - 1 AS k FROM own_units) m
                     ON a.t = m.t AND a.p = m.p AND a.value = m.value AND a.k = m.k
                   UNION ALL
                   SELECT m.t, m.p, m.district, m.area, m.value, FALSE FROM own_units m
                   WHERE NOT EXISTS (SELECT 1 FROM portu a WHERE a.t = m.t AND a.p = m.p AND a.value = m.value)""")
    print(f"INFO  flats sizes corrected (recheck): {q(con, 'SELECT count(*) FROM flats WHERE corrected')[0][0]}, "
          f"clean.py: {log['units: size corrected']}")

    # --- flats medians, with the outliers clean.py flagged left out
    units_pq = (CLEAN / "units.parquet").as_posix()
    flats = pd.read_csv(TABLES / "flats_by_district.csv").set_index("district_en")
    for dist in ("The Pearl Island", "Lusail 69"):
        got = q(con, f"""SELECT median(f.value / f.area) FROM flats f
                         WHERE f.district = '{dist}' AND NOT EXISTS (
                               SELECT 1 FROM read_parquet('{units_pq}') o
                               WHERE NOT o.in_analysis AND o.transaction_id = f.t AND o.parcel_id = f.p
                                 AND abs(o.area_m2 - f.area) < 0.005 AND abs(o.property_value_qar - f.value) < 0.5)""")[0][0]
        check(f"flats median price per m2, {dist}", got, flats.loc[dist, "median_ppm2"], 1.0)

    # --- value that changed hands, from the raw file
    vol = pd.read_csv(TABLES / "volume_value_yearly.csv").set_index("date")
    for year in (2021, 2024, 2025):
        got = q(con, f"""SELECT sum(share_value::DOUBLE) / 1e9 FROM dedup
                         WHERE registration_date LIKE '{year}-%'""")[0][0]
        check(f"value changed hands {year} (bn QAR)", got, vol.loc[year, "value_changed_hands_bn"], 0.01)

    # --- permits 2023, from the raw municipality files
    files = [f.as_posix() for f in RAW.glob("building-permits-issued-by-type-of-permit-and-month-*.csv")]
    got = q(con, f"""SELECT sum(number::DOUBLE) FROM read_csv({files}, union_by_name=true)
                     WHERE year = 2023 AND lower(trim(type_of_permit)) = 'new building'""")[0][0]
    sup = pd.read_csv(TABLES / "supply_vs_sales_yearly.csv").set_index("year")
    check("new-building permits 2023", got, sup.loc[2023, "permits"])

    fails = [r for r in results if not r[3]]
    print(f"\n{len(results) - len(fails)} of {len(results)} checks pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
