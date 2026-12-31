# Screen investments

Use a screen to find symbols before retrieving their history, financials or
quotes. A screen describes current matches. Historical prices for those
symbols do not tell you which companies qualified in the past.

## Build a custom screen

Find US technology listings with market capitalization above 10 billion,
positive trailing P/E below 25, one-year revenue growth above 15% and
return on equity above 20%. Request company names and currencies alongside
the fields used for filtering and ranking.

```python
import yahooquery as yq

E = yq.Equity
growth = yq.Screen(
    E.region == "us",
    E.sector == "Technology",
    E.market_cap > 10_000_000_000,
    E.trailing_pe > 0,
    E.trailing_pe < 25,
    E.revenue_growth_1y_pct > 15,
    E.return_on_equity_pct > 20,
)

with yq.Client() as client:
    matches = client.screen(
        growth, sort_by=E.revenue_growth_1y_pct, fields=[E.name, E.currency],
        limit=25,
    )
    print(matches.total, matches.unverified)
    if matches.verified_symbols:
        history = client.history(matches.verified_symbols, period="1y")
        income = client.income_statement(
            matches.verified_symbols, metrics=["TotalRevenue"]
        )
        print(history.coverage, income.coverage)
```

Use **15 for 15%** on fields ending in `_pct`. A threshold of `0.15` means
0.15%. Use `revenue_growth_1y_pct` for one-year growth over the trailing
12 months and `quarterly_revenue_growth_yoy_pct` for a quarter compared
with the same quarter last year. A positive lower bound is a separate
condition. Asking for P/E below 25 alone does not imply it.

