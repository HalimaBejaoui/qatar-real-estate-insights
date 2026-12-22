# Findings: Qatar property sales, July 2020 to December 2026

Updated 17 December 2026 (portal data pulled 16 December, weekly bulletins to 10 December). Every number below comes from `src/explore.py` and is recomputed a second way by `src/recheck.py` (21 of 21 checks pass), except where marked *(inspection)*.

Source: official weekly sales bulletins and official statistics tables, Qatar Open Data Portal (data.gov.qa), CC BY 4.0. The sales and price numbers use 34 of the 84 portal datasets now collected, all listed with checksums in `data/meta/sources.csv`. Weeks missing from the portal file are filled from the same bulletins on the publisher's website; those files are used for analysis only and are not republished.

## The data, and what had to be fixed first

- **31,955 registered sales** of land, villas, houses and buildings (5 Jul 2020 to 10 Dec 2026), plus **2,227 flat sales** (24 Aug 2025 to 10 Dec 2026). Of these, 1,391 sales and 510 flat sales come from the publisher's own weekly files for weeks the portal file is missing (January to December 2026).
- **The published data gets revised.** Between the 15 and 16 December pulls, the publisher fixed the English labels, removed 84 repeated rows and added 121 late sales. Every pull of the sales files is now kept as a dated copy.
- **Property types come from the Arabic label.** Until 16 December, 14,135 empty-land sales (أرض فضاء) carried the English label "Two separate villas" *(15 Dec pull)*. The Arabic label was right all along, so types here come from it: 191 free-text spellings, grouped by tested rules (`src/labels.py`, `data/meta/type_mapping.csv`).
- **The labels changed in September 2025.** Before 1 Sep 2025 there are 2,902 sales labelled villa (فيلا); after it, 29. Almost every home is now labelled "dwelling" (مسكن). Villa and house can't be compared across that date, so they are merged into one *single home* segment.
- **A shared transaction number doesn't mean a shared price.** 1,447 transaction numbers cover several parcels, often with the same price on each row. I tested whether that price was one total for all the plots *(15 Dec pull)*: it wasn't. For 1,188 of 1,230 testable cases, each row's own price per m² matches single-plot sales of the same type, district and year (median error 0.096, the same as ordinary sales at 0.103). The "one total" reading is far off (0.774). Each row is one parcel sale.
- **Resales are too rare for a repeat-sales index** *(inspection)*. Only 544 of 28,961 dated parcels sold more than once (median gap 86 days). The index is hedonic instead: it compares like with like by district, segment, zoning and size.
- **Quiet weeks are not all missing data.** Of 336 weeks, 22 have no sales. 10 low weeks fall on Eid holidays (all 13 Eid dates match the Umm al-Qura calendar, and the sales show no registrations on the working days around them), and 8 are single unexplained quiet weeks. 6 weeks are still missing (5 Oct to 1 Nov and 9 to 20 Nov 2025): the publisher's archive has no files for them. Charts show missing weeks as gaps, never as dips.
- **The data covers the official totals.** Against the officially announced deal counts *(press reports, sources in `data/meta/official_totals.csv`)*: 2024 **100.4%** (3,562 of 3,548), Apr to Jun 2025 100.5%, Jul to Sep 2025 99.8%. Oct to Dec 2025 has 50.2%, because of the 6 missing weeks. The published counts are parcel rows of sales, with flats reported separately.
- **Two sources agree, and one corrects the other.** 4,272 sales appear in both the portal file and the publisher's weekly files: values match on 99.98% and sizes on 100%. Their English labels give the same property type as the Arabic ones on 98.3%. For flats, 73 portal rows (49 transactions, weeks of 14 Dec 2025 and 15 Feb 2026) have sizes shifted by one row; the weekly file has the right sizes (its price per m² fits them on every row), so those are used.
- 1,043 sales have no date and 532 have extreme prices (robust z above 4 within segment and municipality). They are flagged, not deleted. **30,333 sales are used in the analysis.**

## What the data says

