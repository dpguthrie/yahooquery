# Screen symbols and search public listings

```python
import yahooquery as yq

with yq.Client() as client:
    leaders = client.screeners(["most_actives", "day_gainers"], limit=10)
    reports = client.reports(report_type="Analyst Report", limit=10)
    ideas = client.trade_ideas(term="Long term", limit=10)
    matches = client.search("Apple").to_records("quotes")

print(leaders.to_records()[:2])
print(matches[:2])
```

- `screeners(screens, limit=25, offset=0)` accepts names or UUIDs. The limit applies to each screen. Tables include screen, rank and symbol. See the [screen catalog](../api/screens.md) or `yq.predefined_screeners()` for known names. Unlisted names are passed through to Yahoo. If Yahoo marks a screen as premium and omits quotes, the screen appears in `result.errors`.
- `reports()` accepts report_type, sector and investment_rating. `trade_ideas()` accepts term, sector and trend. Multiple choices within a field use OR. Different fields use AND. Both take start, end, limit and offset. Public results are listings and may lack subscriber fields. Yahoo controls which filters are available.
- `calendar(kind, start=..., end=..., symbols=None, country_code=None, limit=100, offset=0)` requests earnings, splits, ipo or economic events. Visualization date filters use whole days.
- `search(query, quotes_count=10, news_count=10, fuzzy=False, research=False)` returns a mapping. Select quotes, news or researchReports for a table.
- `currencies()`, `exchanges()`, `market_summary(market=None)` and `trending()` return lists. Country defaults are in `yq.constants.COUNTRIES`.

## Explore names offline

You can inspect the installed package without creating a client or sending any requests. Use the same names with `Client` and `AsyncClient`.

```python
import yahooquery as yq

print(yq.financial_metrics("income_statement", query="total revenue"))
print(yq.screener_fields()["intradayprice"])
print([name for name in yq.predefined_screeners() if "etf" in name])
print(yq.summary_modules())
print(yq.quote_fields())
```

