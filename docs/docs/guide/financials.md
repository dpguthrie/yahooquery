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

## Select fields and periods

`income_statement`, `balance_sheet`, `cash_flow` and `valuation_measures` call `financials` with the corresponding statement. Use `financials(symbols, statement="valuation")` for valuation measures or `statement="all"` for the combined catalog. The default statement is `income_statement`. The four shortcuts check that requested metrics belong to their statement. For fields across statements, use `client.financials(symbols, metrics=["TotalRevenue", "TotalAssets"])`. Custom `metrics` on the general method override its field list. Use the [metric names](../api/metrics.md) from [`yq.financial_metrics()`](discovery.md#explore-names-offline) without frequency prefixes. Unknown names raise `ValueError` before any request.

Valuation defaults to quarterly and other statements default to annual. Frequencies are `annual`, `quarterly`, `monthly` and `trailing`. Monthly observations are available for some valuations. Use `trailing=True` to also request trailing data for eligible fields. Balance sheets represent points in time and have no trailing period. Yahoo may provide only metadata for a field or frequency, which contributes no row. An explicit field ID or period that contradicts the requested series raises a response error for that symbol.

## Choose a table layout

Use `observations.to_pandas()` for a long DataFrame or `observations.to_polars(layout="wide")` for a wide one with the [corresponding extra](frames.md). All three converters accept `layout` as a keyword. The default `"long"` preserves each observation, including separate `reportedValue` and `restatedValue` fields when provided, source IDs and any segment details. For example, Yahoo's `EQIBT_3M` becomes `quarterlyMarketCap` in `metric`.

For financial results, `layout="wide"` puts metrics such as `MarketCap` in columns. Each row identifies a symbol, as-of date, period type, currency and value type (`reportedValue` or `restatedValue`). Missing currencies are preserved. Duplicate cells raise `ValueError`. Use long rows for duplicate observations or segment details. Other results and dotted sections do not support the financial pivot.

Statements and corporate events accept start and end bounds. Corporate events keep their source dates and topics.
