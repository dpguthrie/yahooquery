# Screen investments

Find instruments matching a predefined strategy or your own region, price,
sector, exchange, capitalization or volume filters. A screen is a snapshot of
provider results, not a complete universe or an investment recommendation.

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
