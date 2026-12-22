# Power BI report guide

**Qatar Property Price Index & Fair-Price Checker: executive dashboard**

An executive dashboard on Qatar's registered property sales, from July 2020 to 10 December 2026, with asking rents and gross rental yields from Property Finder listings. It is made for quick reading: one screen per question, a few numbers per page, and every number traceable to its source.

Every title is in English and Arabic.

---

## 1. Open it

1. Install Power BI Desktop (tested on version 2.159, Microsoft Store).
2. Open `powerbi/qatar-real-estate.pbip`.
3. The tables load from `powerbi/data/*.csv`. The folder is the Power Query parameter `DataFolder`. If the project moves, change it under *Transform data → Edit parameters*, then refresh.

The report is a PBIP project: the model is in TMDL (`qatar-real-estate.SemanticModel`) and the report in PBIR (`qatar-real-estate.Report`). Both are plain text, so every change shows in Git.

### Rebuild it

```
.venv/Scripts/python -X utf8 src/build_powerbi.py
```

The script writes the CSV files, the model and the report from the cleaned data.

**Changes made by hand in Power BI Desktop are overwritten by a rebuild.** Copy any hand edit into the script first; the Arabic titles live in `CHART_AR` and `PAGE_AR`.

---

## 2. The five pages

| Page | Question it answers |
|---|---|
| Executive Overview · الملخص التنفيذي | How big was the market this year, and are prices moving? |
| Prices · تحليل الأسعار | What does a m² cost, and where? |
| Money Flows · توزيع حجم التداول | Where did the money go, and what changed from last year? |
| Rents & Yield · الإيجارات والعائد الإيجاري | What do homes rent for, and what is the gross yield? |
| Data & Method · البيانات والمنهجية | Can these numbers be trusted? |

Four of the pages share three filters: **Year** (one year at a time, 2026 by default), **Municipality** and **Property type**. A **Reset** button returns them to the defaults.

Rents & Yield has no filters. Its listings are a single snapshot (17 Dec 2026), not a time series.

### 2.1 Executive Overview

![Executive Overview](../reports/figures/powerbi/1_executive_overview.png)

- **Cards:**
  - value traded (vs last year)
  - deals (vs last year)
  - like-for-like price change (latest quarter and index level)
  - gross rental yield for flats (villas beside it)
- **Value per month vs last year:** columns for this year and last year.
- **Like-for-like price index by type:** all property, land and single homes, with Jul–Sep 2020 = 100. Hover a point to see its change on the same quarter a year earlier.
- **Value by municipality:** hover a bar to see the average deal size.

### 2.2 Prices

![Prices](../reports/figures/powerbi/2_prices.png)

- **Cards:** price change like for like, for all property, land and single homes.
- **Bar charts:** median QAR per m² in the **10 busiest districts** for land and for single homes (last 36 months), and for flats (since August 2025).

### 2.3 Money Flows

![Money Flows](../reports/figures/powerbi/3_money_flows.png)

- **Cards:**
  - value traded
  - share of the top 2 municipalities (their names below)
  - land's share of value (last year below)
- **Change in value vs last year by municipality:** a waterfall on like months, adding up to the total change.
- **Top 10 districts by value:** over the last 36 months.

### 2.4 Rents & Yield

![Rents & Yield](../reports/figures/powerbi/4_rents_and_yield.png)

- **Cards:**
  - gross yield for flats and for villas
  - listings for rent
  - ready homes for sale (the data behind the yields)
- **Gross rental yield by area:** flats and villas side by side.
- **Median monthly rent tables:** by area and bedrooms, one for flats and one for villas. A dash (–) means fewer than 20 listings.

### 2.5 Data & Method

![Data & Method](../reports/figures/powerbi/5_data_and_method.png)

- **Cards:**
  - simple median price change
  - price index after inflation
  - typical error of the sale price estimates
  - typical error of the rent estimates
- **Prices like for like vs the simple median:** why the like-for-like index is the headline.
- **Estimate error on unseen sales and rents:** our model against a simple median.
- **Data completeness vs announced totals:** deals and value.
- **Value per year by type:** land, homes, and buildings and commercial.

---

## 3. KPI catalogue

Figures are for **2026**, all municipalities and all types, with data to 10 Dec 2026. The measure names are as they appear in the model.