| Function | Return value | How to use it |
| --- | --- | --- |
| `yq.financial_metrics(statement="all", *, query="", frequency=None)` | Dictionary of canonical names to Yahoo IDs | Pass the names to `metrics`. Choose `all`, `income_statement`, `balance_sheet`, `cash_flow` or `valuation`. |
| `yq.predefined_screeners()` | Dictionary of screen names to titles | Pass names to `screeners()`. |
| `yq.screener_schema(asset_type="equity")` | Dictionary of fields with `kind`, `unit` and `operators` | Choose `equity`, `etf` or `mutualfund`. |
| `yq.screener_fields(asset_type="equity")` | Dictionary of fields to tuples of operators | Build [custom predicates](#build-a-custom-screen) for `screen()`. |
| `yq.summary_modules()` | Tuple of known module names | Pass one or more to `summary()`. |
| `yq.quote_fields()` | Tuple of core field names | Check individual `quotes()` rows for available fields. Yahoo may omit fields or add others. |

Set `frequency` to `annual`, `quarterly`, `monthly` or `trailing` to restrict results to eligible series. Metric search ignores case and whitespace. It matches substrings of names, aliases and Yahoo IDs. An empty query lists every metric in the chosen statement. No matches returns an empty dictionary. An unknown statement raises `ValueError`. These catalogs describe what the package recognizes. Availability depends on the instrument and Yahoo's response.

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

```python
import yahooquery as yq

with yq.Client() as client:
    releases = client.calendar("economic", start="2026-12-01", end="2026-12-05")
print(releases.to_records()[:3])
```

This query covers December 1 through 4 in UTC. Rows use `econ_release`, `country_code`, `period` and `startdatetime`. Preserve the units in `after_release_actual`, `consensus_estimate`, `prior_release_actual` and `originally_reported_actual` before comparing them. An unpublished value can be null.

## Subscriber access

Use a session already authorized for the service. The client does not collect passwords or complete verification. Use `premium=True` on financials, corporate_events, insights, reports or trade_ideas. Other subscriber routes are `report(report_id)`, `trade_idea(idea_id)`, `company_360(symbols)`, `technical_events(symbols)`, `portal(symbols)`, `fair_value(symbols)` and `value_analyzer(symbols, drilldown=False)`.

Subscriber responses have not been verified with an entitled account. These routes may have changed. A denied subscriber request never falls back to public listings.

## Build a custom screen

```python
import yahooquery as yq

criteria = (
    "all",
    ("any", ("region", "eq", "us"), ("region", "eq", "ca")),
    ("intradayprice", "between", 10, 50),
)
with yq.Client() as client:
    matches = client.screen(criteria, asset_type="etf", sort_by="intradayprice",
                            descending=False, limit=10, offset=0)
    status = client.market_status(market="GB")
    summary = client.market_summary(market="EUROPE")
print(matches.to_records()[:2])
```

Use `equity`, `etf` or `mutualfund`. The region accepts a lowercase two-letter code and equality only. Price comparisons accept `eq`, `gt`, `gte`, `lt`, `lte` and the two-bound `between` form. Use finite nonnegative numbers in listing currency and put the lower bound first. Groups require at least two children. Use at most 50 nodes including groups and at most five levels. Sort by `ticker` or `intradayprice`. Quotes and rankings may move between page requests.

Use market status for a current snapshot. The region changes which hours Yahoo returns. Its region codes differ from the summary’s market groups. Use [trading sessions](../dates.md) for historical dates.

## Narrow a search or calendar

```python
import yahooquery as yq

async def inspect_listings():
    async with yq.AsyncClient() as client:
        listings = await client.resolve_isin(["US0378331005", "GB0005405286"])
        reports = await client.search("AAPL", research=True)
        earnings = await client.calendar("earnings", symbols=["AAPL", "MSFT"],
                                         start="2025-01-01", end="2026-01-01")
        releases = await client.calendar("economic", country_code="US",
                                         start="2025-01-01", end="2025-02-01")
    return listings.to_records(), reports.to_records("researchReports"), earnings, releases
```

Verify the exchange and currency even for a single candidate. A depositary receipt can have several listings. A search result cannot certify an exact match. For approximate company name searches pass `fuzzy=True` to `search()`. For currency lookup use a code or pair such as `USD` or `EURUSD=X`. The earnings symbol filter replaces the default region. Missing events contribute no rows.

## Compare earnings estimates and shares

```python
import yahooquery as yq

with yq.Client() as client:
    estimates = client.earnings_trend("MSFT", basis="gaap").to_records()
    actuals = client.earning_history("MSFT", basis="gaap").to_records()
    shares = client.shares_outstanding("AAPL", start="2025-01-01", end="2026-01-01")
    notices = client.summary("VZ", "corporateActions")
    targets = client.financial_data("MSFT").to_records()
    weights = client.fund_sector_weightings("SPY")
print([r.get("epsRevisions") for r in estimates])
print(notices.to_records("corporateActions.corporateActions"))
print(targets[0].get("targetMeanPrice"))
```

Use the same basis when comparing actuals with estimates. Omit it for Yahoo’s default. For both bases in one request use `summary()` with `earningsTrendGaap`, `earningsTrendNonGaap`, `earningsHistoryGaap` and `earningsHistoryNonGaap`. Select the `trend` or `history` section within the requested module. The company default can differ from your requested basis.

Compare `earningsEstimate`, `revenueEstimate`, `epsTrend` and `epsRevisions` by `period`. Use industry and index trends for peer context. Retain missing periods. For fund costs and holdings see `fund_profile()` and `fund_top_holdings()`. An announced dividend and a historical distribution describe different events.

Share observations run from the inclusive start to the exclusive end. Each source observation has an index. Counts can repeat or disagree at one instant. They differ from weighted-average shares used for EPS. Keep `TotalRevenue` and `TotalRevenueAsReportedSupplemental` separate because they can differ for financial institutions.

### Equity filters

Combine one or more of these predicates with region and price. All five require `asset_type="equity"`. Use `yq.screener_schema("equity")` to inspect the accepted operators offline. The client rejects incompatible predicates before sending a request.

| Predicate | Value |
| --- | --- |
| `("exchange", "eq", "NMS")` | Yahoo exchange code, 1–10 uppercase letters or digits |
| `("sector", "eq", "Technology")` | Exact Yahoo sector name |
| `("industry", "eq", "Semiconductors")` | Exact Yahoo industry name |
| `("intradaymarketcap", "gt", 1000000000)` | Market capitalization above the threshold in Yahoo's listing units |
| `("dayvolume", "gt", 1000000)` | More than this many shares traded |

Names accept 1–100 printable characters without surrounding whitespace. Numeric thresholds must be finite and nonnegative. Market capitalization thresholds can use different scales across exchanges. In particular, a price quoted in pence can have a returned `marketCap` in pounds. Check the listing currency and units before comparing results.

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.screen(
        ("all", ("region", "eq", "us"), ("sector", "eq", "Technology"),
         ("dayvolume", "gt", 1000000)),
        limit=10, descending=False,
    )
print(result.to_records())
```

When you need several summary modules for the same symbols, call `client.summary(symbols, modules=["price", "assetProfile", "summaryDetail"])` once. This sends one summary request per symbol.
