# Get quotes, company data and fund holdings

Use `quotes()` for a portfolio snapshot. For one section such as company officers, use a shortcut. To fetch several sections for the same symbol, request them together with `summary()`.

| Method | Result data |
| --- | --- |
| `quotes(symbols)` | Current Yahoo quote per symbol |
| `validate(symbols)` | An object containing `valid` per symbol |
| `summary(symbols, modules="price", formatted=False)` | Mapping of module names to values per symbol |
| `options(symbols, expiration=None)` | Contracts across all available expirations or one specified expiration |
| `recommendations(symbols)` | Related symbols under `recommendedSymbols` |
| `insights(symbols, reports_count=10)` | Yahoo insights including available reports and filings |
| `news(symbols, limit=25, start=None)` | Recent search articles. The optional start filters the retrieved articles locally. |

Request multiple modules together or use `modules="*"` for all known modules. The catalog is in `yq.summary_modules()`. Summary conversion unwraps Yahoo's raw values and converts recognized timestamps to aware UTC datetimes. For display, `client.summary("AAPL", "price", formatted=True)` preserves Yahoo’s nested values such as `{"raw": 1200000, "fmt": "1.20M", "longFmt": "1,200,000"}`. The result type stays the same. Use the default or a shortcut such as `client.price("AAPL")` for calculations. Field availability varies by instrument.

```python
import yahooquery as yq

with yq.Client() as client:
    prices = client.price(["AAPL", "MSFT"]).to_records()
    officers = client.company_officers("AAPL").to_records()
    funds = client.summary("VTI", modules=["topHoldings", "fundProfile"])
    holdings = funds.to_records("topHoldings.holdings")
    filings = client.sec_filings("MSFT").to_records()
```

## Module shortcuts

Each shortcut returns a `yq.Result` with the selected module or section under each symbol. For example, `client.price(s).to_records()` selects the same rows as `client.summary(s, "price").to_records("price")`. Request multiple modules with `summary` to share one request per symbol.

| Data | Shortcut methods taking symbols |
| --- | --- |
| Company and market | `price`, `key_stats`, `quote_type`, `summary_detail`, `summary_profile`, `asset_profile`, `company_officers`, `financial_data`, `esg_scores`, `page_views`, `sec_filings` |
| Earnings and analysts | `calendar_events`, `earnings`, `earning_history`, `earnings_trend`, `grading_history`, `recommendation_trend`, `index_trend`, `industry_trend` |
| Ownership | `major_holders`, `share_purchase_activity`, `insider_holders`, `insider_transactions`, `institution_ownership`, `fund_ownership` |
| Funds | `fund_profile`, `fund_performance`, `fund_holding_info`, `fund_top_holdings`, `fund_sector_weightings`, `fund_category_holdings`, `fund_equity_holdings`, `fund_bond_holdings`, `fund_bond_ratings` |


## Continue your research

For specialized workflows, use [fund holdings and allocations](funds.md),
[options and futures](derivatives.md), [financial statements](financials.md),
or [news and analyst research](research.md). Choose a single
[portfolio client](index.md) to reuse connections across related requests.