| KPI | Definition | 2026 | Measure |
|---|---|---|---|
| Value traded | Sum of registered sale values of land, homes and buildings, QAR bn (flats not included) | 20.0 | `Value Traded (QAR bn)` |
| Value vs last year | Change on **like months** only (see 4.1) | +9.3% (13.07 vs 11.96 bn) | `Value YoY %` |
| Deals | Registered sales of land, homes and buildings (one row per parcel; flats not included) | 5,320 | `Deals` |
| Deals vs last year | Change on like months | +15.4% | `Deals YoY %` |
| Average deal size | Value ÷ deals, QAR m (tooltip) | 3.76 (−5.3%) | `Average Deal Size (QAR m)` |
| Price change, like for like | Hedonic index, latest complete quarter vs the same quarter a year earlier | +4.5% (2026 Q3, index 104.2) | `Price Change YoY % (All Property)` |
| Land price change | Same, land only | +7.2% (index 103.5) | `Price Change YoY % (Land)` |
| Single homes price change | Same, villas and houses | +2.6% (index 104.2) | `Price Change YoY % (Single Homes)` |
| Simple median price change | Median QAR per m², same quarters, not mix-adjusted | +6.8% (index 119.1) | `Simple Median Change YoY %` |
| Price index after inflation | Index ÷ general CPI; the CPI ends Dec 2025 | 86.0 (2025 Q4) | `Index After Inflation (Latest)` |
| Top 2 municipalities' share | Share of value in the two largest municipalities | 64.3% (Doha + Al Rayyan) | `Top 2 Municipalities Share %` |
| Land share of value | Land value ÷ all value | 28.2% (2025: 34.1%) | `Land Share of Value %` |
| Gross rental yield, flats | 12 × median rent per m² ÷ median asking price per m², ready homes | 5.5% | `Gross Yield Flats (All Qatar)` |
| Gross rental yield, villas | Same for villas | 5.9% | `Gross Yield Villas (All Qatar)` |
| Listings for rent | Property Finder rent listings, 17 Dec 2026 | 22,598 | `Rent Listings (All Qatar)` |
| Ready homes for sale | Ready flats and villas listed for sale, 17 Dec 2026 | 5,772 | `Ready Sale Listings (All Qatar)` |
| Sale estimate, typical error | Median error on 2026 sales the model never saw | 14.8% (simple median 16.1%) | `Sale Checker Median Error %` |
| Rent estimate, typical error | Median error on listings in buildings the model never saw | 10.3% (simple median 14.3%) | `Rent Checker Median Error %` |

**Measure count.** The model holds 68 measures in seven display folders:

| Folder | Measures |
|---|---|
| Value | 6 |
| Deals | 5 |
| Prices | 24 |
| Mix and Concentration | 8 |
| Rents and Yield | 12 |
| Data Trust | 6 |
| Labels | 7 |

Every measure has a description.

---

## 4. Rules behind the numbers

### 4.1 Like months

A year-on-year change compares only months whose data is complete in **both** years.

A month counts as incomplete if:
- a working day (Sunday to Thursday) of a week with no weekly report falls in it. This covers runs of missing weeks and single quiet weeks that no holiday explains.
- it is the first month of the data (July 2020) or the last (December 2026).

Eid weeks are real quiet weeks, not gaps.

49 of the 84 months are like months.

For 2026, the comparable months are **Feb and Apr–Sep**, and the header says so: "vs last year on like months Feb, Apr–Sep". Totals for the year still use every month.

### 4.2 Too few months, no percentage

With fewer than **3** comparable months, the report shows no year-on-year percentage. The header then says so. For 2021 it reads "no % change vs last year: only Aug comparable".

A single month chosen on its own is always compared.

### 4.3 Like-for-like index, not the simple median

The headline price measure is a **hedonic index**. It compares like with like by:
- district
- property type
- zoning
- plot size

The simple median price per m² rose 19% (index 119.1), but like-for-like prices rose only 4.2% (104.2). The gap comes from the mix of property types: more homes sold and less land, and homes cost more per m².

The Data & Method page shows both, so the difference is visible.

### 4.4 Top 10, never another number

Ranked charts show the **top 10**. The cut-offs are:

| Chart | Ranked by | Minimum |
|---|---|---|
| Land and single homes | Number of sales, last 36 months | 20 sales |
| Flats | Number of sales, since August 2025 | 20 sales |
| Money Flows districts | Value traded, last 36 months | 20 sales |

### 4.5 Rental yield

**Gross yield** = 12 × median monthly rent per m² ÷ median asking price per m².

- It is computed per area and home type.
- Only **ready** homes for sale are used, because off-plan homes can't be rented yet and would distort the price side.
- An area is shown only with at least **20 rent and 20 sale listings**.
- These are asking prices, before service charges, vacancy and costs.

Gross yield is a market statistic, not an investment return.

### 4.6 Every sale is kept

Sales are summed exactly as registered, per month, municipality and property type. No sale is held back, moved or folded into "other". Sales with extreme prices stay in the totals and are only left out of the index and the models.

The one exception: 1,043 sales carry no date in the source, so they can't be placed in a month or year.

Flats have their own registry series (since August 2025). They appear on the Prices page and are not part of the value and deal totals.

---

## 5. The data and its gaps