1. **Like-for-like prices barely moved; the simple median says they rose 19%.** With Jul to Sep 2020 = 100, the hedonic index for all property stood at **104.2** in Jul to Sep 2026 (95% range 102.0 to 106.3). The simple median price per m² stood at **119.1**. At the end of 2024 the gap was widest: the median said **116.6** while the index said **97.1**. (Oct to Dec 2026 is not complete yet: data runs to 10 December.)
2. **The reason is the mix.** Land was 61.1% of sales in 2020 and 39.9% in 2026. Single homes went from 31.8% to 50.8%. Homes cost more per m² than land, so the median rises when more homes sell, even if no home gets dearer.
3. **After inflation, prices fell.** Adjusted by the general CPI, the index was **86.0** at the end of 2025 (the CPI series stops at December 2025). That's roughly a 14% fall in real terms since mid-2020.
4. **Land dipped, then recovered.** The land index hit **94.4** at the end of 2023 (92.5 to 96.3) and reached **103.5** in Jul to Sep 2026 (101.2 to 105.8).
5. **Less money is changing hands.** The value of sales (the share actually sold) fell from **25.7 bn QAR** in 2021 to **14.5 bn** in 2024, then rose to **17.6 bn** in 2025.
6. **Flats: The Pearl is the dearest per m², Lusail the busiest.** Lusail (district 69): 705 sales, median **11,599 QAR/m²**, median size 97 m². The Pearl Island: 654 sales, median **13,162 QAR/m²**, median size 148 m².
7. **New supply slowed.** New-building permits across the eight municipalities fell to **2,982** in 2023, the lowest since the series starts in 2016 (4,641 in 2021). Permit and completion data stop at 2023.
8. **Land by district (simple medians, 2021 vs 2025, at least 30 sales each year):** Al Wakra **+26%**, Umm Garn +15%, Al Khor +12%, Al Ruwais **−7%**. These are not mix-adjusted yet.

## Limits

- The index explains about three quarters of the variation in log price per m² (R² 0.738, in sample). That is not a forecast test; the fair-price model below is tested on later months it never saw.
- Supporting data ends early: permits and completions in 2023, the CPI in 2025, zone population in 2019. Comparisons with sales only work where the years overlap.
- Zone links: 89.7% of sales get a zone, mostly from the official PSA district boundaries (same name in the same municipality). Where the boundaries know the district, the zone agrees on 99.95% of sales. Five large districts (Al Thumama, Muaither, New Slata, Izghawa, Nuaija) span several zones and stay unlinked.
- Oct to Dec 2025 holds about half of that quarter's sales. Prices for it are still estimated from 776 sales; counts and values for it should use the officially announced total.
- Coverage against announced deal counts is checked for 2024 and for April to December 2025 only. "The market" means the sales published in the bulletins.

## Fair-price and fair-rent models (17 December 2026)

Both models give an estimate and an 80% range, and both are tested only on data they never learned from. Results: `reports/tables/model_sales_validation.csv`, `model_rent_validation.csv`; code: `src/model_sales.py`, `src/model_rent.py`.

- **Sale prices.** Learned from sales up to June 2025, range set on July to December 2025, tested on all **5,252 sales of 2026**. Median error **14.8%** on price, against 16.1% for the district median and 16.0% for the hedonic regression. The 80% range held **79.7%** of the 2026 sales. Error by type: land 12.1%, multiple homes 12.6%, single homes 18.5%, residential buildings 25.5%, commercial 27.9%. Single homes vary more because the data has no build quality, age or built-up area.
- **A label change can fool a model.** In the first test, 2026 single homes came out 15% too cheap: the bulletins stopped using "villa" in September 2025, so the model read the new label as a cheaper home. Treating villa and house as one type fixed it (bias now −4.7%).
- **Flats.** Tested on 864 flat sales from July to December 2026: median error **16.0%** (district median 20.5%); the 80% range held 74.4%, a little short, from a short series (flats start in August 2025).
- **Rents** *(asking rents, Source: Property Finder listings, 17 Dec 2026; the listings file itself is not published)*. 22,598 listings; tested on **5,846 listings in buildings the model never saw**. Median error **10.3%** against 14.3% for the median of the same district, type and bedrooms; half the estimates are within 10%. The 80% range held 83.3%. Lusail 8.1%, The Pearl 9.0%, Doha 11.5%.
- **Not tried yet:** averaging the model with the regression improves land (10.3% instead of 12.1%) but not homes; it is recorded in the table, not used.
- These are estimates with ranges, not valuations or advice. A sale price comes from registered deals; a rent estimate says what similar homes are advertised for.
