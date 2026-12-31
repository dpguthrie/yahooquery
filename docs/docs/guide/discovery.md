# Find instruments and available data

Before comparing investments, identify the exact listing, exchange and currency.
yahooquery can search by company name, ticker or ISIN, and inspect several
catalogs locally without a network request.

## Find and verify listings

```python
import yahooquery as yq

with yq.Client() as client:
    matches = client.lookup("Apple", asset_type="equity", limit=5)
    isin = client.resolve_isin("US0378331005")
    recognized = client.validate("AAPL")
    quotes = client.quotes("AAPL")

print(matches.to_records(allow_partial=True))
print(isin.to_records(allow_partial=True))
print(recognized.data)
print(quotes.data)
```

Select a listing only after checking its venue and currency. An ISIN can match
multiple listings; an instrument may trade as a depositary receipt on a
different exchange. `validate()` reports whether Yahoo recognizes a ticker;
`valid=False` is a successful response, distinct from a request error.

Use `search(query, quotes_count=10, news_count=10, fuzzy=False, research=False)`
for mixed results. Select `result.to_records("quotes")`, `"news"`, or
`"researchReports"` to get rows from the corresponding section. Use
`fuzzy=True` for approximate names. For a currency or pair, search for a symbol
such as `USD` or `EURUSD=X`.

## Explore markets and currencies

```python
with yq.Client() as client:
    currencies = client.currencies()
    exchanges = client.exchanges()
    summary = client.market_summary(market="EUROPE")
    status = client.market_status(market="GB")
    popular = client.trending()
```

Market summaries, currencies, exchanges and trending instruments are returned as
lists. `market_status()` gives the provider's current trading status and hours.
Market-summary groups and market-status region codes differ; see their [reference
entries](../api.md). Country defaults are in `yq.constants.COUNTRIES`. For
historical session labeling, see [dates and trading sessions](../dates.md).

## Explore names offline

You can inspect the installed package without creating a client or sending any requests. Use the same names with `Client` and `AsyncClient`.

```python
import yahooquery as yq

print(yq.financial_metrics("income_statement", query="total revenue"))
print(yq.screen_fields(query="trailing pe"))
print([name for name in yq.predefined_screeners() if "etf" in name])
print(yq.summary_modules())
print(yq.quote_fields())
```

