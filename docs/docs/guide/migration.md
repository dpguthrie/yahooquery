# Migrating from 2.x

In a fresh environment, run `python -m pip install 'yahooquery[pandas]==3.12.1'` for the example below. Keep your 2.x environment until you have compared the results you rely on.

Version 3 replaces the stateful Ticker, Screener and Research classes with a reusable `yq.Client`. Pass symbols directly to each method. Fetching is explicit. No data property makes a network request.

```python
import yahooquery as yq

with yq.Client() as client:
    history = client.history(["AAPL", "MSFT"], period="1y")
    profiles = client.summary("AAPL", modules=["price", "assetProfile"])

print(profiles.data["AAPL"]["price"])
df = history.to_pandas()
```

Use `to_polars()` with the Polars extra or `to_records()` with the base package. If you need an index in pandas, call `df.set_index(["symbol", "timestamp"])`.

## Common replacements

| 2.x | 3.0 expression with a `yq.Client` named `c` and symbols `s` |
| --- | --- |
| `Ticker(s).quotes` | `c.quotes(s).data` |
| `Ticker(s, validate=True)` | `c.validate(s).data` for explicit validity checks |
| `Ticker(s).price`, `.key_stats` | `c.price(s)`, `c.key_stats(s)` |
| `.get_modules(modules)`, `.all_modules` | `c.summary(s, modules)`, `c.summary(s, "*")` |
| `Ticker(s, formatted=True).price` | `c.summary(s, "price", formatted=True).data` preserves Yahoo display fields under each symbol's `price` key |
| `.company_officers` | `c.company_officers(s)` |
| `.fund_top_holdings` | `c.fund_top_holdings(s)` |
| `.earning_history` | `c.earning_history(s)` |
| `.history(adj_ohlc=True)` | `c.history(s, adjust=True)` |
| `.dividend_history(start)` | `c.dividends(s, start=start)` |
| `.option_chain` | `c.options(s)` |
| `.income_statement("q")` | `c.income_statement(s, frequency="quarterly", trailing=True)` |
| `.balance_sheet()`, `.cash_flow()` | `c.balance_sheet(s)`, `c.cash_flow(s, trailing=True)` |
| `.all_financial_data()`, `.get_financial_data(types)` | `c.financials(s, "all")`, `c.financials(s, metrics=types)` |
| `.valuation_measures` | `c.valuation_measures(s, trailing=True)` |
| `.corporate_guidance` | `c.corporate_events(s, guidance_only=True)` |
| `.technical_insights`, `.recommendations` | `c.insights(s)`, `c.recommendations(s)` |
| `Screener().get_screeners(ids, count=50)` | `c.screeners(ids, limit=50)` |
| `Screener().available_screeners` | `list(yq.predefined_screeners())` |
| `Research().reports()`, `.trades()` | `c.reports(premium=True)`, `c.trade_ideas(premium=True)` with an authorized session |
| `search(query, first_quote=True)` | `c.search(query, quotes_count=1).data["quotes"]` returns up to one match |
| `get_currencies()`, `get_exchanges()` | `c.currencies()`, `c.exchanges()` |
| `get_market_summary()`, `get_trending()` | `c.market_summary()`, `c.trending()` |

For public research listings use `c.reports()` or `c.trade_ideas()`. Subscriber routes remain unverified with an entitled account.

## Behavior changes to check

- History returns a `yq.HistoryResult` for one symbol or many. Call `to_pandas()` or `to_polars()` explicitly. Both use ordinary symbol and date columns. Select actions with `c.history(s, events=["dividends", "splits"])` or use `events=None` for prices only.
- Formatting applies only to `summary`. It preserves the nested display fields and never selects the output type. Shortcuts such as `c.price(s)` return values ready for calculations.
- Symbol results use uppercase keys. Check `result.errors` before using partial data. Failed calls no longer put error messages in data rows.
- The 2.x `asynchronous=True` option used threads with eight workers by default. In 3.0 set `yq.Client(workers=8)` for that limit. The new default is four. Both versions block the calling thread. For native async I/O, use [`yq.AsyncClient`](async.md) with `async with` and `await client.history(s)`. Relative dates resolve at request time. History keeps the original UTC timestamp and its exchange-local calendar date. The old 2 p.m. date adjustment and São Paulo exception have been removed. Use [`with_trade_dates()`](../dates.md#intraday-trade-dates) for overnight intraday sessions.
- The default retry budget is two additional attempts for transient failures. To keep immediate failures, use `yq.Client(retries=0)`. See [Failures and retries](../errors.md#retry-behavior) for cooldowns and authentication.
- A conflict between your symbol and Yahoo's instrument metadata appears in `result.errors`. Request the canonical listing if Yahoo has renamed a ticker. Child symbols in holdings remain available as `sourceSymbol`.
- Financial data uses one row per observation. This preserves duplicate dates and missing currencies without an implicit aggregation. Trailing observations require explicit selection. For metric columns use `result.to_pandas(layout="wide")` or `result.to_polars(layout="wide")`. The value type separates reported and restated figures.
- Check what each financial metric includes before combining 2.x and 3.x history. For example, the old `SellingGeneralAndAdministration` and current `SellingGeneralAndAdministrativeExpenses` can group costs differently even when total operating expenses agree. [Compare the two SG&A figures against a filing](filings.md#why-sga-changed-in-3x).
- Named statement shortcuts reject metrics from a different statement. Use `c.financials(s, metrics=types)` to select across statements.
- Select fields by the current names in `yq.fields.FINANCIAL_FIELDS`. Five input aliases resolve to the following fields. Output always uses the current name.

    | Input alias | Current field |
    | --- | --- |
    | `NetIncome` | `NetIncomeAfterNonControllingMinorityInterests` |
    | `OperatingIncome` | `TotalOperatingProfitLoss` |
    | `OperatingCashFlow` | `CashFlowFromOperatingActivitiesIndirect` |
    | `InvestingCashFlow` | `CashFlowFromInvestingActivities` |
    | `FinancingCashFlow` | `CashFlowFromFinancingActivities` |

    A label change can also mean a different definition. For example, choose `FreeCashFlowToFirm` explicitly if you want that measure. The old `FreeCashFlow` name has no automatic substitution.

- Browser-based password login and implicit environment credentials are removed. Supply an authorized session for premium access.
- The old news endpoint returned 404. `c.news(s)` uses recent search results. A start date filters those results locally and cannot retrieve an archive.
- Both legacy ESG chart and peer routes returned 404 in live checks. The summary module `esgScores` can still be requested where available. It does not provide equivalent chart history.
