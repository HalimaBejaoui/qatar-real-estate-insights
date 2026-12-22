# Qatar Property Price Index & Fair-Price Checker

**Is that a fair price?** A website that compares the price of a plot, a home, a flat or a rent in Qatar with real sales and listings, and a Power BI report on the whole market. In English and Arabic.

**[Open the website](https://halimabejaoui.github.io/qatar-real-estate-insights/)**

[![The website: a price is checked against real sales in the same place](reports/figures/website.png)](https://halimabejaoui.github.io/qatar-real-estate-insights/)

> Qatar publishes every registered property sale, parcel by parcel, every week. I wanted to show how to turn open government data into a tool people can trust, and the method works for any Gulf market.

## The main finding

**Property prices in Qatar look 19% higher than in 2020. For similar properties, the rise is about 4%.**

![Simple median against the like-for-like index](reports/figures/index_vs_median.png)

The simple median misleads because the mix of sales changed. In 2020, 61 of every 100 sales were empty land; in 2026, 40 were. Homes cost more per square metre than land, so the median climbs even when no single property gets dearer. The index compares similar properties only: same district, type, zoning and size.

## What is in the project

| Part | What it does | Where |
|---|---|---|
| **Fair-price website** | Enter a place, a size and a price: see the usual range, how far off the price is, and the real sales behind it | [Open it](https://halimabejaoui.github.io/qatar-real-estate-insights/) |
| **Power BI report** | Five pages: overview, prices, money flows, rents and yield, data and method | [`powerbi/`](powerbi/), [guide](docs/PowerBI_Report_Guide.md) |
| **Findings** | Every result, how the data was cleaned, and the limits | [`reports/findings.md`](reports/findings.md) |
| **Code** | From download to website, with tests | [`src/`](src/), [`tests/`](tests/) |

![Power BI report, first page](reports/figures/powerbi/1_executive_overview.png)

## How good are the estimates?

Each model was tested only on sales or listings it had never seen. The error is the median miss: half the estimates are closer than this.

| Estimate | Tested on | Median error | Simple median instead | Range held |
|---|---|---|---|---|
| Sale prices | 5,252 sales of 2026 | **14.8%** | 16.1% | 79.7% |
| Flat prices | 864 sales, July to December 2026 | **16.0%** | 20.5% | 74.4% |
| Monthly rents | 5,846 listings | **10.3%** | 14.3% | 83.3% |

Every estimate comes with a range built to hold 80% of cases. For land alone, the model is no closer than the district median (12.1% for both); what it adds there is the range.

## Problems worth solving

- **Wrong labels.** 14,135 sales of empty land were labelled "Two separate villas" in English, until the publisher fixed it in December 2026. The Arabic label was right all along, so property types come from the Arabic text.
- **A label that changed.** "Villa" almost disappeared from the records in September 2025. The first model read that as homes getting cheaper and came out 15% too low; treating villas and houses as one type fixed it.
- **Missing weeks.** Most weeks absent from the open data file were found in the publisher's own bulletins. Six weeks have no file in either place, so sales in October and November 2025 are incomplete, not falling.

## Limits

- The records do not say how old a home is, how well it is built or how big the building is, so home prices are the hardest to estimate (18.5% median error).
- Rents are asking rents from one day, not signed leases.
- Flat sales are only published from August 2025.
- These are estimates, not valuations, and nothing here is advice to buy, sell or invest.

## Data

- **Registered sales:** 30,333 sales (July 2020 to December 2026) and 2,223 flat sales used in the analysis. Source: official weekly sales bulletins, [Qatar Open Data Portal](https://www.data.gov.qa), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); cleaned and modelled for this project. Weeks missing there come from the same bulletins on the publisher's website and are used in the analysis only.
- **Rents:** 22,598 listings. Source: Property Finder listings, 17 December 2026. The listings file is not published; only medians and model estimates are.

## Run it

To see the results, open the [website](https://halimabejaoui.github.io/qatar-real-estate-insights/). For the report, open `powerbi/qatar-real-estate.pbip` in Power BI Desktop, set the `DataFolder` parameter to your `powerbi/data` folder, then refresh.

To rebuild from the start (Python 3.14):

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/python src/collect.py                     # download the open data
.venv/Scripts/python -X utf8 src/collect_bulletins.py   # weekly bulletins for the missing weeks
.venv/Scripts/python -X utf8 src/collect_open.py        # zones, places and context series
.venv/Scripts/python -X utf8 src/clean.py
.venv/Scripts/python -X utf8 src/explore.py             # index and market tables
.venv/Scripts/python -X utf8 src/model_sales.py
.venv/Scripts/python -X utf8 src/recheck.py             # recompute the headline numbers a second way
```

---

Built by **Halima Bejaoui**, data analyst · [LinkedIn](https://www.linkedin.com/in/bejaoui-halima)