[All fields by asset type](../api/screen-fields.md) ·
[Client arguments](../api/screen.md) · [MCP filters](mcp.md#screen_instruments)

## Discover fields and choices offline

```python
import yahooquery as yq

print(yq.screen_fields(query="revenue growth"))
print(yq.screen_fields("etf", category="ratios"))
print(yq.Equity.return_on_equity_pct.info())
print(yq.Equity.sector.values())
print(yq.Equity.industry.values(sector="Technology"))
print(yq.Equity.exchange.values(region="us"))
```

- `screen_fields(asset_type="equity", *, query="", category=None, include_unavailable=False)` returns a list of dictionaries. Choose `equity`, `etf` or `mutualfund`. Search by keywords or aliases and optionally restrict by exact category. Every query term must match. Empty results mean no catalog match.
- Each field's `info()` returns its name in `field`, asset type, category, kind, unit, period, supported operators, sortability, availability, search aliases and an example filter. An empty operator list on a public field means it can only be selected. With `include_unavailable=True`, `premium` and `unverified` entries are visible for discovery only.
- `screen_values(field, *, asset_type="equity", sector=None, region=None)` and categorical fields' `values(*, sector=None, region=None)` return a dictionary mapping known inputs to labels. Use the key, for example `NMS` for NasdaqGS. Scope industries by sector or exchanges by region. Exchange examples default to the US. Some catalogs are partial or empty. The client allows new well-formed labels.
- For positional tuples, use the separate [tuple catalog](discovery.md#explore-names-offline).

## Combine conditions

You can pass a first expression and additional expressions directly to
`screen()` or save them as `yq.Screen(*conditions)`. Use one asset class
per request. Both clients infer the asset type from the expressions.

```python
import yahooquery as yq

E = yq.Equity
with yq.Client() as client:
    rows = client.screen(
        E.region.is_in(["us", "ca"]),
        E.price.between(10, 100),
        (E.trailing_pe < 20) | (E.revenue_growth_1y_pct > 30),
        fields=[E.exchange, E.currency],
    )
    print(rows.to_records()[:2])
```

| Python | JSON operator | Value |
| --- | --- | --- |
| `field == value` | `eq` | One accepted number or exact label |
| `field.is_in(values)` | `in` | Nonempty list of labels, expanded into OR |
| `field > value`, `field < value` | `gt`, `lt` | Finite number, exclusive |
| `field.between(low, high)` | `between` | Two ordered numbers, inclusive |
| Comma or `&` | `all` | All conditions must hold |
| OR (vertical bar) | `any` | One or more conditions must hold |

Check `field.info()["operators"]` for the supported subset. Use parentheses
around comparisons with `&` or `|`. Python's `and`, `or` and chained
comparisons require a boolean and raise on screen expressions. Use up to 50
clauses including groups and five levels after expansion. Labels are 1–100
printable characters without surrounding whitespace. Regions are lowercase
two-letter codes. Exchanges use 1–10 uppercase letters or digits.

`Screen.from_filters(filters, *, asset_type="equity")` accepts the same list
of filter objects as MCP. Use `screen.explain()` to inspect the normalized
filters, asset type and units before executing. Catch `yq.ScreenError`
(a `ValueError`) and inspect `exc.details` for corrections when available.

## Compare funds asynchronously

```python
import yahooquery as yq

async def low_cost_funds():
    async with yq.AsyncClient() as client:
        for fund in (yq.ETF, yq.MutualFund):
            result = await client.screen(
                fund.region == "us",
                fund.net_expense_ratio_pct < 0.10,
                sort_by=fund.net_assets,
                fields=[fund.name, fund.category],
                limit=10,
            )
            print(result.verified_symbols)
```

## Check the matches

Expression calls return a `yq.ScreenResult`. Each row includes a one-based
`rank`, `symbol`, filter and sort values, and any extra `fields`. Values use
the screener's definitions and can differ from similarly named quote fields.
Check listing units and currencies across exchanges. No currency conversion
is performed. Missing columns become `None`.

| Attribute | Meaning |
| --- | --- |
| `symbols` | Every ticker on this page, in provider order |
| `verified_symbols` | Tickers satisfying the requested expression against returned values, with a present sort key |
| `unverified` | Map of other tickers to missing or conflicting predicate or ranking fields |
| `total` | Yahoo's reported count before verification, or `None` when absent |
| `offset` | Starting position, zero-based |
| `has_more` | Whether the reported count exceeds the end of this page, or `None` if unknown |

Verification checks returned values only. One true branch verifies an OR
even when another branch is missing. An absent optional display column
does not disqualify a match. A missing P/E cannot verify a P/E threshold.
Inspect `unverified` before passing symbols downstream. A verified match
can still have missing history or financials.

`to_records()`, `to_pandas()` and `to_polars()` preserve all rows. Filter
the resulting table by `verified_symbols` if needed. The DataFrame engines
are [optional extras](frames.md). To fetch more, repeat the same screen
with `offset=matches.offset + len(matches.data)` while `matches.has_more`
and there are rows. Rankings can move between requests.

## Start with a predefined screen

```python
import yahooquery as yq

print(yq.predefined_screeners())
with yq.Client() as client:
    leaders = client.screeners(["most_actives", "day_gainers"], limit=10)
print(leaders.to_records(allow_partial=True))
```

`screeners(screens, limit=25, offset=0)` accepts names or UUIDs. The limit applies
to each screen. Tables include screen, rank and symbol. See the
[screen catalog](../api/screens.md) for known names. Unlisted names are passed to
Yahoo. If Yahoo marks a screen premium and omits quotes, it appears in
`result.errors`.

## Tuple criteria

Existing tuple screens return standard quote records in a plain `Result`.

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

Use `equity`, `etf` or `mutualfund`. The region accepts a lowercase two-letter code and equality only. Price comparisons accept `eq`, `gt`, `gte`, `lt`, `lte` and the two-bound `between` form. Use finite nonnegative numbers in listing currency and put the lower bound first. Groups require at least two children. Use at most 50 nodes including groups and at most five levels. Sort by `ticker` or `intradayprice`. Equities also support `dayvolume` and `intradaymarketcap`. Verify the returned values before ranking. The Python client preserves Yahoo rows even when a sort value is missing. Quotes and rankings may move between page requests.

Use market status for a current snapshot. The region changes which hours Yahoo returns. Its region codes differ from the summary’s market groups. Use [trading sessions](../dates.md) for historical dates.

## Equity filters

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


## Evaluate candidates

Use [instrument discovery](discovery.md) to verify an individual listing, then
retrieve [quotes and company data](quotes.md) or [financial statements](financials.md).
Use `yq.screener_schema()` and `yq.screener_fields()` to discover valid operators
offline. Screen rankings and quotes can change during pagination.