| Data | Coverage |
|---|---|
| Registered sales (land, villas, houses, buildings, commercial) | 30,912 dated sales, 5 Jul 2020 to 10 Dec 2026 (plus 1,043 without a date) |
| Registered flat sales | Since 24 Aug 2025 |
| Price index | Quarterly from Jul–Sep 2020; latest complete quarter 2026 Q3 |
| General CPI (index after inflation) | To Dec 2025 |
| Asking rents and prices | Property Finder, single snapshot on 17 Dec 2026 |

### Completeness against announced totals

| Period | Announced deals | Deals in data | Deals % | Announced QAR bn | Data QAR bn | Value % |
|---|---|---|---|---|---|---|
| 2024 | 3,548 | 3,562 | 100.4 | 14.50 | 14.53 | 100.2 |
| 2025 Q1 | not announced | 928 | – | 4.10 | 3.66 | 89.2 |
| 2025 Q2 | 1,311 | 1,318 | 100.5 | 6.03 | 6.20 | 102.8 |
| 2025 Q3 | 1,256 | 1,253 | 99.8 | 4.49 | 4.47 | 99.5 |
| 2025 Q4 | 1,557 | 781 | 50.2 | 6.36 | 3.28 | 51.5 |
| 2025 | 5,154 | 4,280 | 83.0 | 20.98 | 17.60 | 83.9 |

**Why 2025 Q4 is at half.** Six weekly reports were never published: 5 Oct to 1 Nov and 9 to 20 Nov 2025. The like-month rule keeps those months out of every comparison. The index for that quarter still rests on 776 sales.

**Sources:**
- Registered sales: the weekly sales bulletins on the Qatar Open Data Portal (data.gov.qa, CC BY 4.0). Weeks missing from the portal file were filled from the same bulletins on the publisher's website, used for analysis only.
- Inflation: the general CPI from the same portal.
- Listings: Property Finder, 17 Dec 2026. Only medians are published, never a single listing.

---

## 6. The model

| Kind | Tables |
|---|---|
| Fact | Sales Monthly, Price Index |
| Dimension | Date, Municipality, Segment |
| Ready-made tables | District Prices, District Activity, Flats by District, Rents, Rental Yield, Model Accuracy, Coverage |
| Other | Refresh Info (date of the last sale); `_Measures` (all measures) |

**Relationships (7, all single direction):**
- Sales Monthly → Date, Segment, Municipality
- Price Index → Date
- District Prices → Segment, Municipality
- District Activity → Municipality

**Settings:**
- The Date table is a full calendar with month flags (complete, like month).
- Auto date/time is off.
- Model culture is en-US.

---

## 7. Design choices

- **Layout:**
  - Canvas 1280 × 720, with a navy header band and page buttons.
  - Each page has 3–4 cards and 2–4 visuals.
  - Ranked bars run left to right, largest first.
- **Colours:**
  - Navy `#1F3A5F` for "this year" and single series.
  - Amber `#E09F3E` and sky `#5B8DB8` for the other series.
  - Green and red only for up and down in the waterfall.
- **Colour check:** the three series colours pass the colour-blind and normal-vision separation checks. Amber is light on white (2.3:1), so every amber bar carries its value label.
- **Card numbers:** set in Arial bold. Power BI's Segoe UI draws the thousands comma like a dot at that size (5,320 looked like 5.320).
- **Arabic:**
  - Every card, chart and filter title has a professional Arabic line, written as Arabic, not translated word for word.
  - Arabic names of districts and areas appear in tooltips.
  - The Reset button stays in English.

---

## 8. Checks run

- **Number check (21 Dec 2026):** an independent recount from the cleaned sales data, not from `powerbi/data`, compared with live DAX queries. **543 of 543 checks pass.** It covers:
  - every year
  - Doha and land
  - every municipality and month
  - the like-month labels and the few-months rule
  - every district bar (top 10)
  - every yield
  - every flat and villa rent cell
  - the listing counts
  - every accuracy bar and completeness row
- **Model state:** no measure or table is in an error state after loading.
- **Layout:** every visual is on the canvas with no overlaps. Every page was captured and checked: no text cut off, no scroll bars, all 10 bars in each top-10 chart.
- **Not automated:** clicking the slicers and the Reset button. Check them by hand after any change.

---

## 9. Limits

- **Registered sales, not offers:** prices are registered sales, while rents and yields are asking prices from a single day.
- **The index explains about three quarters of the variation** in price per m² (R² 0.74). Single homes vary most: the data has no build quality, age or built-up area.
- **Estimates, not valuations:** estimates come with ranges and are not valuations. Nothing in this report is buy, sell or investment advice.
- **Older supporting data:** the CPI ends in December 2025, so the index after inflation stops there.

*Halima Bejaoui, December 2026*