| Function | Return value | How to use it |
| --- | --- | --- |
| `yq.financial_metrics(statement="all", *, query="", frequency=None, template=None)` | Dictionary of canonical names to Yahoo IDs | Pass the names to `metrics`. Choose `all`, `income_statement`, `balance_sheet`, `cash_flow` or `valuation`. |
| `yq.metric_info(metric)` | Dictionary describing one metric | Resolve a name, alias or Yahoo ID and check the unit, frequencies and groups. |
| `yq.metric_parents(metric)` | Dictionary of template codes to parent names or `None` | Find the immediate parent in each applicable layout. |
| `yq.metric_children(metric, *, template)` | Dictionary of direct child names to Yahoo IDs | Pick one layout. An empty dictionary means there are no direct children in that layout. |
| `yq.predefined_screeners()` | Dictionary of screen names to titles | Pass names to `screeners()`. |
| `yq.screen_fields()` | List of field descriptions including units and filters | Find [typed fields](../api/screen-fields.md) by keyword and category. |
| `yq.screen_values("sector")` | Known values and labels | Discover [choices](screening.md#discover-fields-and-choices-offline). |
| `yq.screener_schema(asset_type="equity")` | Dictionary of fields with `kind`, `unit` and `operators` | Choose `equity`, `etf` or `mutualfund`. |
| `yq.screener_fields(asset_type="equity")` | Dictionary of fields to tuples of operators | Build [tuple predicates](screening.md#tuple-criteria) for `screen()`. |
| `yq.summary_modules()` | Tuple of known module names | Pass one or more to `summary()`. |
| `yq.quote_fields()` | Tuple of core field names | Check individual `quotes()` rows for available fields. Yahoo may omit fields or add others. |

Set `frequency` to `annual`, `quarterly`, `monthly` or `trailing` to restrict results to eligible series. Metric search ignores case and whitespace. It matches substrings of names, aliases and Yahoo IDs. An empty query lists every metric in the chosen statement. No matches returns an empty dictionary. An unknown statement raises `ValueError`. These catalogs describe what the package recognizes. Availability depends on the instrument and Yahoo's response.

## Inspect a financial metric

Start with a keyword search, then inspect one match before requesting values.
The helpers run locally, even when your application uses `AsyncClient`.

```python
import yahooquery as yq

matches = yq.financial_metrics(
    "income_statement", query="net interest income", frequency="annual", template="B"
)
print(matches)  # {'NetInterestIncome': 'EQFK8'}
info = yq.metric_info("EQFK8")
print(info["name"], info["unit"])  # NetInterestIncome currency
print(info["parents"])  # {'B': None}
print(yq.metric_children("TotalAssets", template="N"))
# {'TotalCurrentAssets': 'EQGNO', 'TotalNonCurrentAssets': 'EQLPU'}
```

Choose `N` (normal), `B` (bank), `I` (insurance company) or `V` (investment
company). [Check the symbol's layout](filings.md#check-the-layout-for-a-symbol)
before choosing. Omit `template` in a search to include all layouts and
valuation measures. Valuations have no layout, so a template filter excludes
them. Unknown template codes and frequencies raise `ValueError`.

A layout is a display guide. For complete coverage, omit the filter.
If a filtered search misses a metric, [retry without a template](filings.md#check-the-layout-for-a-symbol)
before concluding the metric is unavailable.

All three `metric_*` helpers accept one exact name, alias or Yahoo ID as a
string, ignoring case and whitespace. For example, `"StaffCosts"` and
`"eq0yg"` identify the same row. A partial name or a series ID with a period
suffix raises `ValueError`. Use `financial_metrics(query=...)` for partial matches.

| Key in `metric_info` | How to use it |
| --- | --- |
| `name`, `id`, `aliases` | Pass `name` to `client.financials(symbols, metrics=[info["name"]])`. Keep the Yahoo ID for comparison. The list of accepted aliases can be empty. |
| `statement`, `frequencies` | Choose a statement and an eligible request frequency. Yahoo may omit data for a specific symbol or period. |
| `unit` | Display category of the value. `currency`, `perShare`, `shares` and `ratio` distinguish amounts, amounts per share, counts and ratios. Check the observation's currency and the filing's scale separately. |
| `parents` | Same dictionary as `metric_parents(metric)`. A missing template key means the layout omits the row. A present key with `None` means there is no requestable parent. |
| `sections` | Heading paths keyed by template. When the parent is `None`, check here for a heading. Without a heading the row is at the top level. |

Follow [direct relationships](filings.md#read-the-table-in-either-direction)
one level at a time. Display groups can overlap and cannot establish an
accounting formula. For the same workflow over MCP, use
[search and inspection](mcp.md#search_financial_metrics).

## Find instruments and compare sectors

Use `lookup()` for instrument matches and `search()` for mixed results such as news and quotes. Find the sector and industry keys on a company profile. These keys identify groups, so a company symbol remains a separate column.

```python
import yahooquery as yq

with yq.Client() as client:
    matches = client.lookup("Apple", asset_type="equity", limit=5)
    profile = client.asset_profile("AAPL").data["AAPL"]
    sectors = client.sectors(profile["sectorKey"])
    industries = client.industries(profile["industryKey"])
    ratings = client.analyst_ratings(["AAPL", "MSFT"], limit=3)

print(matches.to_records())
print(sectors.to_records("topCompanies")[:3])
print(industries.to_records("topGrowthCompanies")[:3])
print(ratings.to_records())
```

The rankings cover selected companies. They do not enumerate all constituents. Lookup preserves Yahoo’s rank field. Analyst ratings use a one-based position per symbol sorted by overall score. A score of zero differs from missing coverage. Use `grading_history()` for historical changes and `recommendation_trend()` for aggregate counts.


## Find global economic releases

See [Track market events](events.md#find-global-economic-releases) for economic
release and corporate calendar workflows.

## Subscriber access

See [Research companies](research.md#subscriber-access) for authorized subscriber
methods and limitations.

## Build a custom screen

See [Screen investments](screening.md#build-a-custom-screen) for nested criteria,
limits, sorting and [equity filters](screening.md#equity-filters).

### Equity filters

See the [equity filter reference](screening.md#equity-filters) for exchange, sector, industry, capitalization and volume.

## Narrow a search or calendar

Use `search(query, research=True)` for research listings, `resolve_isin()` to
identify exact listings, and [calendar filters](events.md#filter-earnings-and-economic-events)
to narrow dates and symbols.

## Compare earnings estimates and shares

See [Research companies](research.md#compare-earnings-estimates-and-shares) for
consistent GAAP or non-GAAP basis, estimates and share counts.
