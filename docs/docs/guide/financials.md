# Compare financial statements

Fetch quarterly revenue and earnings per share for two companies. This example uses the base package.

```python
import yahooquery as yq

print(yq.financial_metrics("income_statement", query="revenue"))
with yq.Client() as client:
    observations = client.income_statement(
        ["AAPL", "MSFT"], metrics=["TotalRevenue", "BasicEPS"],
        frequency="quarterly", trailing=True, start="2022-01-01",
    )

rows = observations.to_records()
print(rows[:2])
print(observations.to_records(layout="wide")[:2])
```

Comparing these numbers with an annual report? [Match metrics to filing labels](filings.md),
[find the rows under a subtotal](filings.md#find-a-metrics-group) or
[check how totals add up](filings.md#check-how-totals-add-up).

To discover which rows Yahoo displays for each symbol, see
[financial templates](filings.md#check-the-layout-for-a-symbol).
Use `await client.financial_templates(symbols)` with `AsyncClient`.
Reuse the same result for multiple catalog lookups. Each call to
`financial_templates` asks Yahoo again. Statement methods run independently
and keep their full metric sets unless you supply `metrics`. A layout can
omit rows that Yahoo returns for the symbol.

## Select fields and periods

`income_statement`, `balance_sheet`, `cash_flow` and `valuation_measures` call `financials` with the corresponding statement. Use `financials(symbols, statement="valuation")` for valuation measures or `statement="all"` for the combined catalog. The default statement is `income_statement`. The four shortcuts check that requested metrics belong to their statement. For fields across statements, use `client.financials(symbols, metrics=["TotalRevenue", "TotalAssets"])`. Custom `metrics` on the general method override its field list. Use the [metric names](../api/metrics.md) from [`yq.financial_metrics()`](discovery.md#explore-names-offline) without frequency prefixes. Unknown names raise `ValueError` before any request.

Valuation defaults to quarterly and other statements default to annual. Frequencies are `annual`, `quarterly`, `monthly` and `trailing`. Monthly observations are available for some valuations. Use `trailing=True` to also request trailing data for eligible fields. Balance sheets represent points in time and have no trailing period. Yahoo may provide only metadata for a field or frequency, which contributes no row. An explicit field ID or period that contradicts the requested series raises a response error for that symbol.

## Choose a table layout

Use `observations.to_pandas()` for a long DataFrame or `observations.to_polars(layout="wide")` for a wide one with the [corresponding extra](frames.md). All three converters accept `layout` as a keyword. The default `"long"` preserves each observation, including separate `reportedValue` and `restatedValue` fields when provided, source IDs and any segment details. For example, Yahoo's `EQIBT_3M` becomes `quarterlyMarketCap` in `metric`.

For financial results, `layout="wide"` puts metrics such as `MarketCap` in columns. Each row identifies a symbol, as-of date, period type, currency and value type (`reportedValue` or `restatedValue`). Missing currencies are preserved. Duplicate cells raise `ValueError`. Use long rows for duplicate observations or segment details. Other results and dotted sections do not support the financial pivot.

Statements and corporate events accept start and end bounds. Corporate events keep their source dates and topics.

## Check coverage before comparing periods

Use `yq.financial_metrics(frequency="monthly")` to find eligible valuation metrics. Annual and quarterly requests cover all four catalogs. Income, cash flow and valuations also accept trailing periods. A wholly unsupported primary frequency raises `ValueError` before any request.

Statement methods return a `yq.FinancialResult`. Its `data`, `errors` and conversion methods work like other results. Two additional attributes describe coverage.

- `result.unsupported` lists explicitly selected metric and frequency combinations excluded before requesting data. For example, asking for trailing revenue and assets excludes `trailingTotalAssets`.
- `result.missing` lists eligible series with no observations for each successful symbol. Failed symbols appear in `result.errors`. An empty missing list does not guarantee every quarter is present. Match the actual `asOfDate` and `periodType` for each row. A missing observation is different from a reported zero.

## Compare revenue definitions

Request only the metrics you need to reduce the response size. This example prints annual amounts in the currency shown, without scaling, and keeps the two value columns separate.

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.income_statement(
        "JPM", metrics=["TotalRevenue", "TotalRevenueAsReportedSupplemental"],
        start="2025-01-01", end="2026-01-01",
    )
for row in result.to_records():
    print(row["asOfDate"], row["periodType"], row["metric"], row["currencyCode"],
          row.get("reportedValue"), row.get("restatedValue"))
print(result.missing)
```

For 2025, Yahoo's standard revenue series (`EQT07`) returned USD 181,847 million for JPM. The supplemental series (`EQ2CG`) returned USD 182,447 million, matching total net revenue in [JPMorgan Chase's annual report](https://www.sec.gov/Archives/edgar/data/19617/000162828026023927/annualreport-2025.pdf#page=197). Both observations used `restatedValue`. The metric name describes the measure. The value column indicates the basis. A supplemental value may be absent.

Keep expense signs when calculating totals. For Apple's fiscal year ending September 2025, Yahoo returned USD −220,960 million for `CostOfRevenue`. [Apple's Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm) presents cost of sales as a positive expense of USD 220,960 million. Adding the signed expense to revenue gives gross profit in this example.

`NetIncome` selects income after noncontrolling interests. Use `NetIncomeAvailableToCommonStockholders` for the amount attributable to common shareholders. `OperatingCashFlow` selects the indirect operating cash flow series. For a quarterly comparison with year-to-date figures, compare the same reporting basis and subtract the preceding year-to-date amount within the fiscal year. The client leaves missing values absent.
